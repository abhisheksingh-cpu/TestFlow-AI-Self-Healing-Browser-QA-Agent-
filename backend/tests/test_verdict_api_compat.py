from datetime import UTC, datetime

from app.models.api import RunSummary


def test_run_summary_accepts_inconclusive_and_reason_metadata():
    run = RunSummary(
        id="a" * 32,
        url="https://example.com",
        goal="Verify the page",
        status="inconclusive",
        created_at=datetime.now(UTC),
        reason_code="missing_evidence",
        verdict_version=2,
        requirement_results=[{
            "requirement": "The confirmation is visible",
            "result": "undetermined",
            "reason_code": "missing_evidence",
            "evidence_refs": [],
            "resolution": "Capture a settled confirmation state",
        }],
    )
    assert run.status == "inconclusive"
    assert run.reason_code == "missing_evidence"
    assert run.requirement_results[0]["result"] == "undetermined"


def test_run_summary_tolerates_unknown_future_status_as_non_success():
    run = RunSummary(
        id="b" * 32,
        url="https://example.com",
        goal="Verify the page",
        status="future_terminal_state",
        created_at=datetime.now(UTC),
    )
    assert run.status == "future_terminal_state"
    assert run.status != "passed"
