import asyncio
import base64
import ipaddress

import pytest

from app.browser.egress_proxy import EgressProxy, _authority, _blocked


def _auth(username: str, password: str) -> str:
    value = base64.b64encode(f"{username}:{password}".encode()).decode()
    return f"Proxy-Authorization: Basic {value}\r\n"


async def _request(proxy: EgressProxy, request: bytes) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", proxy._port)
    writer.write(request)
    await writer.drain()
    response = await asyncio.wait_for(reader.read(), 3)
    writer.close()
    await writer.wait_closed()
    return response


def test_authority_parsing_handles_ipv6_and_rejects_userinfo():
    assert _authority("[::1]:8443", 443) == ("::1", 8443)
    with pytest.raises(ValueError):
        _authority("user@host.example:443", 443)
    with pytest.raises(ValueError):
        _authority("host.example:99999", 443)


def test_ip_policy_blocks_special_addresses_and_ipv4_mapped_ipv6():
    for value in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "::ffff:127.0.0.1"):
        assert _blocked(ipaddress.ip_address(value), allow_private=False)
    assert not _blocked(ipaddress.ip_address("1.1.1.1"), allow_private=False)


@pytest.mark.asyncio
async def test_proxy_requires_valid_per_context_credentials():
    proxy = EgressProxy()
    await proxy.start()
    try:
        response = await _request(
            proxy,
            b"CONNECT example.com:443 HTTP/1.1\r\nHost: example.com:443\r\n\r\n",
        )
        assert response.startswith(b"HTTP/1.1 407")
    finally:
        await proxy.close()


@pytest.mark.asyncio
async def test_proxy_forwards_plain_http_to_pinned_local_origin_when_explicitly_allowed():
    async def origin(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nOK")
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(origin, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    proxy = EgressProxy(allow_private=True)
    await proxy.start()
    username, password = proxy.issue_credentials()
    try:
        request = (
            f"GET http://127.0.0.1:{port}/health HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            f"{_auth(username, password)}"
            "Connection: close\r\n\r\n"
        ).encode()
        response = await _request(proxy, request)
        assert response.startswith(b"HTTP/1.1 200 OK")
        assert response.endswith(b"OK")
    finally:
        proxy.revoke_credentials(username)
        await proxy.close()
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_proxy_rejects_private_destinations_by_default():
    async def origin(reader, writer):
        writer.close()

    server = await asyncio.start_server(origin, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    proxy = EgressProxy(allow_private=False)
    await proxy.start()
    username, password = proxy.issue_credentials()
    try:
        request = (
            f"GET http://127.0.0.1:{port}/ HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            f"{_auth(username, password)}"
            "Connection: close\r\n\r\n"
        ).encode()
        response = await _request(proxy, request)
        assert response.startswith(b"HTTP/1.1 403 Forbidden")
    finally:
        proxy.revoke_credentials(username)
        await proxy.close()
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_proxy_connect_tunnels_opaque_bytes():
    async def echo(reader, writer):
        try:
            payload = await reader.readexactly(4)
            writer.write(payload)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(echo, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    proxy = EgressProxy(allow_private=True)
    await proxy.start()
    username, password = proxy.issue_credentials()
    reader, writer = await asyncio.open_connection("127.0.0.1", proxy._port)
    try:
        writer.write(
            f"CONNECT 127.0.0.1:{port} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{_auth(username, password)}\r\n".encode()
        )
        await writer.drain()
        response = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 3)
        assert response.startswith(b"HTTP/1.1 200 Connection Established")
        writer.write(b"ping")
        await writer.drain()
        assert await asyncio.wait_for(reader.readexactly(4), 3) == b"ping"
    finally:
        writer.close()
        await writer.wait_closed()
        proxy.revoke_credentials(username)
        await proxy.close()
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_chromium_does_not_bypass_proxy_for_loopback():
    from app.browser.playwright_browser import PlaywrightRuntime
    from app.config import Settings

    hits = 0

    async def origin(reader, writer):
        nonlocal hits
        hits += 1
        writer.write(b"HTTP/1.1 200 OK\\r\\nContent-Length: 2\\r\\nConnection: close\\r\\n\\r\\nOK")
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(origin, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    runtime = PlaywrightRuntime(Settings(browser_engine="chromium", headless=True, allow_private_urls=False))
    try:
        await runtime.start()
        async with runtime.new_session() as session:
            response = await session.page.goto(f"http://127.0.0.1:{port}/", timeout=4000)
            assert response is not None
            assert response.status == 403
    finally:
        await runtime.close()
        server.close()
        await server.wait_closed()
    assert runtime._egress.denied_destinations >= 1, "The proxy did not record a loopback destination denial"
    assert hits == 0, "A loopback request reached the origin despite proxy enforcement"
