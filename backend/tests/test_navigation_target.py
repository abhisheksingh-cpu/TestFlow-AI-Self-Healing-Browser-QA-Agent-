from types import SimpleNamespace

from app.agent.navigation_target import resolve_section_link


def _link(ref, text, href):
    return SimpleNamespace(ref=ref, role="link", text=text, href=href)


def _observation(url, *elements):
    return SimpleNamespace(url=url, elements=list(elements))


GOAL = (
    "Navigate through MDN's JavaScript documentation to the guide section "
    "'Grammar and types'. Stop on that article."
)


def test_resolves_exact_mdn_section_anchor_from_observed_links():
    target = _link(7, "Grammar and types", "#grammar_and_types")
    observation = _observation(
        "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide#introduction",
        _link(1, "Introduction", "#introduction"),
        _link(2, "Functions", "#functions"),
        target,
    )

    assert resolve_section_link(observation, GOAL) is target


def test_does_not_choose_external_or_different_page_links():
    observation = _observation(
        "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide",
        _link(1, "Grammar and types", "https://example.com/#grammar_and_types"),
        _link(2, "Grammar and types", "/en-US/docs/Web/JavaScript/Reference#grammar_and_types"),
    )

    assert resolve_section_link(observation, GOAL) is None


def test_does_not_choose_ambiguous_anchor_links():
    observation = _observation(
        "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide",
        _link(1, "Grammar and types", "#grammar_and_types"),
        _link(2, "Grammar and types", "#grammar_and_types"),
    )

    assert resolve_section_link(observation, GOAL) is None


def test_does_not_repeat_navigation_when_target_fragment_is_already_open():
    observation = _observation(
        "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide#grammar_and_types",
        _link(1, "Grammar and types", "#grammar_and_types"),
    )

    assert resolve_section_link(observation, GOAL) is None


def test_does_not_match_generic_words_or_unquoted_section_names():
    observation = _observation(
        "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide",
        _link(1, "Types", "#types"),
    )
    goal = "Explore the JavaScript guide and learn about types."

    assert resolve_section_link(observation, goal) is None
