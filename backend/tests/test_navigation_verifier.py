from app.agent.navigation_verifier import verify_navigation_goal


def test_fastapi_final_page_title_is_verified_from_final_snapshot():
    result = verify_navigation_goal(
        "Open the FastAPI Tutorial and navigate to the page titled 'First Steps'. "
        "Stop when the First Steps tutorial is visible.",
        url="https://fastapi.tiangolo.com/tutorial/first-steps/",
        title="First Steps - FastAPI",
        visible_text="First Steps FastAPI Tutorial",
    )
    assert result.applicable is True
    assert result.passed is True
    assert result.evidence == "First Steps"


def test_python_section_heading_is_verified_from_semantic_heading_inventory():
    result = verify_navigation_goal(
        "From the Python documentation home page, open the Tutorial and then open "
        "the section titled 'More Control Flow Tools'. Stop on that page.",
        url="https://docs.python.org/3/tutorial/controlflow.html",
        title="More Control Flow Tools",
        visible_text="More Control Flow Tools if Statements",
        structures=[{"kind": "heading", "text": "More Control Flow Tools", "label": ""}],
    )
    assert result.applicable is True
    assert result.passed is True


def test_mdn_guide_section_is_verified_from_final_semantic_heading_and_anchor():
    result = verify_navigation_goal(
        "Navigate through MDN's JavaScript documentation to the guide section 'Grammar and types'. "
        "Stop on that article.",
        url="https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide#grammar_and_types",
        title="JavaScript Guide - JavaScript | MDN",
        visible_text="JavaScript Guide Grammar and types Declarations",
        structures=[{"kind": "heading", "text": "Grammar and types", "label": ""}],
    )
    assert result.applicable is True
    assert result.passed is True
    assert result.evidence == "Grammar and types"


def test_navigation_verification_does_not_trust_agent_claim_or_wrong_page():
    result = verify_navigation_goal(
        "Navigate to the page titled 'First Steps'.",
        url="https://fastapi.tiangolo.com/",
        title="FastAPI",
        visible_text="FastAPI",
    )
    assert result.applicable is True
    assert result.passed is False
    assert "not verified" in result.error


def test_goals_without_explicit_targets_remain_outside_navigation_verifier():
    result = verify_navigation_goal(
        "Open the documentation and explore the available guides.",
        url="https://example.test/docs",
        title="Documentation",
        visible_text="Guides",
    )
    assert result.applicable is False
    assert result.passed is False
