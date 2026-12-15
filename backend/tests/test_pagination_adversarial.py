"""Adversarial completeness checks for the deterministic pagination verifier.

These tests model hostile or incomplete traversal evidence. The verifier must
never turn missing or contradictory evidence into PASS.
"""
from copy import deepcopy

import pytest

from app.agent.pagination import (
    FAIL,
    INCONCLUSIVE,
    PASS,
    item_fingerprint,
    verify_pagination_ledger,
)


def _page(ordinal, page_number, keys, *, next_page=None, witness=None):
    url = f"https://shop.test/catalogue?page={page_number}"
    return {
        "ordinal": ordinal,
        "requested_url": url,
        "final_url": url,
        "next_url": (
            f"https://shop.test/catalogue?page={next_page}"
            if next_page is not None else None
        ),
        "item_keys": list(keys),
        "fingerprint": item_fingerprint(keys),
        "settled": True,
        "terminal_witness": deepcopy(witness),
    }


def _complete_case():
    ledger = [
        _page(1, 1, ["sku-1", "sku-2"], next_page=2),
        _page(2, 2, ["sku-3", "sku-4"], next_page=3),
        _page(3, 3, ["sku-5", "sku-6"], witness={"kind": "page_count", "value": 3}),
    ]
    spec = {
        "entry_url": "https://shop.test/catalogue?page=1",
        "max_pages": 5,
        "max_items": 8,
        "expected_total": 6,
    }
    bookend = {"entry_fingerprint": ledger[0]["fingerprint"]}
    return spec, ledger, bookend


def _verify(spec, ledger, bookend):
    return verify_pagination_ledger(spec, ledger, final_observation=bookend)


def test_clean_three_page_inventory_is_the_only_passing_baseline():
    spec, ledger, bookend = _complete_case()
    result = _verify(spec, ledger, bookend)
    assert result.verdict == PASS
    assert result.item_keys == ("sku-1", "sku-2", "sku-3", "sku-4", "sku-5", "sku-6")


def test_skipped_middle_page_cannot_pass():
    spec, ledger, bookend = _complete_case()
    skipped = [ledger[0], ledger[2]]
    skipped[1]["ordinal"] = 2
    result = _verify(spec, skipped, bookend)
    assert result.verdict == FAIL
    assert any("next-link target" in reason for reason in result.reasons)


def test_repeated_next_target_and_page_url_cannot_pass():
    spec, ledger, bookend = _complete_case()
    ledger[1]["next_url"] = ledger[1]["requested_url"]
    ledger[2]["requested_url"] = ledger[1]["requested_url"]
    ledger[2]["final_url"] = ledger[1]["final_url"]
    result = _verify(spec, ledger, bookend)
    assert result.verdict == FAIL
    assert any("loop" in reason.lower() for reason in result.reasons)


def test_premature_stop_with_false_terminal_claim_still_fails_expected_inventory():
    spec, ledger, bookend = _complete_case()
    first = deepcopy(ledger[0])
    first["next_url"] = None
    first["terminal_witness"] = {"kind": "disabled_next", "value": True}
    result = _verify(spec, [first], bookend)
    assert result.verdict == FAIL
    assert any("declared total" in reason for reason in result.reasons)


def test_stale_page_content_is_rejected_as_duplicate_identity():
    spec, ledger, bookend = _complete_case()
    ledger[1]["item_keys"] = list(ledger[0]["item_keys"])
    ledger[1]["fingerprint"] = item_fingerprint(ledger[1]["item_keys"])
    result = _verify(spec, ledger, bookend)
    assert result.verdict == FAIL
    assert any("Duplicate item identity" in reason for reason in result.reasons)


def test_empty_middle_page_cannot_satisfy_declared_inventory():
    spec, ledger, bookend = _complete_case()
    ledger[1]["item_keys"] = []
    ledger[1]["fingerprint"] = item_fingerprint([])
    result = _verify(spec, ledger, bookend)
    assert result.verdict == FAIL
    assert any("declared total" in reason for reason in result.reasons)


def test_page_budget_exhaustion_is_not_a_successful_terminal_state():
    spec, ledger, bookend = _complete_case()
    spec["max_pages"] = 2
    truncated = deepcopy(ledger[:2])
    result = _verify(spec, truncated, bookend)
    assert result.verdict in {FAIL, INCONCLUSIVE}
    assert result.verdict != PASS


def test_missing_terminal_witness_is_inconclusive():
    spec, ledger, bookend = _complete_case()
    ledger[-1]["terminal_witness"] = None
    result = _verify(spec, ledger, bookend)
    assert result.verdict == INCONCLUSIVE


def test_first_page_mutation_during_traversal_fails_bookend_check():
    spec, ledger, bookend = _complete_case()
    changed_bookend = {"entry_fingerprint": item_fingerprint(["new-sku"])}
    result = _verify(spec, ledger, changed_bookend)
    assert result.verdict == FAIL
    assert any("first-page inventory changed" in reason for reason in result.reasons)


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ("unsettled", INCONCLUSIVE),
        ("missing_identity", INCONCLUSIVE),
        ("bad_fingerprint", FAIL),
        ("duplicate_within_page", FAIL),
    ],
)
def test_corrupted_page_observations_never_pass(mutation, expected):
    spec, ledger, bookend = _complete_case()
    if mutation == "unsettled":
        ledger[1]["settled"] = False
    elif mutation == "missing_identity":
        ledger[1]["item_keys"] = ["sku-3", ""]
        ledger[1]["fingerprint"] = item_fingerprint(ledger[1]["item_keys"])
    elif mutation == "bad_fingerprint":
        ledger[1]["fingerprint"] = "tampered"
    elif mutation == "duplicate_within_page":
        ledger[1]["item_keys"] = ["sku-3", "sku-3"]
        ledger[1]["fingerprint"] = item_fingerprint(ledger[1]["item_keys"])
    result = _verify(spec, ledger, bookend)
    assert result.verdict == expected
