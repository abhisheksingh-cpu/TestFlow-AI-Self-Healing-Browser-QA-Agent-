import pytest
from pydantic import ValidationError

from app.models.agent import AgentAction, AgentPlan
from app.models.api import CreateRunRequest


def test_click_requires_element_ref():
    with pytest.raises(ValidationError):
        AgentAction(action="click", reasoning="oops")


def test_type_requires_value():
    with pytest.raises(ValidationError):
        AgentAction(action="type", element_ref=1, reasoning="oops")


def test_unknown_action_rejected():
    with pytest.raises(ValidationError):
        AgentAction(action="fly", reasoning="oops")


def test_done_requires_summary():
    with pytest.raises(ValidationError):
        AgentAction(action="done", reasoning="finished")


def test_report_bug_requires_evidence():
    with pytest.raises(ValidationError):
        AgentAction(action="report_bug", bug_title="x", reasoning="bad")


def test_request_rejects_short_goal_and_bad_url():
    with pytest.raises(ValidationError):
        CreateRunRequest(url="https://x.com", goal="short")
    with pytest.raises(ValidationError):
        CreateRunRequest(url="not-a-url", goal="Sign up and buy something")


def test_request_rejects_bad_credential_keys():
    with pytest.raises(ValidationError):
        CreateRunRequest(url="https://x.com", goal="Sign up and buy something", credentials={"Bad Key": "v"})


def _type(ref: int) -> AgentAction:
    return AgentAction(action="type", element_ref=ref, value="x", reasoning="r")


def _click(ref: int) -> AgentAction:
    return AgentAction(action="click", element_ref=ref, reasoning="r")


def test_plan_allows_type_actions_then_one_page_changing_action():
    assert len(AgentPlan(actions=[_type(1), _type(2), _click(3)]).actions) == 3


def test_plan_rejects_an_action_after_a_click():
    with pytest.raises(ValidationError):
        AgentPlan(actions=[_click(1), _type(2)])


def test_plan_rejects_done_together_with_other_actions():
    done = AgentAction(action="done", summary="all good", reasoning="r")
    with pytest.raises(ValidationError):
        AgentPlan(actions=[_type(1), done])


def test_plan_needs_at_least_one_action():
    with pytest.raises(ValidationError):
        AgentPlan(actions=[])


def test_done_can_carry_evidence_but_does_not_need_it():
    assert (
        AgentAction(action="done", summary="ok", evidence="Order confirmed", reasoning="r").evidence
        == "Order confirmed"
    )
    assert AgentAction(action="done", summary="ok", reasoning="r").evidence is None
