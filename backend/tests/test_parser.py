import json

import pytest

from app.agent.parser import ActionParseError, _retry_context, get_next_action, get_next_plan
from app.cache import MemoryCache
from app.llm.base import LLMError
from app.llm.fake import FakeLLM
from app.models.agent import Observation, PageElement
from tests.fakes import CLICK_1, CLICK_3, TYPE_1, TYPE_2, make_obs, plan_reply, reply

OBS = make_obs("Sign up")


async def test_valid_reply_is_parsed():
    action = await get_next_action("p", OBS, FakeLLM([CLICK_1]))
    assert action.action == "click" and action.element_ref == 1


async def test_retries_with_error_feedback():
    llm = FakeLLM([reply(action="click"), CLICK_1])
    action = await get_next_action("p", OBS, llm)
    assert action.element_ref == 1
    assert "needs element_ref" in llm.prompts[1]
    assert "Valid element_ref values on the current page: 1" in llm.prompts[1]
    assert "Sign up" not in llm.prompts[1]


async def test_unknown_element_ref_is_rejected_then_retried_with_valid_refs():
    llm = FakeLLM([reply(action="click", element_ref=99), CLICK_1])
    action = await get_next_action("p", OBS, llm)
    assert action.element_ref == 1
    retry = llm.prompts[1]
    assert "element_ref 99 does not exist" in retry
    assert "Valid element_ref values on the current page: 1" in retry
    assert "Sign up" not in retry
    assert "never reuse an ID from another page" in retry
    assert "use null element_ref" in retry


async def test_invalid_ref_recovers_when_reasoning_uniquely_names_visible_element():
    observation = make_obs("Travel", "History")
    llm = FakeLLM([reply(action="click", element_ref=41, reasoning="Click the Travel category link")])
    action = await get_next_action("p", observation, llm)
    assert action.action == "click"
    assert action.element_ref == 1
    assert len(llm.prompts) == 1

async def test_invalid_ref_recovers_from_explicit_exact_target_label():
    observation = make_obs("Travel", "History")
    llm = FakeLLM([reply(
        action="click",
        element_ref=41,
        reasoning="Open the requested category",
        target_label="Travel",
    )])
    action = await get_next_action("p", observation, llm)
    assert action.element_ref == 1
    assert len(llm.prompts) == 1


async def test_explicit_target_label_must_match_one_current_element():
    observation = make_obs("Travel", "Travel")
    llm = FakeLLM([
        reply(action="click", element_ref=41, reasoning="Open the requested category", target_label="Travel"),
        CLICK_1,
    ])
    action = await get_next_action("p", observation, llm)
    assert action.element_ref == 1
    assert "element_ref 41 does not exist" in llm.prompts[1]


async def test_invalid_ref_is_not_guessed_when_reasoning_matches_multiple_elements():
    observation = make_obs("Travel", "Travel")
    llm = FakeLLM([
        reply(action="click", element_ref=41, reasoning="Click Travel"),
        CLICK_1,
    ])
    action = await get_next_action("p", observation, llm)
    assert action.element_ref == 1
    assert "element_ref 41 does not exist" in llm.prompts[1]


async def test_empty_observation_retry_explains_no_valid_element_refs():
    llm = FakeLLM([reply(action="click", element_ref=41), reply(action="press_key", value="Enter", element_ref=None)])
    action = await get_next_action("p", make_obs(), llm)
    assert action.action == "press_key"
    assert "Available element references: none." in llm.prompts[1]
    assert "use null element_ref" in llm.prompts[1]


async def test_gives_up_after_max_retries():
    llm = FakeLLM(["not json"] * 3)
    with pytest.raises(ActionParseError):
        await get_next_action("p", OBS, llm)


async def test_json_in_code_fence_is_accepted():
    action = await get_next_action("p", OBS, FakeLLM([f"```json\n{CLICK_1}\n```"]))
    assert action.action == "click"


async def test_cache_avoids_second_llm_call():
    llm = FakeLLM([CLICK_1])
    cache = MemoryCache()
    first = await get_next_action("same prompt", OBS, llm, cache=cache)
    second = await get_next_action("same prompt", OBS, llm, cache=cache)
    assert first == second and len(llm.prompts) == 1


async def test_invalid_reply_is_not_cached():
    llm = FakeLLM(["garbage", CLICK_1, CLICK_1])
    cache = MemoryCache()
    await get_next_action("p", OBS, llm, cache=cache)
    assert await cache.get(next(iter(cache._data))) == CLICK_1


async def test_timeout_becomes_llm_error():
    with pytest.raises(LLMError):
        await get_next_action("p", OBS, FakeLLM([CLICK_1], delay=1), llm_timeout=0.05)


OBS3 = make_obs("Email", "Password", "Sign up")


async def test_several_actions_in_one_reply_are_parsed():
    plan = await get_next_plan("p", OBS3, FakeLLM([plan_reply(TYPE_1, TYPE_2, CLICK_3)]), max_actions=3)
    assert [a.action for a in plan.actions] == ["type", "type", "click"]


async def test_a_single_action_reply_is_still_accepted_as_a_plan_of_one():
    plan = await get_next_plan("p", OBS3, FakeLLM([CLICK_1]), max_actions=4)
    assert len(plan.actions) == 1


async def test_too_many_actions_are_rejected_then_retried():
    llm = FakeLLM([plan_reply(TYPE_1, CLICK_3), CLICK_1])
    plan = await get_next_plan("p", OBS3, llm, max_actions=1)
    assert len(plan.actions) == 1 and "too many actions" in llm.prompts[1]


async def test_an_action_after_a_click_is_rejected_then_retried():
    llm = FakeLLM([plan_reply(CLICK_3, TYPE_1), CLICK_1])
    plan = await get_next_plan("p", OBS3, llm, max_actions=4)
    assert len(plan.actions) == 1 and "only 'type' actions may come before" in llm.prompts[1]


async def test_an_unknown_element_inside_a_plan_is_rejected_with_valid_refs():
    bad = reply(action="click", element_ref=99)
    llm = FakeLLM([plan_reply(TYPE_1, bad), CLICK_1])
    plan = await get_next_plan("p", OBS3, llm, max_actions=4)
    assert len(plan.actions) == 1
    assert "does not exist" in llm.prompts[1]
    assert "Valid element_ref values on the current page: 1, 2, 3" in llm.prompts[1]
    assert "Email" not in llm.prompts[1]



def test_retry_context_only_contains_valid_refs_not_element_details():
    observation = make_obs("Travel", "History", "Books")
    context = _retry_context(observation)
    assert "1, 2, 3" in context
    assert "Travel" not in context
    assert "History" not in context
    assert "Books" not in context
    assert "button" not in context


def test_retry_context_handles_empty_observation():
    assert "Available element references: none." in _retry_context(make_obs())
    assert "use null element_ref" in _retry_context(make_obs())


async def test_llm_attempt_logs_include_attempt_number_and_prompt_metadata(caplog):
    llm = FakeLLM([reply(action="click"), CLICK_1])
    with caplog.at_level("INFO", logger="app.agent.parser"):
        await get_next_action("p", OBS, llm, image_png=b"image")
    attempts = [record.getMessage() for record in caplog.records if record.getMessage().startswith("llm_attempt ")]
    assert len(attempts) == 2
    assert "attempt=1/3" in attempts[0]
    assert "attempt=2/3" in attempts[1]
    assert "has_image=True" in attempts[0]


async def test_invalid_attempt_log_records_validation_reason(caplog):
    llm = FakeLLM([reply(action="click"), CLICK_1])
    with caplog.at_level("WARNING", logger="app.agent.parser"):
        await get_next_action("p", OBS, llm)
    warnings = [record.getMessage() for record in caplog.records if record.getMessage().startswith("llm_attempt_invalid ")]
    assert len(warnings) == 1
    assert "attempt=1" in warnings[0]
    assert "needs element_ref" in warnings[0]


async def test_hover_and_scroll_actions_are_validated_and_grounded():
    hover = reply(action="hover", element_ref=1, target_label="Sign up", reasoning="Reveal the menu")
    action = await get_next_action("p", OBS, FakeLLM([hover]))
    assert action.action == "hover" and action.element_ref == 1

    scroll = reply(action="scroll", value="down:800", reasoning="Reveal lower page content")
    action = await get_next_action("p", OBS, FakeLLM([scroll]))
    assert action.action == "scroll" and action.value == "down:800"


async def test_stale_hover_ref_recovers_only_from_exact_target_label():
    hover = reply(action="hover", element_ref=99, target_label="Sign up", reasoning="Reveal menu")
    action = await get_next_action("p", OBS, FakeLLM([hover]))
    assert action.action == "hover" and action.element_ref == 1



async def test_stale_ref_recovers_from_accessible_name_when_visible_text_is_empty():
    observation = Observation(
        url="https://example.com",
        title="Search",
        elements=[
            PageElement(ref=7, role="input", text="", accessible_name="Search products", placeholder=""),
        ],
    )
    action = reply(
        action="type",
        element_ref=99,
        target_label="Search products",
        value="wireless headphones",
        reasoning="Enter the requested search query",
    )
    parsed = await get_next_action("p", observation, FakeLLM([action]))
    assert parsed.element_ref == 7


async def test_stale_ref_recovers_from_placeholder_for_type_action():
    observation = Observation(
        url="https://example.com",
        title="Search",
        elements=[
            PageElement(ref=8, role="input", placeholder="Search the store"),
        ],
    )
    action = reply(
        action="type",
        element_ref=99,
        target_label="Search the store",
        value="laptop",
        reasoning="Enter the requested search query",
    )
    parsed = await get_next_action("p", observation, FakeLLM([action]))
    assert parsed.element_ref == 8


async def test_semantic_recovery_does_not_bind_type_action_to_a_button():
    observation = Observation(
        url="https://example.com",
        title="Search",
        elements=[
            PageElement(ref=4, role="button", text="Search"),
        ],
    )
    bad = reply(
        action="type",
        element_ref=99,
        target_label="Search",
        value="laptop",
        reasoning="Enter the requested search query",
    )
    llm = FakeLLM([bad, reply(action="press_key", value="Enter", reasoning="Submit the current form")])
    parsed = await get_next_action("p", observation, llm)
    assert parsed.action == "press_key"
    assert "element_ref 99 does not exist" in llm.prompts[1]



async def test_persistent_task_plan_is_inherited_when_model_omits_it():
    expected = [{
        "objective_id": "find-docs",
        "intent": "Find the API documentation",
        "target": "API documentation",
        "success_criteria": "The API documentation page is open",
    }]
    raw = json.dumps({
        "task_plan": [],
        **json.loads(reply(action="click", element_ref=1, reasoning="Open the documentation")),
    })
    plan = await get_next_plan(
        "p", OBS, FakeLLM([raw]), expected_task_plan=expected
    )
    assert [item.model_dump() for item in plan.task_plan] == expected


async def test_changed_task_plan_is_rejected_and_retried():
    expected = [{
        "objective_id": "find-docs",
        "intent": "Find the API documentation",
        "target": "API documentation",
        "success_criteria": "The API documentation page is open",
    }]
    changed = [{
        "objective_id": "visit-blog",
        "intent": "Visit the blog",
        "target": "Blog",
        "success_criteria": "The blog page is open",
    }]
    bad = json.dumps({
        "task_plan": changed,
        **json.loads(reply(action="click", element_ref=1, reasoning="Open the blog")),
    })
    good = json.dumps({
        "task_plan": expected,
        **json.loads(reply(action="click", element_ref=1, reasoning="Open the documentation")),
    })
    llm = FakeLLM([bad, good])
    plan = await get_next_plan(
        "p", OBS, llm, expected_task_plan=expected
    )
    assert [item.model_dump() for item in plan.task_plan] == expected
    assert "semantic task_plan changed during the run" in llm.prompts[1]


async def test_task_plan_validation_is_applied_to_cached_replies():
    expected = [{
        "objective_id": "find-docs",
        "intent": "Find the API documentation",
        "target": "API documentation",
        "success_criteria": "The API documentation page is open",
    }]
    changed = [{
        "objective_id": "visit-blog",
        "intent": "Visit the blog",
        "target": "Blog",
        "success_criteria": "The blog page is open",
    }]
    cache = MemoryCache()
    llm = FakeLLM([json.dumps({
        "task_plan": changed,
        **json.loads(reply(action="click", element_ref=1, reasoning="Open the blog")),
    }), CLICK_1])
    await get_next_plan("same prompt", OBS, llm, cache=cache)
    # A cached response must not bypass the current run's plan lock.
    plan = await get_next_plan(
        "same prompt", OBS, llm, cache=cache, expected_task_plan=expected
    )
    assert [item.model_dump() for item in plan.task_plan] == expected
