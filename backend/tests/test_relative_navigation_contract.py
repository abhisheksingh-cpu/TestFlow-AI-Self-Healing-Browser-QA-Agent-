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


from app.agent.navigation_verifier import verify_navigation_goal


def test_getting_started_navigation_verifier_uses_recorded_click_history():
    goal = (
        "Verify that clicking the 'Getting started' link on the Playwright homepage "
        "navigates successfully to the introductory documentation page. "
        "Steps: 1. Open https://playwright.dev/ 2. Click the 'Getting started' link. "
        "Verification requirements: 1. The browser URL path must be exactly '/docs/intro'. "
        "2. The introductory documentation content must be visible. "
        "3. The 'Getting started' click action must be successfully executed. "
        "Report whether all verification requirements pass."
    )
    result = verify_navigation_goal(
        goal,
        url="https://playwright.dev/docs/intro",
        title="Installation | Playwright",
        visible_text="Getting started with Playwright. Install the browsers and write your first test.\nLearn how to create and run your first browser test.",
        structures=[{"kind": "heading", "text": "Installation", "label": ""}],
        action_events=[{
            "action": "click",
            "target_accessible_name": "Getting started",
            "element_label": "Getting started",
            "element_role": "link",
            "source_url": "https://playwright.dev/",
            "url": "https://playwright.dev/docs/intro",
            "status": "ok",
        }],
    )
    assert result.applicable is True
    assert result.passed is True


def test_getting_started_navigation_without_click_history_is_inconclusive():
    goal = (
        "Verify that clicking the 'Getting started' link on the Playwright homepage "
        "navigates successfully to the introductory documentation page. "
        "Verification requirements: The browser URL path must be exactly '/docs/intro'. "
        "The introductory documentation content must be visible. "
        "The 'Getting started' click action must be successfully executed."
    )
    result = verify_navigation_goal(
        goal,
        url="https://playwright.dev/docs/intro",
        title="Installation | Playwright",
        visible_text="Getting started with Playwright. Install the browsers and write your first test.",
    )
    assert result.applicable is True
    assert result.passed is False
    assert "action execution history" in (result.error or "")
