import pytest
from pydantic import ValidationError

from app.demo import BY_ID, SCENARIOS, DemoError, resolve
from app.models.api import CreateRunRequest

BASE = "http://localhost:7860/demo-shop/"


def test_every_scenario_turns_into_a_complete_run_request():
    for scenario in SCENARIOS:
        request = resolve(CreateRunRequest(scenario=scenario.id), BASE)
        assert str(request.url).startswith(BASE)
        assert request.goal == scenario.goal and request.max_steps == scenario.max_steps
        assert request.credentials == {"password": "Secret123"}
        assert "{{password}}" in request.goal  # secrets are placeholders in the goal


def test_the_scenario_query_selects_the_shop_variant():
    assert str(resolve(CreateRunRequest(scenario="healing"), BASE).url) == BASE + "?v=3"
    assert str(resolve(CreateRunRequest(scenario="broken"), BASE).url) == BASE + "?bug=1"
    assert str(resolve(CreateRunRequest(scenario="checkout"), BASE).url) == BASE


def test_demo_mode_refuses_a_free_form_url_and_goal():
    with pytest.raises(DemoError):
        resolve(CreateRunRequest(url="https://evil.example", goal="Do something nasty please"), BASE)


def test_demo_mode_refuses_an_unknown_scenario():
    with pytest.raises(DemoError):
        resolve(CreateRunRequest(scenario="nope"), BASE)


def test_a_request_needs_a_url_and_goal_or_a_scenario():
    with pytest.raises(ValidationError):
        CreateRunRequest()
    with pytest.raises(ValidationError):
        CreateRunRequest(url="https://x.com")  # no goal


def test_scenario_ids_are_unique():
    assert len(BY_ID) == len(SCENARIOS)
