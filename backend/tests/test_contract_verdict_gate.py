import hashlib

from app.agent.contract_gate import validate_contract_result
from app.agent.contracts import (
    ContractRequirement,
    ContractScope,
    EvidenceRecord,
    RequirementEvidenceLink,
    VerificationContract,
    VerifierCheck,
    calculate_contract_sha256,
)


def fixture_records(*, confirmed=True):
    goal = "Submit the form and verify the confirmation message."
    check = VerifierCheck(
        verifier_id="element.text",
        verifier_version="2",
        parameters_json='{"role":"status"}',
        expected_json='"Submitted"',
    )
    contract = VerificationContract(
        contract_id="contract-1",
        version=1,
        schema_version=1,
        verbatim_goal=goal,
        goal_sha256=hashlib.sha256(goal.encode()).hexdigest(),
        scope=ContractScope(target_origin="https://app.example"),
        requirements=(
            ContractRequirement(
                requirement_id="r-action",
                source_text="Submit the form",
                kind="action",
                origin="explicit",
                check=check,
                support="supported",
                display_text="The form is submitted.",
            ),
            ContractRequirement(
                requirement_id="r-outcome",
                source_text="verify the confirmation message",
                kind="outcome",
                origin="explicit",
                check=check,
                trigger_step_sequence=5,
                support="supported",
                display_text="The confirmation message is displayed.",
            ),
        ),
        verifier_registry_version="registry-2",
        confirmed_by="user-1" if confirmed else None,
        confirmed_at="2026-12-16T10:00:00Z" if confirmed else None,
    )
    digest = calculate_contract_sha256(contract)
    contract = contract.model_copy(update={"contract_sha256": digest})
    evidence = []
    assessments = []
    for index, requirement in enumerate(contract.requirements, start=1):
        evidence_id = f"evidence-{index}"
        evidence.append(EvidenceRecord(
            evidence_id=evidence_id,
            run_id="run-1",
            attempt_id="attempt-1",
            contract_sha256=digest,
            step_sequence=5 if requirement.requirement_id == "r-outcome" else 2,
            browser_context_id="context-1",
            origin="https://app.example",
            captured_at="2026-12-16T10:00:01Z",
            capture_method="dom_snapshot",
            complete=True,
            content_sha256=hashlib.sha256(evidence_id.encode()).hexdigest(),
        ).model_dump(mode="json"))
        assessments.append(RequirementEvidenceLink(
            requirement_id=requirement.requirement_id,
            evidence_id=evidence_id,
            verifier_id=check.verifier_id,
            verifier_version=check.verifier_version,
            verdict="supported",
            assessed_at="2026-12-16T10:00:02Z",
        ).model_dump(mode="json"))
    return contract, evidence, assessments


def resolve(contract, evidence, assessments, *, run="run-1", attempt="attempt-1", digest=None):
    return validate_contract_result(
        contract_data=contract.model_dump(mode="json") if contract else None,
        stored_contract_sha256=digest or (contract.contract_sha256 if contract else None),
        run_id=run,
        run_url="https://app.example",
        attempt_id=attempt,
        evidence_data=evidence,
        assessment_data=assessments,
    )


def test_all_confirmed_requirements_with_matching_complete_evidence_pass():
    contract, evidence, assessments = fixture_records()
    assert resolve(contract, evidence, assessments) == ("passed", None)


def test_unconfirmed_contract_cannot_pass():
    contract, evidence, assessments = fixture_records(confirmed=False)
    assert resolve(contract, evidence, assessments) == ("inconclusive", "unconfirmed_contract")


def test_missing_contract_cannot_pass():
    assert validate_contract_result(
        contract_data=None, stored_contract_sha256=None, run_id="run-1",
        run_url="https://app.example", attempt_id="attempt-1", evidence_data=[], assessment_data=[]
    ) == ("inconclusive", "missing_confirmed_contract")


def test_evidence_from_another_run_or_attempt_is_not_accepted():
    contract, evidence, assessments = fixture_records()
    assert resolve(contract, evidence, assessments, run="other-run") == (
        "inconclusive", "missing_requirement_evidence"
    )
    assert resolve(contract, evidence, assessments, attempt="other-attempt") == (
        "inconclusive", "missing_requirement_evidence"
    )


def test_incomplete_evidence_cannot_support_a_requirement():
    contract, evidence, assessments = fixture_records()
    evidence[0]["complete"] = False
    assert resolve(contract, evidence, assessments) == (
        "inconclusive", "missing_requirement_evidence"
    )


def test_verifier_version_must_match_the_confirmed_contract():
    contract, evidence, assessments = fixture_records()
    assessments[0]["verifier_version"] = "999"
    assert resolve(contract, evidence, assessments) == (
        "inconclusive", "missing_requirement_evidence"
    )


def test_observation_before_requirement_trigger_is_ignored():
    contract, evidence, assessments = fixture_records()
    evidence[1]["step_sequence"] = 4
    assert resolve(contract, evidence, assessments) == (
        "inconclusive", "missing_requirement_evidence"
    )


def test_contract_hash_tampering_is_rejected():
    contract, evidence, assessments = fixture_records()
    tampered = contract.model_copy(update={"verifier_registry_version": "registry-tampered"})
    assert resolve(tampered, evidence, assessments, digest=contract.contract_sha256) == (
        "inconclusive", "contract_hash_mismatch"
    )


def test_every_requirement_needs_its_own_assessment():
    contract, evidence, assessments = fixture_records()
    assert resolve(contract, evidence, assessments[:1]) == (
        "inconclusive", "missing_requirement_evidence"
    )


def test_a_proven_contradiction_fails_the_contract():
    contract, evidence, assessments = fixture_records()
    assessments[1]["verdict"] = "contradicted"
    assert resolve(contract, evidence, assessments) == ("failed", "requirement_contradicted")


def test_unrecognized_requirement_or_verifier_cannot_become_supported():
    contract, evidence, assessments = fixture_records()
    assessments[0]["requirement_id"] = "not-in-contract"
    assert resolve(contract, evidence, assessments) == (
        "inconclusive", "missing_requirement_evidence"
    )



def test_contract_goal_hash_must_match_the_verbatim_goal():
    contract, evidence, assessments = fixture_records()
    tampered = contract.model_copy(update={"goal_sha256": "c" * 64})
    tampered = tampered.model_copy(update={"contract_sha256": calculate_contract_sha256(tampered)})
    assert resolve(tampered, evidence, assessments) == ("inconclusive", "goal_hash_mismatch")


def test_contract_origin_must_match_the_run_origin():
    contract, evidence, assessments = fixture_records()
    assert validate_contract_result(
        contract_data=contract.model_dump(mode="json"),
        stored_contract_sha256=contract.contract_sha256,
        run_id="run-1",
        run_url="https://other.example",
        attempt_id="attempt-1",
        evidence_data=evidence,
        assessment_data=assessments,
    ) == ("inconclusive", "contract_origin_mismatch")


def test_contract_cannot_pass_with_an_unregistered_verifier_version():
    contract, evidence, assessments = fixture_records()
    requirements = list(contract.requirements)
    requirements[0] = requirements[0].model_copy(
        update={"check": requirements[0].check.model_copy(update={"verifier_version": "999"})}
    )
    changed = contract.model_copy(update={"requirements": tuple(requirements)})
    changed = changed.model_copy(update={"contract_sha256": calculate_contract_sha256(changed)})
    assert resolve(changed, evidence, assessments) == ("inconclusive", "unsupported_verifier")
