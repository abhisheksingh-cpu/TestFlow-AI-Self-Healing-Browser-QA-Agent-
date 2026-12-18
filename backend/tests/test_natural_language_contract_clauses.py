import pytest

from app.agent.contract_compiler import compile_goal_draft
from app.agent.contracts import ContractScope


@pytest.mark.asyncio
async def test_common_test_studio_page_title_heading_and_load_objective_compiles_fully():
    goal = (
        'Verify that the Playwright documentation page loads successfully, '
        'that the page title is exactly "Writing tests", and that the main page '
        'heading is exactly "Writing tests". Report whether both checks pass.'
    )
    contract = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(
            target_origin="https://playwright.dev",
            start_url="https://playwright.dev/docs/writing-tests",
        ),
    )

    assert len(contract.requirements) == 3
    assert all(item.support == "supported" for item in contract.requirements)
    checks = {
        (item.check.verifier_id, item.check.parameters_json, item.check.expected_json)
        for item in contract.requirements
    }
    assert ("page.url", '{"match":"exact"}', '"https://playwright.dev/docs/writing-tests"') in checks
    assert ("page.title", '{"match":"exact"}', '"Writing tests"') in checks
    assert ("element.text", '{"accessible_name":"Writing tests","match":"exact","role":"heading"}', '"Writing tests"') in checks
