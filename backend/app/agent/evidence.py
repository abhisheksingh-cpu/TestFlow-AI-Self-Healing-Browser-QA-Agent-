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
    *,
    allow_existing: bool = False,
) -> str | None:
    """Verify page-grounded evidence; read-only inspection may cite content present at start."""
    if not evidence:
        return None
    wanted = _clean(evidence)
    if not MIN_LENGTH <= len(wanted) <= MAX_LENGTH:
        return None
    pattern = re.compile(re.escape(wanted), re.IGNORECASE)
    if not allow_existing and (pattern.search(_clean(start_text)) or pattern.search(_clean(start_title))):
        return None  # state-changing tasks need a new signal; inspection tasks do not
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



_READ_ONLY_VERBS = re.compile(
    r"\b(?:inspect|examine|identify|list|enumerate|extract|report|describe|summarize|"
    r"compare|count|find|search|look\s+up|check|verify|confirm|read|review)\b",
    re.IGNORECASE,
)
_MUTATING_VERBS = re.compile(
    r"\b(?:click|press|enter|submit|send|purchase|buy|checkout|book|reserve|"
    r"delete|remove|create|update|edit|change|toggle|select|choose|log\s+in|"
    r"sign\s+in|sign\s+up|add\s+to|navigate|open|visit|go\s+to)\b",
    re.IGNORECASE,
)


def is_read_only_goal(goal: str) -> bool:
    """Classify the requested outcome without discarding affirmative work in mixed clauses."""
    clauses = re.split(r"(?<=[.!?;])\s+", goal.strip())
    positive_clauses = []
    for clause in clauses:
        # A trailing prohibition constrains the task; it does not erase the
        # inspection/reporting objective that precedes it in the same sentence.
        positive = re.sub(
            r"\b(?:and\s+)?(?:do\s+not|don't|never)\b.*$",
            "",
            clause,
            flags=re.IGNORECASE,
        )
        positive = re.sub(r"\bwithout\b.*$", "", positive, flags=re.IGNORECASE)
        if positive.strip():
            positive_clauses.append(positive)
    positive_goal = " ".join(positive_clauses)
    return bool(
        _READ_ONLY_VERBS.search(positive_goal)
        and not _MUTATING_VERBS.search(positive_goal)
    )


def verify_read_only_report(summary: str | None, observation: Any, goal: str) -> str | None:
    """Validate requested control inventories against the semantic browser snapshot."""
    if not summary or not summary.strip():
        return "The read-only report is empty."
    requested = goal.casefold()
    wants_inputs = bool(re.search(r"\b(?:inputs?|text\s+fields?|form\s+fields?|form\s+controls?)\b", requested))
    wants_buttons = bool(re.search(r"\bbuttons?\b", requested))
    if not (wants_inputs or wants_buttons):
        return None

    def inventory_kind(element: Any) -> str | None:
        role = getattr(element, "role", "")
        component = (getattr(element, "component_type", "") or "").casefold()
        semantic = (getattr(element, "semantic_role", "") or "").casefold()
        if role == "link" or component == "link" or semantic == "link":
            return None
        if role == "select" or component in {"select", "checkbox", "radio", "switch", "slider", "text-input", "search"}:
            return "input"
        if role == "input" or semantic in {"textbox", "searchbox", "spinbutton", "checkbox", "radio", "switch", "slider", "combobox"}:
            return "input"
        if role == "button" or semantic == "button" or component == "button":
            return "button"
        return None
    # Split the report into independently attributable entries; don't let one
    # control's label or type satisfy another control's requirements.
    entries = [
        item.strip().casefold()
        for item in re.split(r"[;\n]+", summary)
        if item.strip()
    ]
    missing: list[str] = []
    for element in observation.elements:
        category = inventory_kind(element)
        if category == "input" and not wants_inputs:
            continue
        if category == "button" and not wants_buttons:
            continue
        if category is None:
            continue
        label = (element.accessible_name or element.text or element.placeholder or "").strip()
        if not label:
            label = f"unlabeled {element.role} ref {element.ref}"
        matching = [entry for entry in entries if label.casefold() in entry]
        if not matching:
            missing.append(f"{element.role} '{label}' (label missing)")
            continue
        kind = (element.input_type or element.component_type or element.role).casefold()
        # A label must not satisfy the type requirement (e.g. "Password" is
        # the label, not proof that the input type was reported as password).
        typed_entries = [
            re.sub(re.escape(label.casefold()), " ", entry, count=1)
            for entry in matching
        ]
        if category == "input":
            aliases = {
                "text-input": ("text", "text input"),
                "search": ("search", "search input", "search field"),
                "checkbox": ("checkbox",),
                "radio": ("radio",),
                "select": ("select", "dropdown", "combobox"),
                "switch": ("switch", "toggle"),
                "slider": ("slider", "range"),
            }
            accepted = aliases.get(kind, (kind,))
            if not any(
                any(re.search(r"\b" + re.escape(token) + r"\b", entry) for token in accepted)
                for entry in typed_entries
            ):
                missing.append(f"input '{label}' (type {kind} missing)")
        else:
            if not any(re.search(r"\bbutton\b", entry) for entry in typed_entries):
                missing.append(f"button '{label}' (type missing)")
            if element.input_type and not any(
                re.search(r"\b" + re.escape(element.input_type.casefold()) + r"\b", entry)
                for entry in typed_entries
            ):
                missing.append(f"button '{label}' (type {element.input_type} missing)")
    if missing:
        return "The control inventory is incomplete: " + "; ".join(missing[:12]) + "."
    return None



def is_catalogue_inventory_goal(goal: str) -> bool:
    """Identify read-only requests to inventory every visible product/book card."""
    collection = re.search(r"\b(?:every|each|all)\b.{0,160}\b(?:visible\s+)?(?:book|product)\s+cards?\b", goal, re.IGNORECASE | re.DOTALL)
    fields = all(re.search(pattern, goal, re.IGNORECASE) for pattern in (r"\btitle\b", r"\bprice\b", r"\bavailability\b"))
    return bool(collection and fields)


def verify_catalogue_inventory_report(summary: str | None, observation: Any) -> str | None:
    """Verify a numbered, complete card inventory against captured visible DOM cards."""
    if not summary or not summary.strip():
        return "The catalogue inventory report is empty."
    cards = [item for item in getattr(observation, "structures", []) if item.get("kind") == "card" and (item.get("text") or "").strip()]
    if not cards:
        return "No visible product-card inventory was captured from the page."
    rows = []
    for line in summary.splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.match(r"^\s*\d+[.)]\s*(.+?)\s*(?:—|\||\s+-\s+)\s*([£$€₹]\s*[0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(?:—|\||\s+-\s+)\s*(.+?)\s*$", line)
        if match:
            rows.append({"title": match.group(1).strip(), "price": re.sub(r"\s+", "", match.group(2)), "availability": match.group(3).strip()})
    if len(rows) != len(cards):
        return f"The catalogue inventory is incomplete: {len(cards)} visible cards were captured, but {len(rows)} complete numbered card records were reported."
    def card_facts(card: dict) -> tuple[str, str, str] | None:
        text = " ".join((card.get("text") or "").split())
        links = card.get("links") or []
        # Prefer explicit full-name metadata over visually clipped link/heading text.
        candidates = list(card.get("title_candidates") or [])
        candidates.extend(link.get("title", "") for link in links)
        candidates.extend(link.get("aria_label", "") for link in links)
        candidates.append(card.get("label", ""))
        candidates.extend(link.get("text", "") for link in links)
        title = next((value.strip() for value in candidates if isinstance(value, str) and value.strip()), "")
        price = re.search(r"[£$€₹]\s*[0-9][0-9,]*(?:\.[0-9]{1,2})?", text)
        availability = re.search(r"\b(?:out\s+of\s+stock|in\s+stock|sold\s+out|unavailable|available)\b", text, re.IGNORECASE)
        if not title or not price or not availability:
            return None
        return title, re.sub(r"\s+", "", price.group(0)), " ".join(availability.group(0).split()).casefold()
    expected = [card_facts(card) for card in cards]
    if any(facts is None for facts in expected):
        return "At least one visible product card is missing a readable title, price, or availability status."
    for index, (row, facts) in enumerate(zip(rows, expected), start=1):
        title, price, availability = facts
        if re.search(r"(?:\.\.\.|…)", title):
            return f"Catalogue card {index} has no complete, untruncated title in the captured DOM."
        if re.search(r"(?:\.\.\.|…)", row["title"]):
            return f"Catalogue card {index} title is truncated; report the complete title."
        if row["title"].casefold() != title.casefold():
            return f"Catalogue card {index} title does not match the full DOM title: expected '{title}'."
        if row["price"].casefold() != price.casefold():
            return f"Catalogue card {index} price does not match the visible card: expected '{price}'."
        reported_status = re.search(
            r"\b(?:out\s+of\s+stock|in\s+stock|sold\s+out|unavailable|available)\b",
            row["availability"], re.IGNORECASE,
        )
        if not reported_status or " ".join(reported_status.group(0).split()).casefold() != availability:
            return f"Catalogue card {index} availability does not match the visible card: expected '{availability}'."
    return None


def catalogue_inventory_evidence(observation: Any) -> str | None:
    """Use a captured card title as evidence only after the complete inventory verifies."""
    cards = [item for item in getattr(observation, "structures", []) if item.get("kind") == "card" and (item.get("text") or "").strip()]
    if not cards:
        return None
    first = cards[0]
    links = first.get("links") or []
    candidates = list(first.get("title_candidates") or [])
    candidates.extend(link.get("title", "") for link in links)
    candidates.extend(link.get("aria_label", "") for link in links)
    candidates.append(first.get("label", ""))
    candidates.extend(link.get("text", "") for link in links)
    title = next((value.strip() for value in candidates if isinstance(value, str) and value.strip()), "")
    return title if MIN_LENGTH <= len(title) <= MAX_LENGTH and not re.search(r"(?:\.\.\.|…)", title) else None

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



def is_table_inventory_goal(goal: str) -> bool:
    """Identify read-only requests to enumerate a table's complete row/cell contents."""
    asks_table = bool(re.search(r"\\btable\\b", goal, re.IGNORECASE))
    asks_complete_scope = bool(re.search(r"\\b(?:every|each|all|complete)\\b", goal, re.IGNORECASE))
    asks_rows_or_cells = bool(re.search(r"\\b(?:rows?|cells?|entries|records)\\b", goal, re.IGNORECASE))
    asks_inspection = bool(re.search(
        r"\\b(?:inspect|examine|read|identify|list|enumerate|extract|report|summarize)\\b",
        goal, re.IGNORECASE
    ))
    return asks_table and asks_complete_scope and asks_rows_or_cells and asks_inspection


def _table_cells(line: str) -> list[str]:
    """Parse one Markdown table row without treating escaped pipes as separators."""
    value = line.strip()
    if value.startswith("|"):
        value = value[1:]
    if value.endswith("|") and not value.endswith(r"\\|"):
        value = value[:-1]
    cells, current = [], []
    escaped = False
    for char in value:
        if char == "|" and not escaped:
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(char)
        escaped = (char == "\\\\" and not escaped)
        if char != "\\\\":
            escaped = False
    cells.append("".join(current).strip())
    return cells


def verify_table_inventory_report(summary: str | None, observation: Any) -> str | None:
    """Require a complete Markdown table matching the captured DOM header and every row."""
    if not summary or not summary.strip():
        return "The table inventory report is empty."
    tables = [
        item for item in getattr(observation, "structures", [])
        if item.get("kind") == "table"
    ]
    if not tables:
        return "No visible table with structured rows was captured from the page."
    if len(tables) != 1:
        return f"Table inventory v1 requires exactly one visible table; captured {len(tables)}."
    expected_rows = tables[0].get("rows") or []
    if len(expected_rows) < 2 or not expected_rows[0]:
        return "The captured table is missing a readable header and at least one data row."
    width = len(expected_rows[0])
    if any(len(row) != width for row in expected_rows):
        return "The captured table contains rows with inconsistent column counts."

    reported = []
    for raw_line in summary.splitlines():
        line = raw_line.strip()
        if not line or "|" not in line:
            continue
        cells = _table_cells(line)
        if cells and all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells):
            continue
        reported.append(cells)
    if len(reported) != len(expected_rows):
        return (
            f"The table inventory is incomplete: {len(expected_rows) - 1} data rows "
            f"were captured, but the report contains {max(0, len(reported) - 1)} data rows."
        )
    for row_index, (actual, expected) in enumerate(zip(reported, expected_rows)):
        if len(actual) != width:
            return f"Table row {row_index + 1} has {len(actual)} reported cells; expected {width}."
        for column_index, (actual_cell, expected_cell) in enumerate(zip(actual, expected)):
            normalized_actual = " ".join(actual_cell.split()).casefold()
            normalized_expected = " ".join(str(expected_cell).split()).casefold()
            if normalized_actual != normalized_expected:
                label = "header" if row_index == 0 else f"row {row_index}"
                return (
                    f"Table {label}, column {column_index + 1} does not match the captured DOM: "
                    f"expected '{expected_cell}'."
                )
    return None


def table_inventory_evidence(observation: Any) -> str | None:
    """Use the first captured column header as completion evidence after full verification."""
    tables = [
        item for item in getattr(observation, "structures", [])
        if item.get("kind") == "table"
    ]
    if len(tables) != 1:
        return None
    rows = tables[0].get("rows") or []
    if not rows or not rows[0]:
        return None
    header = str(rows[0][0]).strip()
    return header if MIN_LENGTH <= len(header) <= MAX_LENGTH else None
