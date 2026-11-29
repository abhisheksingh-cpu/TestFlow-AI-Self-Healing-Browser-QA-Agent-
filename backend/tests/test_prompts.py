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
