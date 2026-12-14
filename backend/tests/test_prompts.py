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
