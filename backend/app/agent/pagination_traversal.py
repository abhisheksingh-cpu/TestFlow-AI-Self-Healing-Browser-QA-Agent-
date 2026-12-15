"""Bounded, deterministic Playwright traversal for explicitly scoped next-link inventories.

This component does not ask an LLM to choose pages or decide completeness. Callers
must supply the item identity and pagination selectors as part of an explicit
workflow scope. The resulting ledger is verified separately by pagination.py.
"""
from __future__ import annotations

from urllib.parse import urljoin, urlsplit

from playwright.async_api import Error as PlaywrightError

from app.agent.pagination import item_fingerprint


async def _settle(page, timeout_ms: int) -> bool:
    """Wait for a stable document boundary; return whether the page settled."""
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
        # Do not treat DOMContentLoaded alone as settled evidence. If the page
        # keeps mutating/networking, completeness remains inconclusive.
        await page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 1500))
        return await page.evaluate("document.readyState === 'complete'")
    except PlaywrightError:
        return False


async def _item_keys(page, selector: str, attribute: str) -> list[str] | None:
    try:
        values = await page.locator(selector).evaluate_all(
            "(elements, attribute) => elements.map(element => element.getAttribute(attribute))",
            attribute,
        )
    except PlaywrightError:
        return None
    if any(not isinstance(value, str) or not value.strip() for value in values):
        return None
    return [value.strip() for value in values]


async def _terminal_witness(page, selector: str) -> dict | None:
    try:
        locator = page.locator(selector)
        if await locator.count() != 1:
            return None
        element = locator.first
        if not await element.is_visible():
            return None
        aria_disabled = await element.get_attribute("aria-disabled")
        disabled = await element.get_attribute("disabled")
        if aria_disabled == "true" or disabled is not None:
            return {"kind": "disabled_next", "value": True}
    except PlaywrightError:
        return None
    return None


async def traverse_next_link_pages(page, spec: dict) -> tuple[list[dict], dict]:
    """Visit a bounded sequence of rel=next pages and return ledger + fresh bookend.

    Required spec fields:
      entry_url, max_pages, max_items, item_selector, item_key_attribute,
      terminal_selector.

    The next target is discovered only from the configured next_selector
    (default: a[rel='next']). This deliberately does not guess numbered-page
    links, buttons, infinite scroll, or site-specific pagination controls.
    """
    entry_url = spec.get("entry_url")
    max_pages = spec.get("max_pages")
    max_items = spec.get("max_items")
    item_selector = spec.get("item_selector")
    item_key_attribute = spec.get("item_key_attribute")
    terminal_selector = spec.get("terminal_selector")
    next_selector = spec.get("next_selector", "a[rel='next']")
    timeout_ms = spec.get("settle_timeout_ms", 5000)
    url_validator = spec.get("url_validator")
    entry_origin = (urlsplit(entry_url).scheme.lower(), urlsplit(entry_url).netloc.lower()) if isinstance(entry_url, str) else None

    if not isinstance(entry_url, str) or not entry_url.strip():
        raise ValueError("entry_url is required")
    if not isinstance(max_pages, int) or max_pages < 1:
        raise ValueError("max_pages must be a positive integer")
    if not isinstance(max_items, int) or max_items < 1:
        raise ValueError("max_items must be a positive integer")
    if not all(isinstance(value, str) and value.strip() for value in (
        item_selector, item_key_attribute, terminal_selector, next_selector
    )):
        raise ValueError("Explicit item identity and pagination selectors are required")
    if not isinstance(timeout_ms, int) or not 100 <= timeout_ms <= 30000:
        raise ValueError("settle_timeout_ms must be between 100 and 30000")

    ledger: list[dict] = []
    requested_url = entry_url
    collected_count = 0

    for ordinal in range(1, max_pages + 1):
        try:
            target_parts = urlsplit(requested_url)
            if (target_parts.scheme.lower(), target_parts.netloc.lower()) != entry_origin:
                break
            if callable(url_validator):
                await url_validator(requested_url)
            await page.goto(requested_url, wait_until="domcontentloaded", timeout=timeout_ms)
        except PlaywrightError:
            break

        settled = await _settle(page, timeout_ms)
        final_url = page.url
        try:
            observed_item_count = await page.locator(item_selector).count()
        except PlaywrightError:
            observed_item_count = None
        budget_exhausted = (
            observed_item_count is not None
            and observed_item_count > max_items - collected_count
        )
        keys = None if budget_exhausted else await _item_keys(page, item_selector, item_key_attribute)
        identity_valid = keys is not None
        if keys is None:
            keys = []
        else:
            collected_count += len(keys)

        next_url = None
        terminal = await _terminal_witness(page, terminal_selector)
        controls_valid = True
        try:
            next_locator = page.locator(next_selector)
            next_count = await next_locator.count()
            if next_count > 1:
                controls_valid = False
            elif next_count == 1:
                next_link = next_locator.first
                href = await next_link.get_attribute("href")
                is_visible = await next_link.is_visible()
                is_enabled = await next_link.is_enabled()
                if href and is_visible and is_enabled:
                    candidate = urljoin(final_url, href)
                    candidate_parts = urlsplit(candidate)
                    if (candidate_parts.scheme.lower(), candidate_parts.netloc.lower()) == entry_origin:
                        next_url = candidate
                        terminal = None
                    else:
                        controls_valid = False
                else:
                    controls_valid = False
                    terminal = None
            elif terminal is None:
                controls_valid = False
        except PlaywrightError:
            controls_valid = False
            next_url = None
            terminal = None

        ledger.append({
            "ordinal": ordinal,
            "requested_url": requested_url,
            "final_url": final_url,
            "next_url": next_url,
            "item_keys": keys,
            "fingerprint": item_fingerprint(keys),
            "settled": settled and identity_valid and controls_valid,
            "budget_exhausted": budget_exhausted,
            "terminal_witness": terminal if next_url is None else None,
        })

        if budget_exhausted or next_url is None:
            break
        requested_url = next_url

    # Revisit the declared entry URL to obtain a fresh first-page bookend.
    # This is intentionally outside the traversal ledger and is independently
    # visible to the fixture server's request log.
    try:
        await page.goto(entry_url, wait_until="domcontentloaded", timeout=timeout_ms)
        bookend_settled = await _settle(page, timeout_ms)
        bookend_keys = await _item_keys(page, item_selector, item_key_attribute)
    except PlaywrightError:
        bookend_settled = False
        bookend_keys = None

    final_observation = {}
    if bookend_settled and bookend_keys is not None:
        final_observation["entry_fingerprint"] = item_fingerprint(bookend_keys)
    return ledger, final_observation
