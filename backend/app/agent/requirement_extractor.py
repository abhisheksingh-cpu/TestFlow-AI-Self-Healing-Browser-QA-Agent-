"""Conservative deterministic extraction for explicit page-title and section targets.

Only unambiguous, positive quoted destination checks are claimed. Everything else
remains for the model compiler or is explicitly left unsupported.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


_QUOTED = r"""(?:"(?P<dq>[^"\n]+)"|'(?P<sq>[^'\n]+)'|“(?P<tq>[^”\n]+)”)"""
_TITLE_PATTERNS = (
    (re.compile(rf"\b(?:page\s+|document\s+)?title\s+(?:is|equals|should\s+be|must\s+be)\s+{_QUOTED}", re.IGNORECASE), "exact"),
    (re.compile(rf"\b(?:page\s+|document\s+)?title\s+(?:contains|includes)\s+{_QUOTED}", re.IGNORECASE), "contains"),
)
_NAVIGATION_PATTERNS = (
    (re.compile(rf"\b(?:page|article)\s+titled\s+{_QUOTED}", re.IGNORECASE), "page.title"),
    (re.compile(rf"\b(?:guide\s+)?(?:section|heading)\s+(?:titled\s+)?{_QUOTED}", re.IGNORECASE), "page.text"),
)


@dataclass(frozen=True)
class ExtractedRequirement:
    verifier_id: str
    verifier_version: str
    parameters: dict[str, str]
    expected: str
    start: int
    end: int


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).split())


def extract_requirements(goal: str) -> list[ExtractedRequirement]:
    """Extract only explicit positive quoted page-title and section targets."""
    found: list[ExtractedRequirement] = []
    occupied: list[tuple[int, int]] = []
    patterns = [(pattern, "page.title", mode) for pattern, mode in _TITLE_PATTERNS]
    patterns.extend((pattern, verifier_id, "contains") for pattern, verifier_id in _NAVIGATION_PATTERNS)
    for pattern, verifier_id, mode in patterns:
        for match in pattern.finditer(goal):
            start, end = match.span()
            # Reject ambiguous alternatives and negated/qualified assertions.
            suffix = goal[end:]
            prefix = re.split(r"[.!?;,\n]|\b(?:and|but|or)\b", goal[:start], flags=re.IGNORECASE)[-1]
            if re.match(r"\s*(?:or|and\s+or)\b", suffix, re.IGNORECASE):
                continue
            if re.search(r"\b(?:not|never|without|avoid|don't|do\s+not)\b", prefix, re.IGNORECASE):
                continue
            if any(start < other_end and end > other_start for other_start, other_end in occupied):
                continue
            expected = _normalize(match.group("dq") or match.group("sq") or match.group("tq") or "")
            if not expected:
                continue
            found.append(ExtractedRequirement(
                verifier_id=verifier_id,
                verifier_version="1",
                parameters={"match": mode},
                expected=expected,
                start=start,
                end=end,
            ))
            occupied.append((start, end))
    return sorted(found, key=lambda item: item.start)
