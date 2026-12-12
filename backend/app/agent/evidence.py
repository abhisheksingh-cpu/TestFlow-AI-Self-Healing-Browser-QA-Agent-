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
