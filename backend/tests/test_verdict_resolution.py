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



@pytest.mark.parametrize(
    ("applicable", "error", "evidence_ref", "status", "reason"),
    [
        (True, None, "run:run-1:step:1:observation", "passed", None),
        (True, "reported value does not match captured DOM", "run:run-1:step:1:observation", "inconclusive", "verifier_rejected_report"),
        (True, None, None, "inconclusive", "missing_evidence"),
        (False, None, "run:run-1:step:1:observation", "inconclusive", "unsupported_check"),
        (False, None, None, "inconclusive", "unsupported_check"),
    ],
)
def test_terminal_completion_requires_an_applicable_verifier_and_same_run_evidence(
    applicable, error, evidence_ref, status, reason
):
    from app.agent.verdict import assess_completion

    assessment, decision = assess_completion(
        "goal:completion",
        "Inspect the requested page state",
        verifier_applicable=applicable,
        verifier_error=error,
        evidence_ref=evidence_ref,
    )
    assert decision.status == status
    assert decision.reason_code == reason
    assert assessment.verdict == ("supported" if status == "passed" else "undetermined")
    assert assessment.evidence_refs == ([evidence_ref] if status == "passed" else [])



def test_unresolved_agent_interruption_is_inconclusive_not_a_product_failure():
    from app.agent.verdict import unresolved_requirement

    for reason in ("budget_exhausted", "approval_rejected"):
        assessment, decision = unresolved_requirement(
            "goal:completion",
            "Complete the requested browser workflow",
            reason_code=reason,
            explanation="The agent could not establish the requested outcome.",
        )
        assert assessment.verdict == "undetermined"
        assert decision.status == "inconclusive"
        assert decision.reason_code == reason
