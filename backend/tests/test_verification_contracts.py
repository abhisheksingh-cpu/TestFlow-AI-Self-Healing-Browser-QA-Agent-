import hashlib

import pytest
from pydantic import ValidationError

from app.agent.contracts import (
    ContractRequirement,
    ContractScope,
    EvidenceRecord,
    RequirementEvidenceLink,
    SourceSpan,
    VerificationContract,
    VerifierCheck,
    calculate_contract_sha256,
    verify_contract_hash,
)


def make_contract(**overrides):
    goal = "Apply the coupon and verify the total changes."
    values = {
        "contract_id": "contract-1",
        "version": 1,
        "schema_version": 1,
        "verbatim_goal": goal,
        "goal_sha256": hashlib.sha256(goal.encode()).hexdigest(),
        "scope": ContractScope(target_origin="https://shop.example"),
        "requirements": (
            ContractRequirement(
                requirement_id="r1",
                source_spans=(SourceSpan(start=0, end=12),),
                source_text="Apply the coupon",
                kind="action",
                origin="explicit",
                check=VerifierCheck(
                    verifier_id="element.state",
                    verifier_version="1",
                    parameters_json='{"role":"button"}',
                ),
                support="supported",
                display_text="The coupon is applied.",
            ),
            ContractRequirement(
                requirement_id="r2",
                source_text="verify the total changes",
                kind="outcome",
                origin="explicit",
                support="unsupported",
                unsupported_reason="No registered total-change verifier is available.",
                display_text="The total change is not checked.",
            ),
        ),
        "verifier_registry_version": "registry-1",
    }
    values.update(overrides)
    return VerificationContract(**values)


def test_contract_hash_is_canonical_and_excludes_confirmation_provenance():
    contract = make_contract()
    digest = calculate_contract_sha256(contract)
    confirmed = contract.model_copy(
        update={"confirmed_by": "user-1", "confirmed_at": "2026-12-16T10:00:00Z"}
    )
    assert calculate_contract_sha256(confirmed) == digest
    assert verify_contract_hash(confirmed.model_copy(update={"contract_sha256": digest}))


def test_contract_hash_binds_exact_start_url_and_query():
    base = make_contract(schema_version=2, scope=ContractScope(
        target_origin="https://shop.example",
        start_url="https://shop.example/checkout?cart=42",
    ))
    changed = base.model_copy(update={"scope": ContractScope(
        target_origin="https://shop.example",
        start_url="https://shop.example/account?cart=42",
    )})
    assert calculate_contract_sha256(base) != calculate_contract_sha256(changed)


def test_contract_scope_rejects_mismatched_origin_credentials_and_fragments():
    with pytest.raises(ValidationError, match="origin"):
        ContractScope(target_origin="https://shop.example", start_url="https://evil.example/checkout")
    with pytest.raises(ValidationError, match="credentials"):
        ContractScope(target_origin="https://shop.example", start_url="https://user:secret@shop.example/checkout")
    with pytest.raises(ValidationError, match="fragment"):
        ContractScope(target_origin="https://shop.example", start_url="https://shop.example/checkout#payment")


def test_contract_hash_changes_when_requirement_semantics_change():
    contract = make_contract()
    changed = make_contract(
        requirements=(
            contract.requirements[0].model_copy(update={"display_text": "A different observable claim."}),
            contract.requirements[1],
        )
    )
    assert calculate_contract_sha256(changed) != calculate_contract_sha256(contract)


def test_contract_models_are_frozen_and_nested_parameters_are_not_mutable():
    contract = make_contract()
    with pytest.raises((ValidationError, TypeError)):
        contract.verbatim_goal = "silently changed"
    with pytest.raises((ValidationError, TypeError)):
        contract.requirements[0].source_text = "silently changed"
    with pytest.raises(ValidationError):
        VerifierCheck(verifier_id="x", verifier_version="1", parameters_json='["not","an","object"]')


def test_supported_requirement_requires_a_typed_verifier():
    with pytest.raises(ValidationError):
        ContractRequirement(
            requirement_id="r1",
            source_text="The page displays success",
            kind="outcome",
            origin="explicit",
            support="supported",
            display_text="Success is displayed.",
        )


def test_unsupported_requirement_must_explain_why():
    with pytest.raises(ValidationError):
        ContractRequirement(
            requirement_id="r1",
            source_text="The page looks professional",
            kind="outcome",
            origin="explicit",
            support="unsupported",
            display_text="Visual quality is not checked.",
        )


def test_confirmation_actor_and_timestamp_must_be_paired():
    with pytest.raises(ValidationError):
        make_contract(confirmed_by="user-1")


def test_evidence_requires_attempt_contract_and_content_identity():
    evidence = EvidenceRecord(
        evidence_id="ev-1",
        run_id="run-1",
        attempt_id="attempt-1",
        contract_sha256="a" * 64,
        step_sequence=4,
        browser_context_id="context-1",
        origin="https://shop.example",
        captured_at="2026-12-16T10:00:00Z",
        capture_method="dom_snapshot",
        complete=True,
        content_sha256="b" * 64,
    )
    assert evidence.attempt_id == "attempt-1"
    with pytest.raises(ValidationError):
        EvidenceRecord(
            evidence_id="ev-2",
            run_id="run-1",
            attempt_id="attempt-1",
            contract_sha256="not-a-hash",
            step_sequence=4,
            browser_context_id="context-1",
            origin="https://shop.example",
            captured_at="2026-12-16T10:00:00Z",
            capture_method="dom_snapshot",
            complete=True,
            content_sha256="b" * 64,
        )


def test_assessment_link_is_scoped_to_requirement_and_verifier_version():
    link = RequirementEvidenceLink(
        requirement_id="r1",
        evidence_id="ev-1",
        verifier_id="element.state",
        verifier_version="1",
        verdict="supported",
        assessed_at="2026-12-16T10:00:01Z",
    )
    assert link.verifier_version == "1"
