import json

import pytest

from app.agent.contracts import ContractScope, verify_contract_hash
from app.agent.contract_compiler import ContractCompilationError, compile_goal_draft


class FakeLLM:
    def __init__(self, response: str):
        self.response = response
        self.prompt = ""

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        self.prompt = prompt
        return self.response


def response(requirements, unmapped_spans=None):
    return json.dumps({
        "requirements": requirements,
        "unmapped_spans": unmapped_spans or [],
    })


def supported(start, end, *, verifier="page.title", version="1", params=None, expected="Order confirmed"):
    return {
        "start": start,
        "end": end,
        "kind": "outcome",
        "origin": "explicit",
        "support": "supported",
        "verifier_id": verifier,
        "verifier_version": version,
        "parameters": params or {"match": "contains"},
        "expected": expected,
        "unsupported_reason": None,
    }


@pytest.mark.asyncio
async def test_compiler_returns_unconfirmed_hashed_draft_and_preserves_verbatim_goal():
    goal = "Verify that the page title contains Order confirmed"
    llm = FakeLLM(response([supported(0, len(goal))]))
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://shop.example"),
        llm=llm,
        compiler_model="gemini-test",
    )
    assert draft.verbatim_goal == goal
    assert draft.confirmed_by is None
    assert draft.confirmed_at is None
    assert verify_contract_hash(draft)
    assert draft.requirements[0].source_text == goal
    assert draft.requirements[0].display_text.startswith("Page title")
    assert json.dumps(goal, ensure_ascii=False) in llm.prompt
    assert "goal is supplied as a JSON string" in llm.prompt


@pytest.mark.asyncio
async def test_unknown_verifier_is_downgraded_to_unsupported_not_trusted():
    goal = "Verify that the page title contains Order confirmed"
    item = supported(0, len(goal), version="999")
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://shop.example"),
        llm=FakeLLM(response([item])),
        compiler_model="gemini-test",
    )
    requirement = draft.requirements[0]
    assert requirement.support == "unsupported"
    assert requirement.check is None
    assert "not registered" in requirement.unsupported_reason


@pytest.mark.asyncio
async def test_every_non_whitespace_character_must_be_mapped_or_explicitly_unmapped():
    goal = "Open cart and verify total"
    item = supported(0, 9)
    with pytest.raises(ContractCompilationError, match="unmapped text"):
        await compile_goal_draft(
            goal=goal,
            scope=ContractScope(target_origin="https://shop.example"),
            llm=FakeLLM(response([item])),
            compiler_model="gemini-test",
        )


@pytest.mark.asyncio
async def test_unmapped_spans_are_preserved_as_explicit_unsupported_requirements():
    goal = "Check that the page feels delightful"
    item = {
        "start": 0,
        "end": 5,
        "kind": "outcome",
        "origin": "explicit",
        "support": "unsupported",
        "verifier_id": None,
        "verifier_version": None,
        "parameters": {},
        "expected": None,
        "unsupported_reason": "Subjective quality has no deterministic verifier.",
    }
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://shop.example"),
        llm=FakeLLM(response([item], [{"start": 6, "end": len(goal)}])),
        compiler_model="gemini-test",
    )
    assert draft.requirements[0].support == "unsupported"
    assert draft.requirements[0].display_text.startswith("Not checked:")
    assert draft.requirements[1].kind == "unmapped"
    assert draft.requirements[1].source_text == goal[6:]
    assert draft.requirements[1].support == "unsupported"


@pytest.mark.asyncio
async def test_overlapping_source_spans_are_rejected():
    goal = "Open cart and verify total"
    first = supported(0, 9)
    second = supported(5, len(goal), expected="total")
    with pytest.raises(ContractCompilationError, match="overlap"):
        await compile_goal_draft(
            goal=goal,
            scope=ContractScope(target_origin="https://shop.example"),
            llm=FakeLLM(response([first, second])),
            compiler_model="gemini-test",
        )


@pytest.mark.asyncio
async def test_malformed_json_schema_is_rejected():
    with pytest.raises(ContractCompilationError, match="schema"):
        await compile_goal_draft(
            goal="Verify title",
            scope=ContractScope(target_origin="https://shop.example"),
            llm=FakeLLM('{"requirements":[{"start":"zero"}]}'),
            compiler_model="gemini-test",
        )


@pytest.mark.asyncio
async def test_timeout_is_reported_without_creating_a_contract():
    class SlowLLM:
        async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
            import asyncio
            await asyncio.sleep(0.05)
            return "{}"

    with pytest.raises(ContractCompilationError, match="timed out"):
        await compile_goal_draft(
            goal="Verify title",
            scope=ContractScope(target_origin="https://shop.example"),
            llm=SlowLLM(),
            compiler_model="gemini-test",
            timeout_seconds=0.001,
        )


@pytest.mark.asyncio
async def test_goal_limit_and_empty_goal_are_rejected_before_llm_call():
    llm = FakeLLM("{}")
    with pytest.raises(ContractCompilationError, match="empty"):
        await compile_goal_draft(
            goal=" ",
            scope=ContractScope(target_origin="https://shop.example"),
            llm=llm,
            compiler_model="gemini-test",
        )
    with pytest.raises(ContractCompilationError, match="5000"):
        await compile_goal_draft(
            goal="x" * 5001,
            scope=ContractScope(target_origin="https://shop.example"),
            llm=llm,
            compiler_model="gemini-test",
        )


@pytest.mark.asyncio
async def test_action_requirement_is_not_misrepresented_as_proven_by_final_page_state():
    goal = "Click Submit"
    item = supported(0, len(goal), verifier="element.state", params={
        "role": "button",
        "accessible_name": "Submit",
        "state_key": "pressed",
    }, expected=True)
    item["kind"] = "action"
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://shop.example"),
        llm=FakeLLM(response([item])),
        compiler_model="gemini-test",
    )
    requirement = draft.requirements[0]
    assert requirement.kind == "action"
    assert requirement.support == "unsupported"
    assert requirement.check is None
    assert "cannot yet establish" in requirement.unsupported_reason


@pytest.mark.asyncio
async def test_supported_outcome_without_expected_value_is_downgraded():
    goal = "Verify that the page title contains Order confirmed"
    item = supported(0, len(goal))
    item["expected"] = None
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://shop.example"),
        llm=FakeLLM(response([item])),
        compiler_model="gemini-test",
    )
    assert draft.requirements[0].support == "unsupported"
    assert draft.requirements[0].check is None


@pytest.mark.asyncio
async def test_compiler_accepts_goal_at_5000_character_limit():
    goal = "x" * 5000
    item = {
        "start": 0,
        "end": len(goal),
        "kind": "outcome",
        "origin": "explicit",
        "support": "unsupported",
        "verifier_id": None,
        "verifier_version": None,
        "parameters": {},
        "expected": None,
        "unsupported_reason": "No deterministic verifier is available for this clause.",
    }
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://shop.example"),
        llm=FakeLLM(response([item])),
        compiler_model="gemini-test",
    )
    assert draft.verbatim_goal == goal
    assert draft.requirements[0].source_text == goal
