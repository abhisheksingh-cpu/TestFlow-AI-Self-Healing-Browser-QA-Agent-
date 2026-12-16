import pytest
from pydantic import ValidationError

from app.browser.dom import EXTRACT_JS, STRUCTURE_JS, parse_elements
from app.browser.playwright_browser import PlaywrightSession, parse_scroll_command
from app.config import Settings
from app.browser.base import ActionError
from app.models.agent import AgentAction
from app.models.agent import Observation


def test_component_parser_preserves_framework_neutral_semantics_and_state():
    elements = parse_elements([
        {
            "role": "button",
            "text": "Remember me",
            "locators": ['role=checkbox[name="Remember me"]', "#remember"],
            "semanticRole": "checkbox",
            "tagName": "div",
            "componentType": "checkbox",
            "accessibleName": "Remember me",
            "description": "Keep this device signed in",
            "state": {"checked": False, "required": False, "expanded": None},
            "context": "Sign in Remember me",
        },
        {
            "role": "select",
            "text": "Country",
            "semanticRole": "combobox",
            "tagName": "select",
            "componentType": "select",
            "options": ["India", "Japan", "United States"],
        },
    ])

    assert elements[0].ref == 1
    assert elements[0].semantic_role == "checkbox"
    assert elements[0].component_type == "checkbox"
    assert elements[0].state["checked"] is False
    assert elements[0].context == "Sign in Remember me"
    assert elements[1].options == ["India", "Japan", "United States"]


def test_legacy_element_records_remain_backward_compatible():
    element = parse_elements([{"role": "link", "text": "Home", "href": "https://example.com"}])[0]
    assert element.role == "link"
    assert element.semantic_role == ""
    assert element.component_type == ""
    assert element.state == {}
    assert element.options == []


def test_extractor_targets_native_aria_and_custom_focusable_components():
    assert 'a[href],button,input,select,textarea,summary' in EXTRACT_JS
    assert '[role]' in EXTRACT_JS
    assert '[tabindex]:not([tabindex="-1"])' in EXTRACT_JS
    assert '[contenteditable="true"]' in EXTRACT_JS
    assert "el.shadowRoot" in EXTRACT_JS
    assert "collect(document)" in EXTRACT_JS
    for role in ("checkbox", "radio", "switch", "combobox", "listbox", "tab", "menuitem"):
        assert f'"{role}"' in EXTRACT_JS


def test_observation_accepts_new_component_metadata_without_changing_contract():
    observation = Observation(
        url="https://example.com",
        title="Sign in",
        elements=parse_elements([{
            "role": "input",
            "text": "Email",
            "semanticRole": "textbox",
            "componentType": "text-input",
            "state": {"required": True},
        }]),
    )
    assert observation.elements[0].component_type == "text-input"
    assert observation.elements[0].state["required"] is True



def test_structural_extractor_covers_common_content_regions():
    for selector in ("table", "[role='table']", "ul,ol,[role='list']", "article", "h1,h2,h3", "dialog"):
        assert selector in STRUCTURE_JS
    assert "rows" in STRUCTURE_JS
    assert "items" in STRUCTURE_JS
    assert "links" in STRUCTURE_JS


@pytest.mark.parametrize("command,expected", [
    ("down", ("down", 600)),
    ("up:1200", ("up", 1200)),
    ("top", ("top", 0)),
    ("bottom", ("bottom", 0)),
    ("into_view", ("into_view", 0)),
])
def test_scroll_commands_are_bounded_and_normalized(command, expected):
    assert parse_scroll_command(command) == expected


def test_scroll_rejects_unbounded_or_ambiguous_commands():
    for command in ("sideways", "down:99999", "up:abc", "top:500", "into_view:500"):
        try:
            parse_scroll_command(command)
        except ActionError:
            continue
        raise AssertionError(f"Expected {command!r} to be rejected")


def test_agent_action_contract_supports_hover_and_scroll():
    hover = AgentAction(action="hover", element_ref=1, target_label="Menu", reasoning="Reveal menu")
    scroll = AgentAction(action="scroll", value="down", reasoning="Reveal lower content")
    assert hover.action == "hover" and scroll.action == "scroll"
    with pytest.raises(ValidationError, match="scroll into_view.*element_ref"):
        AgentAction(action="scroll", value="into_view", reasoning="Bring target into view")


@pytest.mark.asyncio
async def test_playwright_initial_navigation_is_blocked_when_authority_is_lost():
    class FakePage:
        def __init__(self):
            self.goto_called = False

        def on(self, *_args):
            pass

        async def goto(self, *_args, **_kwargs):
            self.goto_called = True

    page = FakePage()
    session = PlaywrightSession(page, Settings())

    async def deny():
        raise PermissionError("execution lease is no longer valid")

    session.set_action_guard(deny)
    with pytest.raises(PermissionError, match="lease is no longer valid"):
        await session.open("https://example.test")
    assert page.goto_called is False


@pytest.mark.asyncio
async def test_playwright_abort_closes_only_its_isolated_context():
    class FakeContext:
        def __init__(self):
            self.closed = False

        async def close(self):
            self.closed = True

    class FakePage:
        def __init__(self):
            self.context = FakeContext()

        def on(self, *_args):
            pass

    page = FakePage()
    session = PlaywrightSession(page, Settings())
    await session.abort()
    assert page.context.closed is True
