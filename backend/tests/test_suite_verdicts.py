from app.suite_runner import rollup_suite_status


def test_suite_requires_nonempty_all_passed_children():
    assert rollup_suite_status([], 0) == "inconclusive"
    assert rollup_suite_status(["passed"], 2) == "inconclusive"
    assert rollup_suite_status(["passed", "passed"], 2) == "passed"


def test_failed_precedes_error_and_inconclusive():
    assert rollup_suite_status(["error", "inconclusive", "failed"], 3) == "failed"


def test_error_precedes_inconclusive():
    assert rollup_suite_status(["inconclusive", "error"], 2) == "error"
    assert rollup_suite_status(["error"], 2) == "error"


def test_verified_failure_survives_missing_expected_children():
    assert rollup_suite_status(["failed"], 2) == "failed"


def test_cancelled_or_skipped_child_is_inconclusive():
    assert rollup_suite_status(["passed", "cancelled"], 2) == "inconclusive"
    assert rollup_suite_status(["passed", "skipped"], 2) == "inconclusive"


def test_explicit_suite_cancellation_stays_cancelled():
    assert rollup_suite_status(["passed"], 1, suite_cancelled=True) == "cancelled"
