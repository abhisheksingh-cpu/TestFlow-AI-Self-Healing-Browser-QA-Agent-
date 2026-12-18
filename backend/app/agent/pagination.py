"""Deterministic verification primitives for explicitly scoped paginated inventories.

This module is intentionally browser- and LLM-independent. A trusted traversal
component writes the ledger; this pure verifier decides whether that evidence
is sufficient to establish a complete inventory.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit


PASS = "PASS"
FAIL = "FAIL"
INCONCLUSIVE = "INCONCLUSIVE"
_TERMINAL_WITNESSES = {"disabled_next", "page_count", "declared_total"}


@dataclass(frozen=True)
class PaginationVerification:
    verdict: str
    reasons: tuple[str, ...]
    item_keys: tuple[str, ...] = ()


def item_fingerprint(item_keys: list[str] | tuple[str, ...]) -> str:
    """Stable SHA-256 fingerprint for an ordered page inventory."""
    payload = chr(10).join(str(key) for key in item_keys).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _canonical_url(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    parsed = urlsplit(value.strip())
    if not parsed.scheme or not parsed.netloc:
        return None
    path = parsed.path.rstrip("/") or "/"
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}?{parsed.query}"


def verify_pagination_ledger(
    spec: dict[str, Any],
    ledger: list[dict[str, Any]],
    *,
    final_observation: dict[str, Any] | None = None,
) -> PaginationVerification:
    """Verify a bounded next-link traversal using only its trusted evidence ledger.

    Required spec fields: entry_url, max_pages, max_items. Optional fields:
    expected_total and require_bookend (defaults to True).

    Each page record contains ordinal, requested_url, final_url, next_url,
    item_keys, fingerprint, settled, and terminal_witness. A terminal witness
    is a mapping with a supported kind and independently observed value.
    """
    failures: list[str] = []
    unknowns: list[str] = []

    entry_url = _canonical_url(spec.get("entry_url"))
    max_pages = spec.get("max_pages")
    max_items = spec.get("max_items")
    if entry_url is None:
        return PaginationVerification(INCONCLUSIVE, ("A valid declared entry URL is missing.",))
    if not isinstance(max_pages, int) or max_pages < 1:
        return PaginationVerification(INCONCLUSIVE, ("A positive page budget is missing.",))
    if not isinstance(max_items, int) or max_items < 1:
        return PaginationVerification(INCONCLUSIVE, ("A positive item budget is missing.",))
    if not isinstance(ledger, list) or not ledger:
        return PaginationVerification(INCONCLUSIVE, ("No traversal pages were recorded.",))
    if len(ledger) > max_pages:
        failures.append("The traversal exceeded its declared page budget.")

    expected_total = spec.get("expected_total")
    if expected_total is not None and (not isinstance(expected_total, int) or expected_total < 0):
        return PaginationVerification(INCONCLUSIVE, ("The declared expected item total is invalid.",))

    ordered = sorted(
        ledger,
        key=lambda page: page.get("ordinal") if isinstance(page.get("ordinal"), int) else -1,
    )
    ordinals = [page.get("ordinal") for page in ordered]
    if ordinals != list(range(1, len(ordered) + 1)):
        failures.append("Page ordinals are not a contiguous sequence starting at one.")

    first_requested = _canonical_url(ordered[0].get("requested_url"))
    if first_requested != entry_url:
        failures.append("Traversal did not start at the declared entry URL.")

    seen_urls: set[str] = set()
    seen_keys: set[str] = set()
    all_keys: list[str] = []
    previous: dict[str, Any] | None = None
    identity_incomplete = False
    observation_incomplete = False

    for index, page in enumerate(ordered):
        ordinal = index + 1
        requested = _canonical_url(page.get("requested_url"))
        final = _canonical_url(page.get("final_url"))
        if requested is None or final is None:
            unknowns.append(f"Page {ordinal} is missing a valid requested or final URL.")
        elif requested != final:
            failures.append(f"Page {ordinal} redirected away from its requested URL.")
        if final:
            if final in seen_urls:
                failures.append(f"Pagination loop detected at page {ordinal}: URL repeated.")
            seen_urls.add(final)

        if previous is not None:
            previous_next = _canonical_url(previous.get("next_url"))
            if previous_next is None:
                failures.append(f"Page {ordinal - 1} has no next target but another page was recorded.")
            elif requested != previous_next:
                failures.append(f"Page {ordinal} does not match the next-link target recorded on page {ordinal - 1}.")
            if previous.get("terminal_witness"):
                failures.append(f"Page {ordinal - 1} declared terminal before the ledger ended.")

        if page.get("settled") is not True:
            observation_incomplete = True
            unknowns.append(f"Page {ordinal} has no trusted settled-state confirmation.")
        if page.get("budget_exhausted") is True:
            observation_incomplete = True
            unknowns.append("The declared item budget was reached before the current page inventory could be captured.")

        keys = page.get("item_keys")
        page_keys_valid = isinstance(keys, list) and not any(not isinstance(key, str) or not key.strip() for key in keys)
        if not page_keys_valid:
            unknowns.append(f"Page {ordinal} contains items without stable non-empty identities.")
            identity_incomplete = True
            keys = []
        else:
            local: set[str] = set()
            for raw_key in keys:
                key = raw_key.strip()
                if key in local:
                    failures.append(f"Duplicate item identity within page {ordinal}: {key}.")
                if key in seen_keys:
                    failures.append(f"Duplicate item identity across pages at page {ordinal}: {key}.")
                local.add(key)
                seen_keys.add(key)
                all_keys.append(key)

        recorded_fingerprint = page.get("fingerprint")
        if page_keys_valid and (not isinstance(recorded_fingerprint, str) or recorded_fingerprint != item_fingerprint(keys)):
            failures.append(f"Page {ordinal} item fingerprint does not match its recorded item identities.")

        previous = page

    if len(all_keys) > max_items:
        failures.append("The traversal exceeded its declared item budget.")
    if expected_total is not None and not identity_incomplete and not observation_incomplete and len(all_keys) != expected_total:
        failures.append(
            f"Collected {len(all_keys)} unique item identities; declared total is {expected_total}."
        )

    last = ordered[-1]
    witness = last.get("terminal_witness")
    if not isinstance(witness, dict) or witness.get("kind") not in _TERMINAL_WITNESSES:
        unknowns.append("The final page has no recognized independent terminal-page witness.")
    else:
        kind = witness["kind"]
        value = witness.get("value")
        if kind == "disabled_next" and value is not True:
            failures.append("The terminal next-control witness does not prove the control is disabled.")
        elif kind == "page_count" and value != len(ordered):
            failures.append("The observed page count does not match the number of visited pages.")
        elif kind == "declared_total" and (expected_total is None or value != expected_total):
            failures.append("The terminal total witness does not agree with the declared item total.")

    if spec.get("require_bookend", True):
        if not isinstance(final_observation, dict) or not isinstance(final_observation.get("entry_fingerprint"), str):
            unknowns.append("The first-page bookend observation is missing.")
        elif ordered[0].get("fingerprint") != final_observation["entry_fingerprint"]:
            unknowns.append("The first-page inventory changed during traversal (DATASET_MUTATED).")

    if failures:
        return PaginationVerification(FAIL, tuple(failures + unknowns), tuple(all_keys))
    if unknowns:
        return PaginationVerification(INCONCLUSIVE, tuple(unknowns), tuple(all_keys))
    return PaginationVerification(PASS, (), tuple(all_keys))
