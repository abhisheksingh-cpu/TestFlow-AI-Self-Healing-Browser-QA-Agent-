"""Security helpers: SSRF guard, domain allow-list, credential placeholders.

Why this matters: users give us a URL and our SERVER visits it. Without a guard, someone could
point us at http://169.254.169.254 (cloud metadata) or an internal admin panel.
The Playwright egress proxy is the enforcement boundary: it resolves and validates every destination, then connects to the exact validated IP. This helper remains an early rejection check.
"""

import asyncio
import ipaddress
import re
import socket
from urllib.parse import urlparse

_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


class UrlNotAllowedError(ValueError):
    """The URL is unsafe or outside the allowed domains."""


class PlaceholderError(ValueError):
    """A {{placeholder}} in an action has no matching credential."""


def _is_blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped  # ::ffff:127.0.0.1 must be treated as 127.0.0.1
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified


async def validate_url(url: str, *, allow_private: bool) -> str:
    """Return the lowercase hostname if the URL is safe to visit, else raise."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise UrlNotAllowedError("Only http and https URLs are allowed")
    host = parsed.hostname
    if not host:
        raise UrlNotAllowedError("URL has no host")
    if allow_private:
        return host.lower()
    try:
        # getaddrinfo blocks, so run it in a thread to keep the event loop free
        infos = await asyncio.to_thread(socket.getaddrinfo, host, None)
    except socket.gaierror as exc:
        raise UrlNotAllowedError(f"Cannot resolve host '{host}'") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if _is_blocked(ip):
            raise UrlNotAllowedError("URL points to a private or internal address")
    return host.lower()


def site_domain_for_start(host: str) -> str:
    """Normalize a conventional www start host so sibling site subdomains remain in scope.

    Example: starting at www.wikipedia.org must also permit en.wikipedia.org after redirect.
    This only removes the conventional www label; it does not broaden arbitrary nested hosts.
    """
    host = host.lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def host_allowed(host: str, allowed: set[str]) -> bool:
    """A host is allowed if it equals an allowed domain or is a subdomain of one."""
    host = host.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in allowed)


def substitute_placeholders(text: str, credentials: dict[str, str]) -> str:
    """Replace {{key}} with the real secret. Only the browser layer sees the result."""

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in credentials:
            raise PlaceholderError(f"Unknown placeholder {{{{{key}}}}}")
        return credentials[key]

    return _PLACEHOLDER.sub(replace, text)


def redact(text: str, credentials: dict[str, str]) -> str:
    """Remove any secret value from text before it is logged, stored or streamed."""
    for secret in credentials.values():
        if secret:
            text = text.replace(secret, "***")
    return text
