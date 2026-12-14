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


def normalize_star_rating_class(class_name: str | None) -> str | None:
    """Convert Books to Scrape's CSS rating class into a human-readable rating."""
    if not class_name:
        return None
    match = re.search(r"\bstar-rating\s+(One|Two|Three|Four|Five)\b", class_name, re.IGNORECASE)
    return f"{match.group(1).title()} stars" if match else None


async def safe_page_star_rating(browser: Any) -> str | None:
    """Read the rating from its DOM class; it is not exposed by inner_text()."""
    try:
        reader = getattr(browser, "page_rating_class", None)
        return normalize_star_rating_class(await reader()) if reader else None
    except Exception:
        log.debug("Could not read the page star rating", exc_info=True)
        return None



def verify_product_report(
    summary: str | None,
    page_text: str,
    page_url: str,
    *,
    goal: str = "",
    listing_texts: list[str] | None = None,
    page_star_rating: str | None = None,
) -> str | None:
    """Require requested product fields to be explicitly reported and page-grounded."""
    if not summary:
        return "The product report is empty."

    fields = {
        "title": r"(?im)^\s*(?:\d+[.)]\s*)?(?:exact\s+book\s+)?title\s*:\s*(.+?)\s*$",
        "price": r"(?im)^\s*(?:\d+[.)]\s*)?price\s*:\s*(.+?)\s*$",
        "availability": r"(?im)^\s*(?:\d+[.)]\s*)?(?:availability(?:\s+and\s+stock\s+status)?|stock(?:\s+status)?)\s*:\s*(.+?)\s*$",
        "product URL": r"(?im)^\s*(?:\d+[.)]\s*)?(?:product\s+)?url\s*:\s*(https?://\S+)\s*$",
    }
    requested = goal.casefold()
    if "star rating" in requested:
        fields["star rating"] = r"(?im)^\s*(?:\d+[.)]\s*)?(?:star\s+)?rating\s*:\s*(.+?)\s*$"
    if "product description" in requested or re.search(r"\bdescription\b", requested):
        fields["product description"] = r"(?ims)^\s*(?:\d+[.)]\s*)?product\s+description\s*:\s*(.+?)(?=\n\s*(?:\d+[.)]\s*)?(?:comparison|title|price|availability|stock|product\s+url|url|star\s+rating|rating)\s*:|$)"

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

    if "star rating" in values:
        reported_rating = values["star rating"].casefold()
        if page_star_rating:
            if reported_rating != page_star_rating.casefold():
                return "The reported star rating does not match the rating encoded in the product page's DOM."
        elif reported_rating != "unavailable":
            return "The product page's DOM rating could not be verified; report the star rating as unavailable."
    if "product description" in values and values["product description"].casefold() != "unavailable":
        if values["product description"].casefold() not in page_text.casefold():
            return "The reported product description is not present in the final visible page text."

    if re.search(r"\b(?:highest|most expensive|lowest|cheapest)\b", requested):
        comparison = re.search(r"(?im)^\s*comparison\s*:\s*(.+?)\s*$", summary)
        highest = bool(re.search(r"\b(?:highest|most expensive)\b", requested))
        direction = r"(?:highest|most expensive)" if highest else r"(?:lowest|cheapest)"
        if not comparison or not re.search(direction, comparison.group(1), re.I):
            return "The report is missing an explicit comparison explaining the requested price ranking."
        count = re.search(r"(?im)^\s*books inspected\s*:\s*(\d+)\s*$", summary)
        count_requested = bool(re.search(r"\b(?:number|count|how many)\b", requested))
        if count_requested and not count:
            return "The report must state how many books were inspected."
        listing = "\n".join(listing_texts or [])
        if not listing.strip():
            return "No captured category-listing evidence is available to verify the price comparison."
        if "http://" in listing.casefold() or "https://" in listing.casefold():
            if page_url.rstrip("/").casefold() not in listing.casefold():
                return "The final product URL was not found in the captured category-listing evidence."
        elif values["title"].casefold() not in listing.casefold():
            return "The selected title was not found in the captured category-listing evidence."
        prices = [float(value.replace(",", "")) for value in re.findall(r"[£$€₹]\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", listing)]
        selected_price = re.search(r"[£$€₹]\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", values["price"])
        if not prices or not selected_price:
            return "The listing evidence does not contain enough displayed prices to verify the comparison."
        expected = max(prices) if highest else min(prices)
        if float(selected_price.group(1).replace(",", "")) != expected:
            if highest:
                return "The selected book's price is not the highest price found in the captured category listing."
            return "The selected book's price is not the lowest price found in the captured category listing."
        if count and int(count.group(1)) != len(prices):
            return "The reported inspected-book count does not match the captured listing price count."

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
