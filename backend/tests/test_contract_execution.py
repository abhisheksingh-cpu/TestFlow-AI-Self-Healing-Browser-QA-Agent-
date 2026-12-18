import hashlib

import pytest

from app.agent.contract_execution import capture_contract_evidence
from app.agent.contract_gate import validate_contract_result
from app.agent.contracts import (
    ContractRequirement,
    ContractScope,
    VerificationContract,
    VerifierCheck,
    calculate_contract_sha256,
)
from app.models.agent import Observation


class SnapshotBrowser:
    def __init__(self, title: str, structures=None):
        self.title = title
        self.structures = structures or []

    async def observe(self, _max_elements: int):
        return Observation(
            url="https://shop.example/checkout",
            title=self.title,
            visible_text="Order confirmation",
            elements=[],
            structures=self.structures,
        )


def make_contract(*, supported=True):
    goal = "Verify the order confirmation title."
    requirement = ContractRequirement(
        requirement_id="order-title",
        source_text=goal,
        kind="outcome",
        origin="explicit",
        check=VerifierCheck(
            verifier_id="page.title",
            verifier_version="1",
            parameters_json='{"match":"exact"}',
            expected_json='"Order confirmed"',
        ) if supported else None,
        support="supported" if supported else "unsupported",
        unsupported_reason=None if supported else "No registered verifier is available.",
        display_text="The page title is Order confirmed.",
    )
    contract = VerificationContract(
        contract_id="contract-1",
        version=1,
        schema_version=2,
        verbatim_goal=goal,
        goal_sha256=hashlib.sha256(goal.encode()).hexdigest(),
        scope=ContractScope(
            target_origin="https://shop.example",
            start_url="https://shop.example/checkout",
        ),
        requirements=(requirement,),
        verifier_registry_version="1",
        confirmed_by="user-1",
        confirmed_at="2026-12-17T00:00:00Z",
    )
    return contract.model_copy(update={"contract_sha256": calculate_contract_sha256(contract)})


async def assess(title: str, *, supported=True):
    contract = make_contract(supported=supported)
    evidence, assessments = await capture_contract_evidence(
        SnapshotBrowser(title),
        contract.model_dump(mode="json"),
        "run-1",
        "attempt-1",
        3,
        100,
    )
    status = validate_contract_result(
        contract_data=contract.model_dump(mode="json"),
        stored_contract_sha256=contract.contract_sha256,
        run_id="run-1",
        run_url="https://shop.example/checkout",
        attempt_id="attempt-1",
        evidence_data=[evidence.model_dump(mode="json")],
        assessment_data=[item.model_dump(mode="json") for item in assessments],
    )
    return status


@pytest.mark.asyncio
async def test_matching_confirmed_title_passes():
    assert await assess("Order confirmed") == ("passed", None)


@pytest.mark.asyncio
async def test_heading_verifier_uses_structural_heading_observation():
    goal = 'Verify that the main page heading is exactly "Writing tests".'
    requirement = ContractRequirement(
        requirement_id="main-heading",
        source_text=goal,
        kind="outcome",
        origin="explicit",
        check=VerifierCheck(
            verifier_id="element.text",
            verifier_version="2",
            parameters_json='{"accessible_name":"Writing tests","match":"exact","role":"heading"}',
            expected_json='"Writing tests"',
        ),
        support="supported",
        display_text="Main page heading is exactly Writing tests.",
    )
    contract = VerificationContract(
        contract_id="heading-contract",
        version=1,
        schema_version=2,
        verbatim_goal=goal,
        goal_sha256=hashlib.sha256(goal.encode()).hexdigest(),
        scope=ContractScope(
            target_origin="https://shop.example",
            start_url="https://shop.example/checkout",
        ),
        requirements=(requirement,),
        verifier_registry_version="1",
        confirmed_by="user-1",
        confirmed_at="2026-12-17T00:00:00Z",
    )
    contract = contract.model_copy(update={"contract_sha256": calculate_contract_sha256(contract)})
    evidence, assessments = await capture_contract_evidence(
        SnapshotBrowser(
            "Writing tests | Playwright",
            structures=[{"kind": "heading", "text": "Writing tests", "label": ""}],
        ),
        contract.model_dump(mode="json"),
        "run-heading",
        "attempt-heading",
        1,
        100,
    )

    status = validate_contract_result(
        contract_data=contract.model_dump(mode="json"),
        stored_contract_sha256=contract.contract_sha256,
        run_id="run-heading",
        run_url="https://shop.example/checkout",
        attempt_id="attempt-heading",
        evidence_data=[evidence.model_dump(mode="json")],
        assessment_data=[item.model_dump(mode="json") for item in assessments],
    )

    assert assessments[0].verdict == "supported"
    assert status == ("passed", None)


@pytest.mark.asyncio
async def test_mismatching_confirmed_title_fails():
    assert await assess("Checkout") == ("failed", "requirement_contradicted")


@pytest.mark.asyncio
async def test_unsupported_requirement_remains_inconclusive():
    assert await assess("Order confirmed", supported=False) == ("inconclusive", "unsupported_check")
