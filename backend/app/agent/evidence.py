"""Evidence: text on the final page that proves the goal was achieved.

The AI names it when it says "done". We only believe it if the page really shows it, and only if
it was NOT already on the start page. Otherwise it would prove nothing: "Demo Shop" is on every page.
Verified evidence becomes an assertion in the exported test.
"""

import logging
import re
from typing import Any
from urllib.parse import urlparse

log = logging.getLogger(__name__)

MIN_LENGTH = 3
MAX_LENGTH = 120


def _clean(text: str) -> str:
    return " ".join(text.split())


def verified_evidence(
    evidence: str | None,
    page_text: str,
    start_text: str,
    page_title: str = "",
    start_title: str = "",
) -> str | None:
    """Verify evidence against final visible text or title, excluding content present at start."""
    if not evidence:
        return None
    wanted = _clean(evidence)
    if not MIN_LENGTH <= len(wanted) <= MAX_LENGTH:
        return None
    pattern = re.compile(re.escape(wanted), re.IGNORECASE)
    if pattern.search(_clean(start_text)) or pattern.search(_clean(start_title)):
        return None  # it was already present before the agent did anything
    final_content = _clean(f"{page_title}\n{page_text}")
    found = pattern.search(final_content)
    return found.group(0) if found else None  # the page's own spelling and capitals


async def safe_page_title(browser: Any) -> str:
    """The document title, or empty text when the browser cannot provide it."""
    try:
        return await browser.page_title()
    except Exception:
        log.debug("Could not read the page title", exc_info=True)
        return ""


async def safe_page_text(browser: Any) -> str:
    """The visible text of the page, or "" if it cannot be read. Never breaks a run."""
    try:
        return await browser.page_text()
    except Exception:
        log.debug("Could not read the page text", exc_info=True)
        return ""



def verify_product_report(summary: str | None, page_text: str, page_url: str) -> str | None:
    """Require every requested product field to be explicitly reported and page-grounded."""
    if not summary:
        return "The product report is empty."

    fields = {
        "title": r"(?im)^\s*(?:\d+[.)]\s*)?(?:exact\s+book\s+)?title\s*:\s*(.+?)\s*$",
        "price": r"(?im)^\s*(?:\d+[.)]\s*)?price\s*:\s*(.+?)\s*$",
        "availability": r"(?im)^\s*(?:\d+[.)]\s*)?(?:availability(?:\s+and\s+stock\s+status)?|stock(?:\s+status)?)\s*:\s*(.+?)\s*$",
        "product URL": r"(?im)^\s*(?:\d+[.)]\s*)?(?:product\s+)?url\s*:\s*(https?://\S+)\s*$",
    }
    values: dict[str, str] = {}
    for name, pattern in fields.items():
        match = re.search(pattern, summary)
        if not match:
            return f"The product report is missing the {name} field."
        values[name] = match.group(1).strip().rstrip(".")

    if not values["title"] or values["title"].casefold() not in page_text.casefold():
        return "The reported title is not present in the final visible page text."
    if not values["price"] or values["price"].casefold() not in page_text.casefold():
        return "The reported price is not present in the final visible page text."
    if not values["availability"] or values["availability"].casefold() not in page_text.casefold():
        return "The reported availability/stock status is not present in the final visible page text."
    if values["product URL"].rstrip("/") != page_url.rstrip("/"):
        return "The reported product URL does not match the browser's final URL."

    path = urlparse(page_url).path.lower()
    if "/category/" in path or not path.endswith("/index.html"):
        return "The final URL is not a product detail page."
    return None


def product_report_evidence(summary: str | None, page_text: str) -> str | None:
    """Return the verified product title as evidence after the full report is page-grounded."""
    if not summary:
        return None
    match = re.search(r"(?im)^\s*(?:\d+[.)]\s*)?(?:exact\s+book\s+)?title\s*:\s*(.+?)\s*$", summary)
    if not match:
        return None
    title = match.group(1).strip()
    return title if title and title.casefold() in page_text.casefold() else None
