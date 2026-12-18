import pytest

from app.agent.contract_compiler import compile_goal_draft
from app.agent.contracts import ContractScope


@pytest.mark.asyncio
async def test_exploration_relative_path_acceptance_criterion_compiles_to_path_verifier():
    goal = "Verify that clicking 'Getting started' navigates the user successfully to the introductory documentation page. Steps: Open the base URL https://playwright.dev/; Click on the 'Getting started' link or button Verify: The browser navigates to the path '/docs/intro'; The introductory documentation content is displayed"

    contract = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(
            target_origin="https://playwright.dev",
            start_url="https://playwright.dev/",
        ),
    )

    path_checks = [
        item for item in contract.requirements
        if item.check is not None and item.check.verifier_id == "page.url"
    ]
    assert len(path_checks) == 1
    assert path_checks[0].check.parameters_json == '{"match":"path"}'
    assert path_checks[0].check.expected_json == '"/docs/intro"'
