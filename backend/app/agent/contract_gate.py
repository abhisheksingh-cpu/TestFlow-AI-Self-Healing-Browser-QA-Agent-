"""Fail-closed validation for persisted contract-backed run verdicts."""
from __future__ import annotations

from typing import Any, Sequence
from hashlib import sha256
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.agent.contracts import (
    EvidenceRecord,
    RequirementEvidenceLink,
    VerificationContract,
    calculate_contract_sha256,
)
from app.agent.verifiers import is_registered_verifier


def validate_contract_result(
    *,
    contract_data: dict[str, Any] | None,
    stored_contract_sha256: str | None,
    run_id: str,
    run_url: str,
    attempt_id: str | None,
    evidence_data: Sequence[dict[str, Any]],
    assessment_data: Sequence[dict[str, Any]],
) -> tuple[str, str | None]:
    """Return (status, reason) from persisted, provenance-checked records.

    No free-form evidence reference, model narrative, or caller-supplied boolean
    can establish support. Every contract requirement must have a matching,
    version-pinned assessment backed by complete evidence from this run/attempt.
    """
    if not contract_data or not stored_contract_sha256 or not attempt_id:
        return "inconclusive", "missing_confirmed_contract"

    try:
        contract = VerificationContract.model_validate(contract_data)
    except ValidationError:
        return "inconclusive", "invalid_contract"

    if not contract.confirmed_by or not contract.confirmed_at:
        return "inconclusive", "unconfirmed_contract"
    digest = calculate_contract_sha256(contract)
    if digest != stored_contract_sha256 or contract.contract_sha256 != stored_contract_sha256:
        return "inconclusive", "contract_hash_mismatch"
    if sha256(contract.verbatim_goal.encode("utf-8")).hexdigest() != contract.goal_sha256:
        return "inconclusive", "goal_hash_mismatch"
    if not contract.scope.target_origin:
        return "inconclusive", "missing_contract_scope"
    run_origin = urlsplit(run_url)
    contract_origin = urlsplit(contract.scope.target_origin)
    if not run_origin.scheme or not run_origin.netloc:
        return "inconclusive", "contract_origin_mismatch"
    if (run_origin.scheme.lower(), run_origin.netloc.lower()) != (
        contract_origin.scheme.lower(), contract_origin.netloc.lower()
    ):
        return "inconclusive", "contract_origin_mismatch"

    requirements = {item.requirement_id: item for item in contract.requirements}
    if not requirements:
        return "inconclusive", "zero_requirements"
    if not any(item.kind == "outcome" for item in contract.requirements):
        return "inconclusive", "missing_outcome_requirement"
    if len(requirements) != len(contract.requirements):
        return "inconclusive", "duplicate_requirement_id"
    for requirement in contract.requirements:
        if requirement.support == "supported" and requirement.check is not None:
            if not is_registered_verifier(requirement.check.verifier_id, requirement.check.verifier_version):
                return "inconclusive", "unsupported_verifier"

    evidence_by_id: dict[str, EvidenceRecord] = {}
    for raw in evidence_data:
        try:
            record = EvidenceRecord.model_validate(raw)
        except ValidationError:
            continue
        if (
            record.run_id == run_id
            and record.attempt_id == attempt_id
            and record.contract_sha256 == digest
            and record.complete
        ):
            evidence_by_id[record.evidence_id] = record

    valid_verdicts: dict[str, list[str]] = {key: [] for key in requirements}
    for raw in assessment_data:
        try:
            link = RequirementEvidenceLink.model_validate(raw)
        except ValidationError:
            continue
        requirement = requirements.get(link.requirement_id)
        evidence = evidence_by_id.get(link.evidence_id)
        if requirement is None or evidence is None or requirement.check is None:
            continue
        if (
            link.verifier_id != requirement.check.verifier_id
            or link.verifier_version != requirement.check.verifier_version
        ):
            continue
        if requirement.trigger_step_sequence is not None and evidence.step_sequence < requirement.trigger_step_sequence:
            continue
        if contract.scope.target_origin and evidence.origin.rstrip("/") != contract.scope.target_origin.rstrip("/"):
            continue
        valid_verdicts[link.requirement_id].append(link.verdict)

    # A proven contradiction is a failure, but only when its evidence passed
    # the same provenance and verifier-version checks as positive evidence.
    if any("contradicted" in values for values in valid_verdicts.values()):
        return "failed", "requirement_contradicted"

    for requirement_id, requirement in requirements.items():
        values = valid_verdicts[requirement_id]
        if requirement.support != "supported" or requirement.check is None:
            return "inconclusive", "unsupported_check"
        if not values:
            return "inconclusive", "missing_requirement_evidence"
        if any(value != "supported" for value in values):
            return "inconclusive", "undetermined_requirement"

    return "passed", None
