import pytest

from app.security import (
    PlaceholderError,
    UrlNotAllowedError,
    host_allowed,
    redact,
    substitute_placeholders,
    validate_url,
)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://localhost:8000",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.5",
        "http://[::1]/",
        "ftp://example.com",
        "file:///etc/passwd",
    ],
)
async def test_unsafe_urls_are_blocked(url):
    with pytest.raises(UrlNotAllowedError):
        await validate_url(url, allow_private=False)


async def test_private_urls_allowed_when_enabled():
    assert await validate_url("http://127.0.0.1:8080", allow_private=True) == "127.0.0.1"


def test_host_allowed_matches_subdomains_only():
    assert host_allowed("www.shop.com", {"shop.com"})
    assert host_allowed("shop.com", {"shop.com"})
    assert not host_allowed("evilshop.com", {"shop.com"})


def test_placeholder_substitution_and_redaction():
    creds = {"password": "s3cret"}
    assert substitute_placeholders("pw={{password}}", creds) == "pw=s3cret"
    assert redact("typed s3cret in field", creds) == "typed *** in field"
    with pytest.raises(PlaceholderError):
        substitute_placeholders("{{missing}}", creds)
