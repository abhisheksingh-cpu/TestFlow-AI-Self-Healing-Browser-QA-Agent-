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
