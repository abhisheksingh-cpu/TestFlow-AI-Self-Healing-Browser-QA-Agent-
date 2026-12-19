import pytest

from app.agent.contracts import ContractScope, verify_contract_hash
from app.agent.contract_compiler import ContractCompilationError, compile_goal_draft


@pytest.mark.asyncio
async def test_explicit_title_requirement_compiles_without_any_llm_dependency():
    goal = 'Verify that the page title contains "Order confirmed"'
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://shop.example"),
    )
    assert draft.verbatim_goal == goal
    assert draft.confirmed_by is None
    assert draft.confirmed_at is None
    assert verify_contract_hash(draft)
    supported = [item for item in draft.requirements if item.support == "supported"]
    assert len(supported) == 1
    requirement = supported[0]
    assert '"Order confirmed"' in requirement.source_text
    assert requirement.check.verifier_id == "page.title"
    assert requirement.display_text.startswith("Page title")


@pytest.mark.asyncio
async def test_unrecognized_goal_is_preserved_as_unsupported_not_rejected():
    goal = "Open cart and verify total"
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://shop.example"),
    )
    assert len(draft.requirements) == 1
    requirement = draft.requirements[0]
    assert requirement.source_text == goal
    assert requirement.kind == "unmapped"
    assert requirement.support == "unsupported"
    assert requirement.check is None
    assert "cannot be marked passed" in requirement.unsupported_reason


@pytest.mark.asyncio
async def test_mixed_goal_keeps_supported_check_and_every_unmapped_clause():
    goal = 'Open cart and verify that the page title contains "Your cart"'
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://shop.example"),
    )
    supported = [item for item in draft.requirements if item.support == "supported"]
    unsupported = [item for item in draft.requirements if item.support == "unsupported"]
    assert len(supported) == 1
    assert supported[0].check.verifier_id == "page.title"
    assert unsupported
    assert any("Open cart" in item.source_text for item in unsupported)
    assert verify_contract_hash(draft)


@pytest.mark.asyncio
async def test_explicit_destination_url_is_compiled_without_llm():
    goal = "Browser navigates to https://example.com/docs and verify the destination"
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://example.com"),
    )
    supported = [item for item in draft.requirements if item.support == "supported"]
    assert len(supported) == 1
    assert supported[0].check.verifier_id == "page.url"
    assert "https://example.com/docs" in supported[0].source_text


@pytest.mark.asyncio
async def test_empty_and_over_limit_goals_are_rejected():
    scope = ContractScope(target_origin="https://shop.example")
    with pytest.raises(ContractCompilationError, match="empty"):
        await compile_goal_draft(goal=" ", scope=scope)
    with pytest.raises(ContractCompilationError, match="5000"):
        await compile_goal_draft(goal="x" * 5001, scope=scope)


@pytest.mark.asyncio
async def test_goal_at_character_limit_is_preserved_as_unsupported():
    goal = "x" * 5000
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://shop.example"),
    )
    assert draft.verbatim_goal == goal
    assert draft.requirements[0].source_text == goal
    assert draft.requirements[0].support == "unsupported"



@pytest.mark.asyncio
async def test_introductory_documentation_content_clause_compiles_to_page_content_check():
    goal = "Verify that the introductory documentation content is displayed"
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://playwright.dev", start_url="https://playwright.dev/"),
    )
    supported = [item for item in draft.requirements if item.support == "supported"]
    assert len(supported) == 1
    assert supported[0].check.verifier_id == "page.content"
    assert supported[0].check.verifier_version == "1"
    assert "80" in supported[0].check.parameters_json
    assert any(item.source_text == "Verify that" and item.support == "unsupported" for item in draft.requirements)



@pytest.mark.asyncio
async def test_getting_started_goal_supports_click_destination_and_content():
    goal = (
        "Verify that clicking 'Getting started' navigates the user successfully to the "
        "introductory documentation page. Steps: Open the base URL https://playwright.dev/; "
        "Click on the 'Getting started' link or button Verify: The browser navigates to the "
        "path '/docs/intro'; The introductory documentation content is displayed"
    )
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(
            target_origin="https://playwright.dev",
            start_url="https://playwright.dev/",
        ),
    )
    supported = [item for item in draft.requirements if item.support == "supported"]
    unsupported = [item for item in draft.requirements if item.support == "unsupported"]
    assert any(item.check.verifier_id == "page.url" for item in supported)
    assert any(item.check.verifier_id == "page.content" for item in supported)
    action_checks = [item.check for item in supported if item.check.verifier_id == "action.executed"]
    assert action_checks
    assert all("/docs/intro" in check.parameters_json for check in action_checks)
    assert not any("clicking 'Getting started'" in item.source_text for item in unsupported)



@pytest.mark.asyncio
async def test_getting_started_contract_wording_maps_url_and_visible_content_once():
    goal = (
        "Verify that clicking the 'Getting started' link on the Playwright homepage "
        "navigates successfully to the introductory documentation page. "
        "Steps: 1. Open https://playwright.dev/ 2. Click the 'Getting started' link. "
        "Verification requirements: 1. The browser URL path must be exactly '/docs/intro'. "
        "2. The introductory documentation content must be visible. "
        "3. The 'Getting started' click action must be successfully executed."
    )
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(
            target_origin="https://playwright.dev",
            start_url="https://playwright.dev/",
        ),
    )
    supported = [item for item in draft.requirements if item.support == "supported"]
    unsupported = [item for item in draft.requirements if item.support == "unsupported"]
    action_checks = [item for item in supported if item.check.verifier_id == "action.executed"]
    url_checks = [item for item in supported if item.check.verifier_id == "page.url"]
    content_checks = [item for item in supported if item.check.verifier_id == "page.content"]
    assert len(action_checks) == 1
    assert len(url_checks) == 1
    assert url_checks[0].check.expected_json == '"/docs/intro"'
    assert len(content_checks) == 1
    assert not unsupported

@pytest.mark.asyncio
async def test_getting_started_full_goal_ignores_reporting_instruction():
    goal = (
        "Verify that clicking the 'Getting started' link on the Playwright homepage "
        "navigates successfully to the introductory documentation page. "
        "Steps: 1. Open https://playwright.dev/ 2. Click the 'Getting started' link. "
        "Verification requirements: 1. The browser URL path must be exactly '/docs/intro'. "
        "2. The introductory documentation content must be visible. "
        "3. The 'Getting started' click action must be successfully executed. "
        "Report whether all verification requirements pass."
    )
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(
            target_origin="https://playwright.dev",
            start_url="https://playwright.dev/",
        ),
    )
    supported = [item for item in draft.requirements if item.support == "supported"]
    unsupported = [item for item in draft.requirements if item.support == "unsupported"]
    assert len(supported) == 3
    assert {item.check.verifier_id for item in supported} == {
        "action.executed", "page.url", "page.content"
    }
    assert len(unsupported) == 0
