import pytest

from app.agent.parser import ActionParseError, get_next_action, get_next_plan
from app.cache import MemoryCache
from app.llm.base import LLMError
from app.llm.fake import FakeLLM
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
    assert "CURRENT PAGE ELEMENT REFERENCES" in llm.prompts[1]
    assert "- 1: button — Sign up" in llm.prompts[1]


async def test_unknown_element_ref_is_rejected_then_retried_with_valid_refs():
    llm = FakeLLM([reply(action="click", element_ref=99), CLICK_1])
    action = await get_next_action("p", OBS, llm)
    assert action.element_ref == 1
    retry = llm.prompts[1]
    assert "element_ref 99 does not exist" in retry
    assert "- 1: button — Sign up" in retry
    assert "Never reuse a reference from an earlier page or guess a number" in retry
    assert "set element_ref to null" in retry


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
    assert "CURRENT PAGE ELEMENT REFERENCES (authoritative for this retry):\n(none)" in llm.prompts[1]
    assert "set element_ref to null" in llm.prompts[1]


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
    assert "- 1: button — Email" in llm.prompts[1]
    assert "- 2: button — Password" in llm.prompts[1]
    assert "- 3: button — Sign up" in llm.prompts[1]
