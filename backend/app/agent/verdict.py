"""Central three-valued verdict resolution.

A pass requires positive, independent support for every non-empty requirement set.
Missing or ambiguous evidence is never treated as either success or a proven violation.
"""

from dataclasses import dataclass
from typing import Literal, Sequence

from app.models.agent import RequirementAssessment

RunStatus = Literal["passed", "failed", "inconclusive", "error", "cancelled"]

# Interruptions that prevent a complete observation. These are not violations.
INCONCLUSIVE_REASONS = {
    "missing_evidence",
    "incomplete_observation",
    "unsupported_check",
    "budget_exhausted",
    "target_unreachable",
    "verifier_rejected_report",
    "conflicting_evidence",
    "zero_requirements",
    "approval_rejected",
    "access_not_provided",
}


@dataclass(frozen=True)
class VerdictDecision:
    status: RunStatus
    reason_code: str | None


def resolve_verdict(
    requirements: Sequence[RequirementAssessment],
    *,
    interruption: str | None = None,
) -> VerdictDecision:
    """Resolve a run from requirement-level facts and a typed interruption reason.

    Cancellation is caller intent and remains cancelled. A previously established
    contradiction survives a later harness error or timeout. Harness errors are
    errors only when no violation has already been established.
    """
    if interruption == "cancelled":
        return VerdictDecision("cancelled", "cancelled")

    if any(item.verdict == "contradicted" for item in requirements):
        return VerdictDecision("failed", "requirement_contradicted")

    if interruption == "harness_error":
        return VerdictDecision("error", "harness_error")

    if not requirements:
        return VerdictDecision("inconclusive", "zero_requirements")

    undetermined = [item for item in requirements if item.verdict == "undetermined"]
    if undetermined:
        reason = next(
            (item.reason_code for item in undetermined if item.reason_code),
            interruption or "missing_evidence",
        )
        return VerdictDecision("inconclusive", reason)

    if interruption in INCONCLUSIVE_REASONS:
        return VerdictDecision("inconclusive", interruption)

    if all(item.verdict == "supported" for item in requirements):
        return VerdictDecision("passed", None)

    # Fail closed for malformed or future assessment values.
    return VerdictDecision("inconclusive", "unsupported_check")




def unresolved_requirement(
    requirement_id: str,
    requirement: str,
    *,
    reason_code: str,
    explanation: str,
) -> tuple[RequirementAssessment, VerdictDecision]:
    """Represent an unverified goal without misclassifying agent limits as product failures."""
    assessment = RequirementAssessment(
        requirement_id=requirement_id,
        requirement=requirement,
        verdict="undetermined",
        reason_code=reason_code,
        explanation=explanation[:500],
    )
    return assessment, resolve_verdict([assessment])


def assess_completion(
    requirement_id: str,
    requirement: str,
    *,
    verifier_applicable: bool,
    verifier_error: str | None,
    evidence_ref: str | None,
) -> tuple[RequirementAssessment, VerdictDecision]:
    """Translate a terminal verifier result into a conservative requirement verdict.

    A rejected/malformed report is not proof that the application violated the
    requirement. Only a supported, applicable harness verifier plus a same-run
    evidence reference can establish support. Unsupported goal shapes and missing
    evidence remain undetermined.
    """
    if not verifier_applicable:
        assessment = RequirementAssessment(
            requirement_id=requirement_id,
            requirement=requirement,
            verdict="undetermined",
            reason_code="unsupported_check",
            explanation="No independent harness verifier is registered for this requirement.",
        )
    elif verifier_error:
        assessment = RequirementAssessment(
            requirement_id=requirement_id,
            requirement=requirement,
            verdict="undetermined",
            reason_code="verifier_rejected_report",
            explanation=verifier_error[:500],
        )
    elif not evidence_ref:
        assessment = RequirementAssessment(
            requirement_id=requirement_id,
            requirement=requirement,
            verdict="undetermined",
            reason_code="missing_evidence",
            explanation="The verifier did not produce a usable same-run evidence reference.",
        )
    else:
        assessment = RequirementAssessment(
            requirement_id=requirement_id,
            requirement=requirement,
            verdict="supported",
            evidence_refs=[evidence_ref],
            explanation="The independent harness verifier accepted the report against captured browser evidence.",
        )
    return assessment, resolve_verdict([assessment])
