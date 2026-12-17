import json

import pytest

from app.agent.parser import _validate_plan
from app.agent.prompts import build_prompt
from app.models.agent import Observation


def test_model_reply_carries_semantic_plan_without_numeric_element_refs():
    observation = Observation(url="https://example.test/", title="Home", elements=[])
    raw = json.dumps({
        "task_plan": [{
            "objective_id": "objective-1",
            "intent": "Open the account profile",
            "target": "Account profile link",
            "success_criteria": "The profile page is visible",
        }],
        "action": "navigate",
        "element_ref": None,
        "value": "https://example.test/profile",
        "reasoning": "Open the requested profile page.",
    })

    plan = _validate_plan(raw, observation, max_actions=1)

    assert len(plan.task_plan) == 1
    assert plan.task_plan[0].objective_id == "objective-1"
    assert plan.task_plan[0].success_criteria == "The profile page is visible"
    assert "element_ref" not in plan.task_plan[0].model_dump()


def test_semantic_plan_survives_prompt_rebuild_for_a_fresh_observation():
    semantic_plan = [{
        "objective_id": "objective-1",
        "intent": "Open the account profile",
        "target": "Account profile link",
        "success_criteria": "The profile page is visible",
    }]
    observation = Observation(url="https://example.test/settings", title="Settings", elements=[])

    prompt = build_prompt(
        goal="Open the account profile and inspect the email address.",
        observation=observation,
        history=[],
        last_error=None,
        placeholders=[],
        step_index=2,
        max_steps=10,
        objective_ledger=[{
            "id": "objective-1",
            "description": "Open the account profile",
            "status": "pending",
            "requested_fields": [],
            "evidence_refs": [],
            "verification": "pending",
        }],
        semantic_plan=semantic_plan,
    )

    assert '"intent": "Open the account profile"' in prompt
    assert "A semantic plan already exists" in prompt
    assert "never put numeric element refs" not in prompt


def test_semantic_plan_is_bounded_and_validated():
    from app.models.agent import AgentPlan

    with pytest.raises(Exception):
        AgentPlan.model_validate({
            "task_plan": [{
                "objective_id": "objective-1",
                "intent": "x",
                "success_criteria": "y",
            }] * 17,
            "actions": [{
                "action": "done",
                "reasoning": "Done",
                "summary": "Finished",
            }],
        })
