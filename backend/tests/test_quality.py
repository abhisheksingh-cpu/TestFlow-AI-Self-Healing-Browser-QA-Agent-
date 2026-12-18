from datetime import UTC, datetime
from types import SimpleNamespace

from app.quality import build_quality_insights, classify_reproduction


def run(status, url="https://example.com/app", goal="Check dashboard"):
    return SimpleNamespace(
        status=status, url=url, goal=goal, id=status, summary=None,
        created_at=datetime.now(UTC),
    )


def test_flags_mixed_outcomes_for_same_test():
    result = build_quality_insights([run("passed"), run("failed"), run("passed")])
    assert result["flaky_tests"] == 1
    assert result["tests"][0]["flaky"] is True
    assert result["tests"][0]["pass_rate"] == 66.7


def test_normalizes_trailing_slash_and_goal_whitespace():
    result = build_quality_insights([
        run("passed", "https://example.com/app/", "Check   dashboard"),
        run("passed", "https://example.com/app", " check dashboard "),
    ])
    assert result["repeated_tests"] == 1
    assert result["tests"][0]["completed_runs"] == 2


def test_does_not_treat_unfinished_runs_as_failures():
    result = build_quality_insights([run("running"), run("queued")])
    assert result["completed_runs"] == 0
    assert result["flaky_tests"] == 0
    assert result["tests"] == []


def test_inconclusive_is_visible_and_excluded_from_pass_rate_denominator_when_cancelled():
    result = build_quality_insights([
        run("passed"), run("inconclusive"), run("cancelled")
    ])
    signal = result["tests"][0]
    assert signal["inconclusive"] == 1
    assert signal["pass_rate"] == 50.0
    assert signal["flaky"] is False
    assert result["recent_failures"][0]["status"] == "inconclusive"


def test_reproduction_requires_matching_failure_reason_to_be_confirmed():
    assert classify_reproduction("failed", "assertion_mismatch", "failed", "assertion_mismatch") == "reproduced"
    assert classify_reproduction("failed", "assertion_mismatch", "error", "browser_crash") == "inconclusive"
    assert classify_reproduction("failed", "assertion_mismatch", "failed", None) == "inconclusive"


def test_successful_reproduction_means_original_failure_did_not_repeat():
    assert classify_reproduction("failed", "assertion_mismatch", "passed", None) == "not_reproduced"


def test_active_reproduction_remains_pending():
    assert classify_reproduction("failed", "assertion_mismatch", "running", None) == "pending"
