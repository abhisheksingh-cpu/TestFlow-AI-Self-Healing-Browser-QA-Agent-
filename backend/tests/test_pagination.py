from copy import deepcopy

from app.agent.pagination import (
    FAIL,
    INCONCLUSIVE,
    PASS,
    item_fingerprint,
    verify_pagination_ledger,
)


def _page(ordinal, path, keys, *, next_path=None, witness=None, settled=True):
    return {
        "ordinal": ordinal,
        "requested_url": f"https://shop.test/{path}",
        "final_url": f"https://shop.test/{path}",
        "next_url": f"https://shop.test/{next_path}" if next_path else None,
        "item_keys": list(keys),
        "fingerprint": item_fingerprint(keys),
        "settled": settled,
        "terminal_witness": witness,
    }


def _fixture():
    pages = [
        _page(1, "catalogue?page=1", ["sku-1", "sku-2"], next_path="catalogue?page=2"),
        _page(2, "catalogue?page=2", ["sku-3", "sku-4"], witness={"kind": "page_count", "value": 2}),
    ]
    spec = {
        "entry_url": "https://shop.test/catalogue?page=1",
        "max_pages": 5,
        "max_items": 10,
        "expected_total": 4,
    }
    bookend = {"entry_fingerprint": pages[0]["fingerprint"]}
    return spec, pages, bookend


def test_complete_contiguous_ledger_passes():
    spec, pages, bookend = _fixture()
    result = verify_pagination_ledger(spec, pages, final_observation=bookend)
    assert result.verdict == PASS
    assert result.item_keys == ("sku-1", "sku-2", "sku-3", "sku-4")
    assert result.reasons == ()


def test_skipped_page_or_wrong_next_target_fails():
    spec, pages, bookend = _fixture()
    pages[0]["next_url"] = "https://shop.test/catalogue?page=3"
    result = verify_pagination_ledger(spec, pages, final_observation=bookend)
    assert result.verdict == FAIL
    assert any("next-link target" in reason for reason in result.reasons)


def test_cross_page_duplicate_fails():
    spec, pages, bookend = _fixture()
    pages[1]["item_keys"] = ["sku-2", "sku-4"]
    pages[1]["fingerprint"] = item_fingerprint(pages[1]["item_keys"])
    spec["expected_total"] = 4
    result = verify_pagination_ledger(spec, pages, final_observation=bookend)
    assert result.verdict == FAIL
    assert any("Duplicate item identity across pages" in reason for reason in result.reasons)


def test_repeated_page_url_fails_as_loop():
    spec, pages, bookend = _fixture()
    pages[1]["requested_url"] = pages[0]["requested_url"]
    pages[1]["final_url"] = pages[0]["final_url"]
    result = verify_pagination_ledger(spec, pages, final_observation=bookend)
    assert result.verdict == FAIL
    assert any("loop" in reason.lower() for reason in result.reasons)


def test_missing_terminal_witness_is_inconclusive_not_pass():
    spec, pages, bookend = _fixture()
    pages[-1]["terminal_witness"] = None
    result = verify_pagination_ledger(spec, pages, final_observation=bookend)
    assert result.verdict == INCONCLUSIVE


def test_unsettled_page_is_inconclusive():
    spec, pages, bookend = _fixture()
    pages[1]["settled"] = False
    result = verify_pagination_ledger(spec, pages, final_observation=bookend)
    assert result.verdict == INCONCLUSIVE


def test_first_page_bookend_drift_is_inconclusive():
    spec, pages, bookend = _fixture()
    changed = deepcopy(bookend)
    changed["entry_fingerprint"] = "different-snapshot"
    result = verify_pagination_ledger(spec, pages, final_observation=changed)
    assert result.verdict == INCONCLUSIVE
    assert any("DATASET_MUTATED" in reason for reason in result.reasons)


def test_tampered_item_fingerprint_fails():
    spec, pages, bookend = _fixture()
    pages[0]["fingerprint"] = "not-the-recorded-fingerprint"
    result = verify_pagination_ledger(spec, pages, final_observation=bookend)
    assert result.verdict == FAIL


def test_declared_total_mismatch_fails():
    spec, pages, bookend = _fixture()
    spec["expected_total"] = 5
    result = verify_pagination_ledger(spec, pages, final_observation=bookend)
    assert result.verdict == FAIL


def test_missing_bookend_is_inconclusive_by_default():
    spec, pages, _bookend = _fixture()
    result = verify_pagination_ledger(spec, pages)
    assert result.verdict == INCONCLUSIVE


def test_page_budget_exceeded_fails():
    spec, pages, bookend = _fixture()
    spec["max_pages"] = 1
    result = verify_pagination_ledger(spec, pages, final_observation=bookend)
    assert result.verdict == FAIL


def test_missing_item_identity_is_inconclusive():
    spec, pages, bookend = _fixture()
    pages[0]["item_keys"] = ["sku-1", ""]
    pages[0]["fingerprint"] = item_fingerprint(pages[0]["item_keys"])
    bookend["entry_fingerprint"] = pages[0]["fingerprint"]
    result = verify_pagination_ledger(spec, pages, final_observation=bookend)
    assert result.verdict == INCONCLUSIVE
