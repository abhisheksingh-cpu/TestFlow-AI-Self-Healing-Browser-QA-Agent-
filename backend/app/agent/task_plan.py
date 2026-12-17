"""Small, serializable task plans for natural-language browser runs.

The full user goal remains authoritative. This module only makes its ordered clauses
explicit so the agent can keep progress visible across browser observations.
"""
from __future__ import annotations

import re
from typing import Any

_FIELD_NAMES = (
    "title", "price", "availability", "stock status", "product url", "url",
    "rating", "description", "name", "email", "phone", "address", "date",
    "time", "amount", "total", "status", "count", "quantity",
)
_STOP = {
    "the", "and", "for", "from", "with", "that", "this", "then", "into",
    "onto", "page", "site", "website", "please", "make", "sure", "should",
    "would", "could", "about", "after", "before", "each", "every", "all",
}


def requested_fields(goal: str) -> list[str]:
    """Return requested data fields in first-mention order, without duplicates."""
    text = goal.casefold()
    found: list[tuple[int, str]] = []
    for field in _FIELD_NAMES:
        match = re.search(r"(?<![a-z])" + re.escape(field) + r"(?![a-z])", text)
        if match:
            found.append((match.start(), field))
    result: list[str] = []
    for _, field in sorted(found):
        canonical = "availability and stock status" if field in {"availability", "stock status"} else field
        if canonical not in result:
            result.append(canonical)
    return result


def _split_goal(goal: str) -> list[str]:
    text = goal.strip()
    if not text:
        return []
    # Explicit list items and sentence boundaries are reliable task boundaries.
    chunks = re.split(r"\\n+|(?<=[.!?;])\\s+|\\s+(?:then|and then|after that|finally|next)\\s+", text, flags=re.I)
    clauses: list[str] = []
    for chunk in chunks:
        chunk = re.sub(r"^\\s*(?:[-*]|\\d+[.)])\\s*", "", chunk).strip()
        if not chunk:
            continue
        # Split coordinated actions only when the second clause begins with an
        # imperative/action verb; preserve ordinary noun phrases and constraints.
        parts = re.split(
            r"\\s+and\\s+(?=(?:open|visit|go|navigate|click|select|choose|search|find|"
            r"inspect|check|verify|confirm|compare|extract|report|list|count|enter|type|"
            r"submit|add|remove|create|update|delete|log in|sign in|sign up|do not|don't)\\b)",
            chunk,
            flags=re.I,
        )
        clauses.extend(part.strip(" ,") for part in parts if part.strip(" ,"))
    # Keep exact order while removing accidental duplicates.
    unique: list[str] = []
    seen: set[str] = set()
    for clause in clauses:
        key = " ".join(clause.casefold().split())
        if key and key not in seen:
            seen.add(key)
            unique.append(clause)
    return unique or [text]


def build_objective_ledger(goal: str) -> list[dict[str, Any]]:
    """Create plain-data objectives; no objective is considered complete at creation."""
    clauses = _split_goal(goal)
    fields = requested_fields(goal)
    # Domain-specific harness verifiers validate these compound reports as one
    # contract. Keep their ledger atomic so a single verifier cannot overclaim.
    if re.search(r"\\b(?:every|each|all)\\b.{0,100}\\b(?:book|product)\\b", goal, re.I | re.S):
        clauses = [goal.strip()]
    if not clauses:
        clauses = [goal.strip() or "Complete the requested browser task."]
    return [
        {
            "id": f"objective-{index}",
            "description": clause,
            "status": "pending",
            "requested_fields": fields,
            "evidence_refs": [],
            "verification": "pending",
        }
        for index, clause in enumerate(clauses, start=1)
    ]


def finalize_objective_ledger(
    objectives: list[dict[str, Any]],
    *,
    supported: bool,
    evidence_ref: str | None,
    reason: str | None,
) -> list[dict[str, Any]]:
    """Only the independent whole-task verifier may support the final objective ledger."""
    finalized: list[dict[str, Any]] = []
    for item in objectives:
        updated = dict(item)
        if supported and evidence_ref:
            updated.update(
                status="supported",
                verification="independent_harness_verifier",
                evidence_refs=[evidence_ref],
            )
        else:
            updated.update(
                status="undetermined",
                verification="not_independently_verified",
                evidence_refs=[],
                reason=reason or "No independent harness verifier supports this objective.",
            )
        finalized.append(updated)
    return finalized
