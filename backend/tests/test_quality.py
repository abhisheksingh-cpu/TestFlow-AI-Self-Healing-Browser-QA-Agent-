from datetime import UTC, datetime
from types import SimpleNamespace

from app.quality import build_quality_insights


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
