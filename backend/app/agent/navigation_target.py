"""Exact, same-document section-link resolution for navigation goals."""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import unquote, urljoin, urlsplit

from app.agent.requirement_extractor import extract_requirements


def _slug(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", unquote(value)).casefold()
    return re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")


def resolve_section_link(observation, goal: str):
    """Return the unique observed same-page anchor for an explicit section target.

    The helper intentionally does not infer URLs, search arbitrary page text, or
    select external links. Ambiguous matches are left to the normal planner.
    """
    targets = [
        item.expected
        for item in extract_requirements(goal)
        if item.verifier_id == "element.text"
    ]
    if len(targets) != 1:
        return None

    target = _slug(targets[0])
    if not target:
        return None

    current = urlsplit(observation.url)
    if _slug(current.fragment) == target:
        return None

    matches = []
    for element in observation.elements:
        if element.role != "link" or not element.href:
            continue
        destination = urlsplit(urljoin(observation.url, element.href))
        same_document = (
            destination.scheme.lower() == current.scheme.lower()
            and destination.netloc.lower() == current.netloc.lower()
            and (destination.path.rstrip("/") or "/") == (current.path.rstrip("/") or "/")
            and destination.query == current.query
        )
        if same_document and destination.fragment and _slug(destination.fragment) == target:
            matches.append(element)

    return matches[0] if len(matches) == 1 else None
