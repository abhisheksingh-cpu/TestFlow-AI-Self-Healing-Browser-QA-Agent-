"""Evidence: text on the final page that proves the goal was achieved.

The AI names it when it says "done". We only believe it if the page really shows it, and only if
it was NOT already on the start page. Otherwise it would prove nothing: "Demo Shop" is on every page.
Verified evidence becomes an assertion in the exported test.
"""

import logging
import re
from typing import Any

log = logging.getLogger(__name__)

MIN_LENGTH = 3
MAX_LENGTH = 120


def _clean(text: str) -> str:
    return " ".join(text.split())


def verified_evidence(evidence: str | None, page_text: str, start_text: str) -> str | None:
    """Return the evidence exactly as the page spells it, or None if it cannot be trusted."""
    if not evidence:
        return None
    wanted = _clean(evidence)
    if not MIN_LENGTH <= len(wanted) <= MAX_LENGTH:
        return None
    pattern = re.compile(re.escape(wanted), re.IGNORECASE)
    if pattern.search(_clean(start_text)):
        return None  # it was already there before the agent did anything
    found = pattern.search(_clean(page_text))
    return found.group(0) if found else None  # the page's own spelling and capitals


async def safe_page_text(browser: Any) -> str:
    """The visible text of the page, or "" if it cannot be read. Never breaks a run."""
    try:
        return await browser.page_text()
    except Exception:
        log.debug("Could not read the page text", exc_info=True)
        return ""
