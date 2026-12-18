import json

import pytest

from app.agent.contract_compiler import compile_goal_draft
from app.agent.contracts import ContractScope, verify_contract_hash
from app.agent.requirement_extractor import extract_requirements


def test_extracts_explicit_exact_and_contains_title_checks():
    goal = 'Page title is "Artificial intelligence" and document title contains “Wikipedia”.'
    found = extract_requirements(goal)
    assert [(item.verifier_id, item.verifier_version, item.parameters["match"], item.expected) for item in found] == [
        ("page.title", "1", "exact", "Artificial intelligence"),
        ("page.title", "1", "contains", "Wikipedia"),
    ]


@pytest.mark.parametrize("goal", [
    "title is not 'Artificial intelligence'",
    "title should never be 'Artificial intelligence'",
    "Do not verify that the title is 'Artificial intelligence'",
    "Avoid checking title is 'Artificial intelligence'",
    "title is 'Artificial intelligence' or 'AI'",
    "heading is 'Artificial intelligence'",
    "title is ''",
])
def test_does_not_extract_negated_ambiguous_or_unsupported_title_checks(goal):
    assert extract_requirements(goal) == []


class RemainingTextLLM:
    def __init__(self):
        self.calls = 0

    async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
        self.calls += 1
        masked = json.loads(prompt.split("The goal is supplied as a JSON string:\n", 1)[1].split("\nReturn JSON only.", 1)[0])
        spans = []
        start = None
        for index, char in enumerate(masked + " "):
            if not char.isspace() and start is None:
                start = index
            elif char.isspace() and start is not None:
                spans.append({"start": start, "end": index})
                start = None
        return json.dumps({"requirements": [], "unmapped_spans": spans})


@pytest.mark.asyncio
async def test_golden_goal_keeps_deterministic_title_when_other_clauses_are_unmapped():
    goal = ('Open the page and verify that its title is "Artificial intelligence". '
            "Capture screenshots of the page and report whether the title verification passed.")
    llm = RemainingTextLLM()
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://en.wikipedia.org"),
        llm=llm,
        compiler_model="gemini-test",
    )
    title_checks = [
        item for item in draft.requirements
        if item.check is not None and item.check.verifier_id == "page.title"
    ]
    assert len(title_checks) == 1
    assert title_checks[0].check.verifier_version == "1"
    assert json.loads(title_checks[0].check.parameters_json) == {"match": "exact"}
    assert json.loads(title_checks[0].check.expected_json) == "Artificial intelligence"
    assert any(item.support == "unsupported" for item in draft.requirements)
    assert verify_contract_hash(draft)
    assert llm.calls == 1


@pytest.mark.asyncio
async def test_gemini_failure_does_not_erase_deterministic_title_requirement():
    class BrokenLLM:
        async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
            raise RuntimeError("provider unavailable")

    goal = 'Verify the title is "Checkout complete" and capture a screenshot.'
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(target_origin="https://shop.example"),
        llm=BrokenLLM(),
        compiler_model="gemini-test",
    )
    title = next(item for item in draft.requirements if item.check is not None)
    assert json.loads(title.check.expected_json) == "Checkout complete"
    assert any(
        item.support == "unsupported"
        and "Gemini was unavailable" in (item.unsupported_reason or "")
        for item in draft.requirements
    )
    assert verify_contract_hash(draft)


@pytest.mark.asyncio
async def test_fully_deterministic_goal_does_not_call_gemini():
    class NeverCallLLM:
        async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
            raise AssertionError("Gemini must not be called for a fully extracted goal")

    draft = await compile_goal_draft(
        goal='title is "Checkout complete"',
        scope=ContractScope(target_origin="https://shop.example"),
        llm=NeverCallLLM(),
        compiler_model="gemini-test",
    )
    assert len(draft.requirements) == 1
    assert draft.requirements[0].support == "supported"
    assert verify_contract_hash(draft)


def test_extracts_explicit_navigation_page_and_section_targets():
    goal = "Open the docs and navigate to the page titled 'First Steps', then open the section titled \"More Control Flow Tools\"."
    found = extract_requirements(goal)
    assert [(item.verifier_id, item.parameters["match"], item.expected) for item in found] == [
        ("page.title", "contains", "First Steps"),
        ("page.text", "contains", "More Control Flow Tools"),
    ]


def test_extracts_mdn_guide_section_target_without_requiring_document_title():
    found = extract_requirements(
        "Navigate through MDN's JavaScript documentation to the guide section 'Grammar and types'. "
        "Stop on that article."
    )
    assert len(found) == 1
    assert found[0].verifier_id == "page.text"
    assert found[0].expected == "Grammar and types"


def test_navigation_target_extraction_rejects_negated_or_ambiguous_targets():
    assert extract_requirements("Do not open the page titled 'Checkout complete'.") == []
    assert extract_requirements("Open the page titled 'A' or 'B'.") == []


@pytest.mark.parametrize("goal, expected, verifier_id", [
    ("Click Writing tests and verify that the page heading is Writing tests.", "Writing tests", "page.text"),
    ("Navigate to the section titled Writing tests and stop there.", "Writing tests", "page.text"),
    ("Open the page titled First Steps and verify the heading contains First Steps.", "First Steps", "page.title"),
])
def test_extracts_unquoted_navigation_targets(goal, expected, verifier_id):
    found = extract_requirements(goal)
    assert any(item.expected == expected and item.verifier_id == verifier_id for item in found)


def test_unquoted_navigation_target_is_used_by_independent_final_verifier():
    from app.agent.navigation_verifier import verify_navigation_goal

    result = verify_navigation_goal(
        "Click Writing tests and verify that the page heading is Writing tests.",
        url="https://playwright.dev/docs/writing-tests",
        title="Writing tests | Playwright",
        visible_text="Writing tests Writing tests",
    )
    assert result.applicable is True
    assert result.passed is True


def test_unquoted_target_does_not_accept_wrong_final_heading():
    from app.agent.navigation_verifier import verify_navigation_goal

    result = verify_navigation_goal(
        "Click Writing tests and verify that the page heading is Writing tests.",
        url="https://playwright.dev/docs/intro",
        title="Installation | Playwright",
        visible_text="Installation",
    )
    assert result.applicable is True
    assert result.passed is False



def test_extracts_quoted_exact_heading_and_explicit_destination_url():
    goal = (
        'Navigate to the docs and verify that the browser navigates to '
        'https://playwright.dev/docs/writing-tests and that the page heading '
        'is exactly "Writing tests".'
    )
    found = extract_requirements(goal)
    assert [(item.verifier_id, item.parameters["match"], item.expected) for item in found] == [
        ("page.url", "exact", "https://playwright.dev/docs/writing-tests"),
        ("page.text", "exact", "Writing tests"),
    ]


@pytest.mark.asyncio
async def test_contract_draft_keeps_url_and_quoted_heading_when_gemini_is_unavailable():
    class BrokenLLM:
        async def complete(self, prompt: str, image_png: bytes | None = None) -> str:
            raise RuntimeError("Gemini unavailable")

    goal = (
        'Navigate to the Playwright documentation. Locate and click the "Writing tests" link '
        'in the sidebar. Verify that the browser navigates to '
        'https://playwright.dev/docs/writing-tests and that the page heading is exactly "Writing tests". '
        'Capture screenshot evidence after the navigation and after final verification.'
    )
    draft = await compile_goal_draft(
        goal=goal,
        scope=ContractScope(
            target_origin="https://playwright.dev",
            start_url="https://playwright.dev/docs/intro",
        ),
        llm=BrokenLLM(),
        compiler_model="gemini-test",
    )
    checks = {
        (item.check.verifier_id, json.loads(item.check.expected_json))
        for item in draft.requirements if item.check is not None
    }
    assert ("page.url", "https://playwright.dev/docs/writing-tests") in checks
    assert ("page.text", "Writing tests") in checks
    assert any(item.support == "unsupported" for item in draft.requirements)
    assert verify_contract_hash(draft)
