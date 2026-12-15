"""Deterministic preflight and immutable provenance for explicit pagination scopes.

This module never discovers or edits selectors. It only validates the user's
CSS selectors against the entry page and freezes the accepted scope before any
page-to-page traversal begins.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlsplit

from playwright.async_api import Error as PlaywrightError


CONTRACT_VERSION = "1"
VERIFIER_VERSION = "1"
SCOPE_SOURCE = "user_supplied"


class PaginationScopeRejected(ValueError):
    """The user-declared scope is structurally invalid for this page."""


class PaginationPreflightInconclusive(RuntimeError):
    """Preflight could not establish facts because the browser harness failed."""


@dataclass(frozen=True)
class FrozenPaginationScope:
    """Immutable serialized preflight result; callers receive copies of its data."""

    payload_json: str
    scope_hash: str

    def to_dict(self) -> dict[str, Any]:
        return json.loads(self.payload_json)


def _origin(url: str) -> tuple[str, str, int | None]:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise PaginationScopeRejected("Only absolute HTTP(S) pagination URLs are supported")
    if parsed.username or parsed.password:
        raise PaginationScopeRejected("URLs containing embedded credentials are not supported")
    try:
        port = parsed.port
    except ValueError as exc:
        raise PaginationScopeRejected("The URL contains an invalid port") from exc
    return parsed.scheme.lower(), parsed.hostname.lower().rstrip("."), port


def _safe_css(selector: str, field: str) -> str:
    if not isinstance(selector, str):
        raise PaginationScopeRejected(f"{field} must be a CSS selector")
    value = selector.strip()
    lowered = value.lower()
    if (
        not value
        or len(value) > 256
        or lowered.startswith(("//", "xpath=", "text=", "css="))
        or ">>" in value
        or ":has-text(" in lowered
        or ":text(" in lowered
        or any(char in value for char in "{};")
    ):
        raise PaginationScopeRejected(f"{field} must be a plain CSS selector")
    return value


def _validate_scope(scope: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(scope, dict):
        raise PaginationScopeRejected("A pagination scope object is required")
    required = (
        "entry_url", "item_selector", "item_key_attribute",
        "next_selector", "terminal_selector", "expected_total",
        "max_pages", "max_items", "time_budget_seconds",
    )
    if any(key not in scope for key in required):
        raise PaginationScopeRejected("The pagination scope is missing required fields")
    entry_url = str(scope["entry_url"]).strip()
    _origin(entry_url)
    item_selector = _safe_css(scope["item_selector"], "item_selector")
    next_selector = _safe_css(scope["next_selector"], "next_selector")
    terminal_selector = _safe_css(scope["terminal_selector"], "terminal_selector")
    attribute = str(scope["item_key_attribute"]).strip()
    if not re.fullmatch(r"[A-Za-z_:][A-Za-z0-9_.:-]{0,63}", attribute):
        raise PaginationScopeRejected("item_key_attribute must be a valid HTML attribute name")
    expected_total = scope["expected_total"]
    max_pages = scope["max_pages"]
    max_items = scope["max_items"]
    time_budget = scope["time_budget_seconds"]
    if type(expected_total) is not int or not 1 <= expected_total <= 10000:
        raise PaginationScopeRejected("expected_total must be between 1 and 10000")
    if type(max_pages) is not int or not 2 <= max_pages <= 50:
        raise PaginationScopeRejected("max_pages must be between 2 and 50")
    if type(max_items) is not int or not expected_total <= max_items <= 10000:
        raise PaginationScopeRejected("max_items must be at least expected_total and no greater than 10000")
    if type(time_budget) is not int or not 5 <= time_budget <= 120:
        raise PaginationScopeRejected("time_budget_seconds must be between 5 and 120")
    return {
        "entry_url": entry_url,
        "item_selector": item_selector,
        "item_key_attribute": attribute,
        "next_selector": next_selector,
        "terminal_selector": terminal_selector,
        "expected_total": expected_total,
        "max_pages": max_pages,
        "max_items": max_items,
        "time_budget_seconds": time_budget,
    }


async def preflight_pagination_scope(page, scope: dict[str, Any]) -> FrozenPaginationScope:
    """Validate the explicit scope against a fresh page and freeze its provenance.

    The caller must supply a fresh, isolated Playwright page and must perform
    the normal server-side SSRF validation on entry_url before calling this.
    """
    normalized = _validate_scope(scope)
    entry_url = normalized["entry_url"]
    try:
        response = await page.goto(entry_url, wait_until="domcontentloaded", timeout=15000)
        if response is None:
            raise PaginationPreflightInconclusive("Entry navigation returned no HTTP response")
        status = response.status
        final_url = page.url
        await page.wait_for_load_state("domcontentloaded", timeout=5000)
        settled = await page.evaluate("document.readyState === 'complete'")
        if not settled:
            raise PaginationPreflightInconclusive("Entry page did not reach a settled document state")
        if not 200 <= status < 300:
            raise PaginationScopeRejected(f"Entry page returned HTTP {status}")
        if _origin(final_url) != _origin(entry_url):
            raise PaginationScopeRejected("Entry page redirected to a different origin")

        selector_errors = await page.evaluate(
            """selectors => selectors.map(selector => {
                try { document.querySelectorAll(selector); return null; }
                catch (error) { return error.name || "SyntaxError"; }
            })""",
            [normalized["item_selector"], normalized["next_selector"], normalized["terminal_selector"]],
        )
        if any(selector_errors):
            raise PaginationScopeRejected("One or more supplied selectors are not valid CSS")

        item_locator = page.locator(normalized["item_selector"])
        item_count = await item_locator.count()
        if item_count < 1:
            raise PaginationScopeRejected("item_selector matched no items on the entry page")
        if item_count > normalized["max_items"]:
            raise PaginationScopeRejected("Entry-page item count exceeds max_items")
        raw_keys = await item_locator.evaluate_all(
            "(elements, attribute) => elements.map(element => element.getAttribute(attribute))",
            normalized["item_key_attribute"],
        )
        if any(not isinstance(value, str) or not value.strip() for value in raw_keys):
            raise PaginationScopeRejected("Every entry-page item must have a non-empty identity attribute")
        item_keys = [value.strip() for value in raw_keys]
        if len(item_keys) != len(set(item_keys)):
            raise PaginationScopeRejected("Entry-page item identities must be unique")
        if len(item_keys) > normalized["expected_total"]:
            raise PaginationScopeRejected("Entry-page inventory exceeds the declared expected_total")

        next_locator = page.locator(normalized["next_selector"])
        next_count = await next_locator.count()
        terminal_locator = page.locator(normalized["terminal_selector"])
        terminal_count = await terminal_locator.count()
        next_target = None
        if next_count > 1:
            raise PaginationScopeRejected("next_selector must resolve to at most one element")
        if next_count == 1:
            tag_name = await next_locator.first.evaluate("(element) => element.tagName.toLowerCase()")
            href = await next_locator.first.get_attribute("href")
            if tag_name != "a" or not href:
                raise PaginationScopeRejected("Pagination must use a real anchor with an href; buttons and load-more controls are unsupported")
            if not await next_locator.first.is_visible() or not await next_locator.first.is_enabled():
                raise PaginationScopeRejected("The next-page anchor must be visible and enabled")
            next_target = urljoin(final_url, href)
            if _origin(next_target) != _origin(entry_url):
                raise PaginationScopeRejected("The next-page link must remain on the entry origin")
            if terminal_count:
                raise PaginationScopeRejected("The entry page cannot simultaneously expose an active next link and a terminal control")
        else:
            if terminal_count != 1:
                raise PaginationScopeRejected("Without a next link, exactly one terminal control must be present")
            if not await terminal_locator.first.is_visible():
                raise PaginationScopeRejected("The terminal control must be visible")
            disabled = await terminal_locator.first.get_attribute("disabled")
            aria_disabled = await terminal_locator.first.get_attribute("aria-disabled")
            if disabled is None and aria_disabled != "true":
                raise PaginationScopeRejected("The terminal control is not independently marked disabled")
            if len(item_keys) != normalized["expected_total"]:
                raise PaginationScopeRejected("The entry page is terminal but does not match expected_total")

        browser_metadata = await page.evaluate("""() => ({
            user_agent: navigator.userAgent,
            locale: navigator.language,
            viewport: {width: window.innerWidth, height: window.innerHeight}
        })""")
    except PaginationScopeRejected:
        raise
    except PlaywrightError as exc:
        raise PaginationPreflightInconclusive(f"Browser preflight could not complete: {str(exc).splitlines()[0][:180]}") from exc
    except Exception as exc:
        raise PaginationPreflightInconclusive(f"Browser preflight failed: {type(exc).__name__}") from exc

    scope_hash = hashlib.sha256(
        json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    frozen = {
        "scope": normalized,
        "scope_hash": scope_hash,
        "scope_source": SCOPE_SOURCE,
        "preflight": {
            "entry_url": entry_url,
            "final_url": final_url,
            "http_status": status,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "item_match_count": item_count,
            "first_page_item_keys": item_keys,
            "next_selector_match_count": next_count,
            "next_target": next_target,
            "terminal_selector_match_count": terminal_count,
            "browser": browser_metadata,
            "contract_version": CONTRACT_VERSION,
            "verifier_version": VERIFIER_VERSION,
            "code_sha": os.getenv("GIT_COMMIT_SHA") or os.getenv("RENDER_GIT_COMMIT") or "unknown",
        },
    }
    payload_json = json.dumps(frozen, sort_keys=True, separators=(",", ":"))
    return FrozenPaginationScope(payload_json=payload_json, scope_hash=scope_hash)
