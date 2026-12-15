"""Fail-closed loopback HTTP egress proxy for Playwright.

Only HTTP absolute-form requests and HTTPS CONNECT tunnels are supported. DNS is
resolved here, every returned address is checked, and connections use IP literals
so the validated address is the address Chromium actually reaches.
"""
from __future__ import annotations

import asyncio
import base64
import ipaddress
import logging
import hmac
import socket
import secrets
from dataclasses import dataclass, field
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

_MAX_HEADER = 32 * 1024
_HEADER_TIMEOUT = 8.0
_CONNECT_TIMEOUT = 8.0
_IDLE_TIMEOUT = 60.0
_MAX_CONNECTIONS = 64
_BLOCKED_PORTS = {0}
_HOP_HEADERS = {"connection", "proxy-connection", "proxy-authenticate", "proxy-authorization", "keep-alive", "te", "trailer", "transfer-encoding", "upgrade"}


@dataclass(frozen=True)
class _Policy:
    allow_private: bool
    connections: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(4))


def _blocked(address: ipaddress.IPv4Address | ipaddress.IPv6Address, allow_private: bool) -> bool:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    if address.is_unspecified or address.is_multicast or address.is_reserved:
        return True
    if not allow_private and (address.is_private or address.is_loopback or address.is_link_local):
        return True
    return False


def _authority(value: str, default_port: int) -> tuple[str, int]:
    if not value or any(ch in value for ch in "\r\n/@\\"):
        raise ValueError("Malformed proxy authority")
    parsed = urlsplit("//" + value)
    if parsed.username is not None or parsed.password is not None or not parsed.hostname:
        raise ValueError("Malformed proxy authority")
    try:
        port = parsed.port or default_port
    except ValueError as exc:
        raise ValueError("Malformed proxy port") from exc
    if port in _BLOCKED_PORTS or not 1 <= port <= 65535:
        raise ValueError("Invalid destination port")
    if parsed.path or parsed.query or parsed.fragment:
        raise ValueError("Malformed proxy authority")
    return parsed.hostname.rstrip(".").lower(), port


class _AuthError(Exception):
    pass


class EgressProxy:
    """A bounded local proxy. Unknown/missing credentials are always denied."""

    def __init__(self, *, allow_private: bool = False, max_connections: int = _MAX_CONNECTIONS) -> None:
        self._default_policy = _Policy(allow_private=allow_private)
        self._policies: dict[str, tuple[str, _Policy]] = {}
        self._server: asyncio.Server | None = None
        self._semaphore = asyncio.Semaphore(max_connections)
        self._port = 0
        self._denied_destinations = 0

    @property
    def url(self) -> str:
        if not self._port:
            raise RuntimeError("Egress proxy is not started")
        return f"http://127.0.0.1:{self._port}"

    @property
    def denied_destinations(self) -> int:
        return self._denied_destinations

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0, limit=_MAX_HEADER + 1)
        self._port = int(self._server.sockets[0].getsockname()[1])
        log.info("SSRF egress proxy listening on loopback port %s", self._port)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        self._policies.clear()
        self._port = 0

    def issue_credentials(self) -> tuple[str, str]:
        username = secrets.token_urlsafe(24)
        password = secrets.token_urlsafe(32)
        self._policies[username] = (password, _Policy(allow_private=self._default_policy.allow_private))
        return username, password

    def revoke_credentials(self, username: str) -> None:
        self._policies.pop(username, None)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            async with self._semaphore:
                await self._serve(reader, writer)
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError, ValueError) as exc:
            log.debug("Egress proxy rejected connection: %s", type(exc).__name__)
        except Exception:
            log.exception("Unexpected egress proxy failure")
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), _HEADER_TIMEOUT)
        if len(raw) > _MAX_HEADER:
            await self._respond(writer, 431, "Request Header Fields Too Large")
            return
        try:
            lines = raw[:-4].decode("iso-8859-1").split("\r\n")
            method, target, version = lines[0].split(" ")
            if version not in {"HTTP/1.0", "HTTP/1.1"}:
                raise ValueError("Unsupported HTTP version")
            headers: list[tuple[str, str]] = []
            for line in lines[1:]:
                if not line or line[0] in " \t" or ":" not in line:
                    raise ValueError("Malformed HTTP header")
                name, value = line.split(":", 1)
                name = name.strip().lower()
                value = value.strip()
                if not name or any(ch in value for ch in "\r\n"):
                    raise ValueError("Malformed HTTP header")
                headers.append((name, value))
            if sum(1 for name, _ in headers if name == "proxy-authorization") != 1:
                raise _AuthError("Proxy authentication required")
            auth = next(value for name, value in headers if name == "proxy-authorization")
            if not auth.lower().startswith("basic "):
                raise _AuthError("Proxy authentication required")
            decoded = base64.b64decode(auth[6:], validate=True).decode("utf-8")
            username, separator, password = decoded.partition(":")
            stored = self._policies.get(username)
            if not separator or not password or stored is None or not hmac.compare_digest(password, stored[0]):
                raise _AuthError("Proxy authentication failed")
            policy = stored[1]
            async with policy.connections:
                if method.upper() == "CONNECT":
                    host, port = _authority(target, 443)
                    await self._tunnel(host, port, policy, reader, writer)
                    return
                await self._http_request(method, target, version, headers, policy, reader, writer)
        except _AuthError:
            writer.write(b"HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic realm=\"TestFlow egress\"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
        except PermissionError:
            await self._respond(writer, 403, "Forbidden")
        except (ValueError, UnicodeError, base64.binascii.Error):
            await self._respond(writer, 400, "Bad Request")

    async def _resolve(self, host: str, port: int, policy: _Policy) -> list[tuple[str, int]]:
        loop = asyncio.get_running_loop()
        infos = await asyncio.wait_for(loop.getaddrinfo(host, port, type=socket.SOCK_STREAM), _CONNECT_TIMEOUT)
        addresses: list[tuple[str, int]] = []
        seen: set[str] = set()
        for family, _kind, _proto, _canon, sockaddr in infos:
            ip = ipaddress.ip_address(sockaddr[0].split("%", 1)[0])
            if ip.is_loopback and port == self._port:
                raise PermissionError("Proxy self-target is prohibited")
            if _blocked(ip, policy.allow_private):
                self._denied_destinations += 1
                log.warning("SSRF egress denied destination host=%s ip=%s port=%s", host, ip, port)
                raise PermissionError("Destination resolves to a prohibited address")
            normalized = str(ip)
            if normalized not in seen:
                addresses.append((normalized, family))
                seen.add(normalized)
        if not addresses:
            raise PermissionError("Destination did not resolve")
        return addresses

    async def _connect_pinned(self, host: str, port: int, policy: _Policy):
        addresses = await self._resolve(host, port, policy)
        last_error: Exception | None = None
        for ip, family in addresses:
            try:
                return await asyncio.wait_for(asyncio.open_connection(ip, port, family=family), _CONNECT_TIMEOUT)
            except (OSError, asyncio.TimeoutError) as exc:
                last_error = exc
        raise ConnectionError("Could not connect to validated destination") from last_error

    async def _tunnel(self, host: str, port: int, policy: _Policy, client_reader, client_writer) -> None:
        if host in {"localhost", "localhost.localdomain"} and not policy.allow_private:
            self._denied_destinations += 1
            log.warning("SSRF egress denied loopback hostname=%s", host)
            raise PermissionError("Loopback destination is prohibited")
        if host in {"127.0.0.1", "::1"} and port == self._port:
            raise PermissionError("Proxy self-target is prohibited")
        upstream_reader, upstream_writer = await self._connect_pinned(host, port, policy)
        client_writer.write(b"HTTP/1.1 200 Connection Established\r\nProxy-Agent: TestFlow\r\n\r\n")
        await client_writer.drain()
        await self._relay(client_reader, client_writer, upstream_reader, upstream_writer)

    async def _http_request(self, method, target, version, headers, policy, reader, writer) -> None:
        parsed = urlsplit(target)
        if parsed.scheme != "http" or not parsed.hostname or parsed.username is not None or parsed.password is not None:
            raise ValueError("Only absolute-form HTTP URLs are supported")
        if parsed.fragment:
            raise ValueError("Fragments are not valid proxy request targets")
        host, port = _authority(parsed.netloc, 80)
        host_values = [value for name, value in headers if name == "host"]
        if len(host_values) != 1:
            raise ValueError("Exactly one Host header is required")
        header_host, header_port = _authority(host_values[0], 80)
        if (host, port) != (header_host, header_port):
            raise ValueError("Request target and Host header disagree")
        lengths = [v for n, v in headers if n == "content-length"]
        transfers = [v for n, v in headers if n == "transfer-encoding"]
        if transfers or len(lengths) > 1:
            raise ValueError("Ambiguous request framing is not supported")
        body_length = 0
        if lengths:
            if not lengths[0].isdigit() or int(lengths[0]) > 8 * 1024 * 1024:
                raise ValueError("Invalid or oversized request body")
            body_length = int(lengths[0])
        if any(name == "upgrade" for name, _ in headers):
            raise ValueError("HTTP protocol upgrades are not supported")
        if host in {"localhost", "localhost.localdomain"} and not policy.allow_private:
            raise PermissionError("Loopback destination is prohibited")
        upstream_reader, upstream_writer = await self._connect_pinned(host, port, policy)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        kept = [(n, v) for n, v in headers if n not in _HOP_HEADERS and not n.startswith("proxy-")]
        upstream_writer.write(f"{method} {path} {version}\r\n".encode("ascii"))
        for name, value in kept:
            upstream_writer.write(f"{name}: {value}\r\n".encode("iso-8859-1"))
        upstream_writer.write(b"Connection: close\r\n\r\n")
        await upstream_writer.drain()
        if body_length:
            body = await asyncio.wait_for(reader.readexactly(body_length), _HEADER_TIMEOUT)
            upstream_writer.write(body)
            await upstream_writer.drain()
        await self._relay_body(writer, upstream_reader)
        upstream_writer.close()
        try:
            await upstream_writer.wait_closed()
        except Exception:
            pass

    async def _relay(self, client_reader, client_writer, upstream_reader, upstream_writer) -> None:
        async def pipe(reader, writer):
            try:
                while True:
                    data = await asyncio.wait_for(reader.read(65536), _IDLE_TIMEOUT)
                    if not data:
                        try:
                            writer.write_eof()
                        except (AttributeError, OSError, RuntimeError):
                            pass
                        return
                    writer.write(data)
                    await writer.drain()
            except (asyncio.TimeoutError, ConnectionError, OSError):
                return
        await asyncio.gather(pipe(client_reader, upstream_writer), pipe(upstream_reader, client_writer))
        upstream_writer.close()
        try:
            await upstream_writer.wait_closed()
        except Exception:
            pass

    async def _relay_body(self, writer, reader) -> None:
        while True:
            data = await asyncio.wait_for(reader.read(65536), _IDLE_TIMEOUT)
            if not data:
                break
            writer.write(data)
            await writer.drain()

    async def _respond(self, writer, status: int, reason: str) -> None:
        body = reason.encode("utf-8")
        writer.write(f"HTTP/1.1 {status} {reason}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii") + body)
        await writer.drain()
