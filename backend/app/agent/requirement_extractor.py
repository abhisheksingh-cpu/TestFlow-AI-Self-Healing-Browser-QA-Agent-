"""Conservative deterministic extraction for explicit page-title and section targets."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_QUOTED = r"""(?:"(?P<dq>[^"\n]+)"|'(?P<sq>[^'\n]+)'|“(?P<tq>[^”\n]+)”)"""
_TITLE_PATTERNS = (
    (re.compile(rf"\b(?:(?:and\s+)?that\s+the\s+)?(?:page\s+|document\s+)?title\s+(?:is|equals|should\s+be|must\s+be)\s+(?:exactly\s+)?{_QUOTED}", re.IGNORECASE), "exact"),
    (re.compile(rf"\b(?:(?:and\s+)?that\s+the\s+)?(?:page\s+|document\s+)?title\s+(?:contains|includes)\s+{_QUOTED}", re.IGNORECASE), "contains"),
)
_NAVIGATION_PATTERNS = (
    (re.compile(rf"\b(?:page|article)\s+titled\s+{_QUOTED}", re.IGNORECASE), "page.title", "contains"),
    (re.compile(rf"\b(?:guide\s+)?section\s+(?:titled\s+)?{_QUOTED}", re.IGNORECASE), "element.text", "exact"),
)
_BOUNDARY = r"(?=\s+\b(?:and|but|or|then|stop|capture|report)\b|[.!?,;\n]|$)"
_PLAIN_VALUE = r"""(?P<plain>[^.!?,;\n"'“”‘’]+?)"""
_PLAIN_PATTERNS = (
    (re.compile(r"\b(?:the\s+)?(?:introductory\s+)?(?:documentation\s+)?content\s+(?:(?:is|appears|becomes)\s+(?:successfully\s+)?(?:displayed|visible|shown)|(?:must|should)\s+be\s+(?:visible|displayed|shown))\b", re.IGNORECASE), "page.content", "present"),
    (re.compile(r"\b(?:the\s+)?"+_QUOTED+r"\s+click\s+action\s+(?:must|should)\s+be\s+successfully\s+executed\b", re.IGNORECASE), "action.executed", "present"),
    (re.compile(rf"\b(?:verify\s+that\s+)?click(?:ing)?\s+(?:on\s+)?(?:the\s+)?{_QUOTED}(?:\s+(?P<target_kind>link|button)(?:\s+or\s+(?:link|button))?)?(?:\s+navigates?\b[^.;\n]*)?", re.IGNORECASE), "action.executed", "present"),
    # Unquoted title assertions are supported only when a clause boundary makes
    # the expected value unambiguous.
    (re.compile(r"\b(?:page\s+|document\s+)?title\s+(?:is|equals|should\s+be|must\s+be)\s+" + _PLAIN_VALUE + _BOUNDARY, re.IGNORECASE), "page.title", "exact"),
    (re.compile(r"\b(?:page\s+|document\s+)?title\s+(?:contains|includes)\s+" + _PLAIN_VALUE + _BOUNDARY, re.IGNORECASE), "page.title", "contains"),
    (re.compile(r"\b(?:(?:and\s+)?that\s+the\s+)?(?:main\s+)?(?:page\s+)?heading\s+is\s+exactly\s+" + _QUOTED, re.IGNORECASE), "element.text", "exact"),
    (re.compile(r"\b(?:verify that\s+)?(?:the\s+)?(?:browser\s+)?(?:navigate|navigates|navigated|lands)\s+(?:to|at|on)\s+(?P<plain>https?://[^\s\"'<>]+)", re.IGNORECASE), "page.url", "exact"),
    (re.compile(r"\b(?:the\s+)?(?:browser\s+)?(?:navigate|navigates|navigated|lands)\s+to\s+the\s+path\s+" + _QUOTED, re.IGNORECASE), "page.url", "path"),
    (re.compile(r"\b(?:the\s+)?(?:browser\s+)?(?:url\s+)?path\s+(?:must|should)\s+be\s+(?:exactly|equal\s+to)\s+" + _QUOTED, re.IGNORECASE), "page.url", "path"),(re.compile(r"\b(?:(?:and\s+)?that\s+the\s+)?(?:main\s+)?(?:page\s+)?heading\s+(?:is|contains|includes)\s+" + _PLAIN_VALUE + _BOUNDARY, re.IGNORECASE), "element.text", "contains"),
    (re.compile(r"\b(?:the\s+)?(?:browser\s+)?(?:url\s+)?path\s+(?:must|should)\s+be\s+(?:exactly|equal\s+to)\s+" + _QUOTED, re.IGNORECASE), "page.url", "path"),
    (re.compile(r"\b(?:page|article)\s+titled\s+" + _PLAIN_VALUE + _BOUNDARY, re.IGNORECASE), "page.title", "contains"),
    (re.compile(r"\b(?:guide\s+)?section\s+(?:titled\s+)?"+ _PLAIN_VALUE + _BOUNDARY, re.IGNORECASE), "element.text", "exact"),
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
    return " ".join(unicodedata.normalize("NFC", value).split()).strip()


def extract_requirements(goal: str) -> list[ExtractedRequirement]:
    """Extract positive, explicit page-title and section-heading checks."""
    found: list[ExtractedRequirement] = []
    occupied: list[tuple[int, int]] = []
    patterns = [(p, "page.title", mode) for p, mode in _TITLE_PATTERNS]
    patterns.extend(_NAVIGATION_PATTERNS)
    patterns.extend(_PLAIN_PATTERNS)

    for pattern, verifier_id, mode in patterns:
        for match in pattern.finditer(goal):
            start, end = match.span()
            prefix = re.split(r"[.!?;,\n]|\b(?:and|but|or)\b", goal[:start], flags=re.IGNORECASE)[-1]
            assertion = goal[start:end]
            suffix = goal[end:]
            if re.search(r"\b(?:not|never|without|avoid|don't|do\s+not)\b", prefix + " " + assertion, re.IGNORECASE):
                continue
            if re.match(r"\s+or\b", suffix, re.IGNORECASE):
                continue
            if any(start < b and end > a for a, b in occupied):
                continue
            groups = match.groupdict()
            raw = groups.get("dq") or groups.get("sq") or groups.get("tq") or groups.get("plain") or ""
            expected = True if verifier_id in {"page.content", "action.executed"} else _normalize(raw)
            if verifier_id == "page.url":
                expected = expected.rstrip(".,;!?")
            if not expected or (groups.get("plain") is not None and len(expected) > 100):
                continue
            verifier_version = "2" if verifier_id == "element.text" else "1"
            parameters = {"match": mode}
            if verifier_id == "page.content":
                parameters = {"min_chars": 80, "min_lines": 2}
            if verifier_id == "action.executed":
                parameters = {"action": "click", "target_label": _normalize(raw), "target_roles": ["link", "button"]}
            if verifier_id == "element.text":
                parameters.update({"role": "heading", "accessible_name": expected})
            found.append(ExtractedRequirement(verifier_id, verifier_version, parameters, expected, start, end))
            occupied.append((start, end))

    return sorted(found, key=lambda item: item.start)
