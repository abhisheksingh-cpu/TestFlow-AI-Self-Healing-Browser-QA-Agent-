from app.agent.prompts import build_prompt
from tests.fakes import make_obs


def prompt(**extra) -> str:
    return build_prompt(
        goal="Sign up",
        observation=make_obs("Email", "Sign up"),
        history=[],
        last_error=None,
        placeholders=[],
        step_index=1,
        max_steps=10,
        **extra,
    )


def test_default_prompt_asks_for_exactly_one_action():
    text = prompt()
    assert "ONE JSON object" in text and '"actions"' not in text


def test_batch_prompt_explains_the_rules():
    text = prompt(max_actions=4)
    assert '"actions"' in text and "up to 4 actions" in text
    assert "LAST" in text and "must be the only action" in text
    assert "Required fields per action" in text


def test_product_reporting_goal_includes_visible_page_text():
    from app.agent.prompts import build_prompt
    from app.models.agent import Observation

    observation = Observation(
        url="https://books.toscrape.com/catalogue/example_1/index.html",
        title="Example book",
        elements=[],
        visible_text="Example book £12.34 In stock",
    )
    text = build_prompt(
        goal="Open the book and report its title, price, availability, and product URL.",
        observation=observation,
        history=[],
        last_error=None,
        placeholders=[],
        step_index=3,
        max_steps=10,
    )
    assert "Example book £12.34 In stock" in text
    assert "product URL" in text
    assert "every requested field" in text



def test_verified_browser_facts_are_supplied_as_trusted_prompt_evidence():
    text = prompt(verified_facts={"Star rating": "Three stars"})
    assert "Verified browser facts" in text
    assert "Star rating: Three stars" in text
    assert "copy exact values" in text


def test_general_retrieval_terms_include_page_content():
    observation = make_obs("Balance", "Account status").model_copy(update={
        "visible_text": "Available balance: $42.00; status: active"
    })
    text = build_prompt(
        goal="Check the account balance and status.",
        observation=observation,
        history=[],
        last_error=None,
        placeholders=[],
        step_index=1,
        max_steps=5,
    )
    assert "Available balance: $42.00" in text

def test_planner_receives_component_semantics_and_safe_interaction_guidance():
    from app.models.agent import Observation
    from app.browser.dom import parse_elements

    observation = Observation(
        url="https://example.com",
        title="Preferences",
        elements=parse_elements([{
            "role": "button",
            "text": "Email alerts",
            "semanticRole": "switch",
            "componentType": "switch",
            "state": {"checked": False, "expanded": None},
            "context": "Notification preferences",
        }]),
    )
    text = build_prompt(
        goal="Enable email alerts.",
        observation=observation,
        history=[],
        last_error=None,
        placeholders=[],
        step_index=1,
        max_steps=5,
    )
    assert "aria=switch" in text
    assert "component=switch" in text
    assert "checked:False" in text
    assert 'value "true"' in text
    assert "never assume a particular website" in text



def test_structured_page_regions_are_available_to_planner():
    from app.models.agent import Observation

    observation = make_obs("Open details").model_copy(update={
        "structures": [
            {"kind": "table", "label": "Results", "rows": [["Name", "Price"], ["Book A", "£20"]]},
            {"kind": "list", "items": ["First result", "Second result"]},
        ]
    })
    text = build_prompt(
        goal="Compare the prices in the results table.",
        observation=observation,
        history=[],
        last_error=None,
        placeholders=[],
        step_index=1,
        max_steps=5,
    )
    assert "Structured page regions" in text
    assert "Book A" in text
    assert "Second result" in text


def test_prompt_explains_read_only_evidence_and_complete_inventories():
    from app.agent.prompts import RULES
    assert "existing page content IS valid evidence" in RULES
    assert "every requested visible item" in RULES
    assert "state-changing goals" in RULES
