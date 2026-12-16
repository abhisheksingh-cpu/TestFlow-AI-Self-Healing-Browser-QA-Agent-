import pytest

from app.agent.verdict import resolve_verdict
from app.models.agent import RequirementAssessment


def requirement(verdict: str, *, reason_code: str | None = None) -> RequirementAssessment:
    return RequirementAssessment(
        requirement_id="r1",
        requirement="The expected result is visible",
        verdict=verdict,
        evidence_refs=["run:run-1:attempt:1:observation:2"] if verdict != "undetermined" else [],
        reason_code=reason_code,
    )


@pytest.mark.parametrize(
    ("items", "interruption", "status", "reason"),
    [
        ([requirement("supported")], None, "passed", None),
        ([requirement("contradicted")], None, "failed", "requirement_contradicted"),
        ([requirement("undetermined")], None, "inconclusive", "missing_evidence"),
        ([requirement("undetermined", reason_code="incomplete_observation")], None, "inconclusive", "incomplete_observation"),
        ([requirement("supported"), requirement("undetermined")], None, "inconclusive", "missing_evidence"),
        ([requirement("supported"), requirement("contradicted")], "budget_exhausted", "failed", "requirement_contradicted"),
        ([requirement("contradicted")], "harness_error", "failed", "requirement_contradicted"),
        ([requirement("supported")], "harness_error", "error", "harness_error"),
        ([requirement("supported")], "budget_exhausted", "inconclusive", "budget_exhausted"),
        ([requirement("supported")], "target_unreachable", "inconclusive", "target_unreachable"),
        ([requirement("supported")], "cancelled", "cancelled", "cancelled"),
        ([], None, "inconclusive", "zero_requirements"),
        ([], "harness_error", "error", "harness_error"),
        ([requirement("contradicted")], "cancelled", "cancelled", "cancelled"),
    ],
)
def test_three_valued_verdict_truth_table(items, interruption, status, reason):
    decision = resolve_verdict(items, interruption=interruption)
    assert decision.status == status
    assert decision.reason_code == reason


def test_removing_support_cannot_create_a_pass():
    supported = [requirement("supported"), requirement("supported")]
    assert resolve_verdict(supported).status == "passed"

    degraded = [requirement("supported"), requirement("undetermined")]
    assert resolve_verdict(degraded).status == "inconclusive"

    further_degraded = [requirement("undetermined"), requirement("undetermined")]
    assert resolve_verdict(further_degraded).status == "inconclusive"
