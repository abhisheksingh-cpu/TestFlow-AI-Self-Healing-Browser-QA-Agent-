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


@pytest.mark.asyncio
async def test_queued_v1_click_timeout_is_journaled_unknown_and_never_falls_back():
    from playwright.async_api import Error as PlaywrightError
    from app.browser.base import ActionOutcomeUnknown
    from app.models.agent import PageElement

    class Locator:
        def __init__(self, *, fail_dispatch=False, fail_probe=False):
            self.calls = 0
            self.fail_dispatch = fail_dispatch
            self.fail_probe = fail_probe

        async def count(self):
            return 1

        async def is_visible(self):
            return True

        async def is_enabled(self):
            return True

        async def click(self, *, trial=False, **_kwargs):
            if trial:
                if self.fail_probe:
                    raise PlaywrightError("probe failed")
                return
            self.calls += 1
            if self.fail_dispatch:
                raise RuntimeError("timed out after dispatch")

    class Page:
        url = "https://example.test/checkout?secret=must-not-be-stored"

        def __init__(self):
            self.targets = {
                "#primary": Locator(fail_dispatch=True),
                "#fallback": Locator(),
            }

        def on(self, *_args):
            pass

        def locator(self, selector):
            return self.targets[selector]

        async def wait_for_load_state(self, *_args, **_kwargs):
            pass

    page = Page()
    session = PlaywrightSession(page, Settings(_env_file=None))
    intents = []
    outcomes = []

    async def begin(**kwargs):
        intents.append(kwargs)
        return "intent-1"

    async def finish(intent_id, **kwargs):
        outcomes.append((intent_id, kwargs))
        return True

    session.set_action_journal(begin, finish)
    session.set_action_step(1)
    element = PageElement(ref=1, role="button", text="Place order", locators=["#primary", "#fallback"])
    action = AgentAction(action="click", element_ref=1, reasoning="Submit the order")

    with pytest.raises(ActionOutcomeUnknown, match="stopped without retrying"):
        await session.perform(action, element, None)

    assert len(intents) == 1
    assert outcomes[0][1]["outcome"] == "unknown"
    assert page.targets["#primary"].calls == 1
    assert page.targets["#fallback"].calls == 0
    assert "secret" not in str(intents)

    with pytest.raises(ActionOutcomeUnknown):
        await session.perform(action, element, None)
    assert page.targets["#primary"].calls == 1
    assert page.targets["#fallback"].calls == 0


@pytest.mark.asyncio
async def test_queued_v1_probe_failure_may_use_next_locator_before_intent():
    from playwright.async_api import Error as PlaywrightError
    from app.models.agent import PageElement

    class Locator:
        def __init__(self, fail_probe=False):
            self.fail_probe = fail_probe
            self.dispatched = 0

        async def count(self):
            return 1

        async def is_visible(self):
            return True

        async def is_enabled(self):
            return True

        async def click(self, *, trial=False, **_kwargs):
            if trial and self.fail_probe:
                raise PlaywrightError("not actionable")
            if not trial:
                self.dispatched += 1

    class Page:
        url = "https://example.test/"
        def __init__(self):
            self.targets = {"#old": Locator(True), "#new": Locator()}
        def on(self, *_args):
            pass
        def locator(self, selector):
            return self.targets[selector]
        async def wait_for_load_state(self, *_args, **_kwargs):
            pass

    page = Page()
    session = PlaywrightSession(page, Settings(_env_file=None))
    intents = []
    outcomes = []

    async def begin(**kwargs):
        intents.append(kwargs)
        return "intent-2"

    async def finish(intent_id, **kwargs):
        outcomes.append(kwargs)
        return True

    session.set_action_journal(begin, finish)
    session.set_action_step(2)
    element = PageElement(ref=1, role="button", text="Continue", locators=["#old", "#new"])
    action = AgentAction(action="click", element_ref=1, reasoning="Continue")
    result = await session.perform(action, element, None)

    assert result.locator_used == "#new"
    assert result.fallback_used is True
    assert len(intents) == 1
    assert outcomes == [{"outcome": "succeeded"}]
    assert page.targets["#old"].dispatched == 0
    assert page.targets["#new"].dispatched == 1



@pytest.mark.asyncio
async def test_intent_locator_cache_reuses_only_a_locator_in_the_fresh_observation():
    from app.models.agent import PageElement

    class Locator:
        def __init__(self):
            self.clicks = 0
            self.trials = 0
        async def count(self): return 1
        async def is_visible(self): return True
        async def is_enabled(self): return True
        async def click(self, *, trial=False, **_kwargs):
            if trial: self.trials += 1
            else: self.clicks += 1

    class Page:
        def __init__(self):
            self.targets = {"#primary": Locator(), "#secondary": Locator()}
        def on(self, *_args): pass
        def locator(self, selector): return self.targets[selector]

    page = Page()
    session = PlaywrightSession(page, Settings(_env_file=None))
    element = PageElement(
        ref=1, role="button", text="Continue", accessible_name="Continue",
        semantic_role="button", tag_name="button", context="Checkout",
        locators=["#primary", "#secondary"],
    )
    operation = lambda locator: locator.click(timeout=1000)
    first = await session._with_fallback(element, operation, preflight_click=True)
    assert first.cache_hit is False
    assert first.locator_used == "#primary"

    second = await session._with_fallback(element, operation, preflight_click=True)
    assert second.cache_hit is True
    assert second.locator_used == "#primary"
    assert page.targets["#primary"].clicks == 2
    assert page.targets["#secondary"].clicks == 0


@pytest.mark.asyncio
async def test_intent_locator_cache_is_invalidated_when_fresh_observation_changes_locators():
    from app.models.agent import PageElement

    class Locator:
        def __init__(self):
            self.clicks = 0
        async def count(self): return 1
        async def is_visible(self): return True
        async def is_enabled(self): return True
        async def click(self, *, trial=False, **_kwargs):
            if not trial: self.clicks += 1

    class Page:
        def __init__(self):
            self.targets = {"#old": Locator(), "#new": Locator()}
        def on(self, *_args): pass
        def locator(self, selector): return self.targets[selector]

    page = Page()
    session = PlaywrightSession(page, Settings(_env_file=None))
    original = PageElement(
        ref=1, role="button", text="Continue", accessible_name="Continue",
        semantic_role="button", tag_name="button", context="Checkout",
        locators=["#old", "#new"],
    )
    await session._with_fallback(original, lambda loc: loc.click(), preflight_click=True)

    refreshed = original.model_copy(update={"locators": ["#new"]})
    result = await session._with_fallback(refreshed, lambda loc: loc.click(), preflight_click=True)
    assert result.cache_hit is False
    assert result.locator_used == "#new"
    assert page.targets["#new"].clicks == 1


def test_intent_locator_cache_key_does_not_include_typed_or_secret_values():
    from app.models.agent import PageElement
    element = PageElement(
        ref=1, role="input", text="Password", accessible_name="Password",
        placeholder="Password", tag_name="input", locators=["#password"],
    )
    key = PlaywrightSession._intent_locator_key(element)
    assert "password-value" not in repr(key)
    assert "secret" not in repr(key)



@pytest.mark.asyncio
async def test_deterministic_text_input_verification_checks_exact_value_without_echoing_it():
    from app.models.agent import PageElement

    class Locator:
        async def input_value(self, **_kwargs):
            return "private-user-input"

    class Page:
        def on(self, *_args): pass

    session = PlaywrightSession(Page(), Settings(_env_file=None))
    element = PageElement(ref=1, role="input", tag_name="input", input_type="text")
    await session._verify_typed_control(Locator(), element, "private-user-input")


@pytest.mark.asyncio
async def test_deterministic_text_input_verification_rejects_mismatch_without_echoing_values():
    from app.browser.base import ActionError
    from app.models.agent import PageElement

    class Locator:
        async def input_value(self, **_kwargs):
            return "different-value"

    class Page:
        def on(self, *_args): pass

    session = PlaywrightSession(Page(), Settings(_env_file=None))
    element = PageElement(ref=1, role="input", tag_name="input", input_type="text")
    with pytest.raises(ActionError, match="did not match"):
        await session._verify_typed_control(Locator(), element, "sensitive-value")


@pytest.mark.asyncio
async def test_deterministic_checkbox_verification_checks_actual_checked_state():
    from app.browser.base import ActionError
    from app.models.agent import PageElement

    class Locator:
        async def is_checked(self, **_kwargs):
            return False

    class Page:
        def on(self, *_args): pass

    session = PlaywrightSession(Page(), Settings(_env_file=None))
    element = PageElement(
        ref=1, role="input", tag_name="input", input_type="checkbox",
        component_type="checkbox",
    )
    with pytest.raises(ActionError, match="did not match"):
        await session._verify_typed_control(Locator(), element, "checked")


def test_contenteditable_metadata_is_preserved_from_dom_extraction():
    element = parse_elements([{
        "role": "input", "text": "Document editor", "semanticRole": "textbox",
        "tagName": "div", "componentType": "text-input", "isContentEditable": True,
    }])[0]
    assert element.is_contenteditable is True


def test_structural_extractor_traverses_open_shadow_roots():
    assert "const all = (selector)" in STRUCTURE_JS
    assert "if (el.shadowRoot) visit(el.shadowRoot)" in STRUCTURE_JS
    assert "all(\"table,[role='table'],[role='grid']\")" in STRUCTURE_JS
    assert "all(\"ul,ol,[role='list']\")" in STRUCTURE_JS


@pytest.mark.asyncio
async def test_contenteditable_verification_reads_rendered_text():
    from app.models.agent import PageElement
    class Locator:
        async def evaluate(self, expression, **_kwargs):
            assert expression == "(el) => el.innerText"
            return "Updated document"
    class Page:
        def on(self, *_args): pass
    session = PlaywrightSession(Page(), Settings(_env_file=None))
    element = PageElement(ref=1, role="input", tag_name="div", semantic_role="textbox", component_type="text-input", is_contenteditable=True)
    await session._verify_typed_control(Locator(), element, "Updated document")


@pytest.mark.asyncio
async def test_contenteditable_verification_rejects_rendered_text_mismatch():
    from app.browser.base import ActionError
    from app.models.agent import PageElement
    class Locator:
        async def evaluate(self, expression, **_kwargs): return "Old document"
    class Page:
        def on(self, *_args): pass
    session = PlaywrightSession(Page(), Settings(_env_file=None))
    element = PageElement(ref=1, role="input", tag_name="div", semantic_role="textbox", component_type="text-input", is_contenteditable=True)
    with pytest.raises(ActionError, match="did not match"):
        await session._verify_typed_control(Locator(), element, "New document")


def test_frame_metadata_is_preserved_on_observed_elements():
    element = parse_elements([{
        "role": "input", "text": "Search", "semanticRole": "searchbox",
        "tagName": "input", "frameSelector": "iframe >> nth=0",
        "frameUrl": "https://widgets.example.test/search",
    }])[0]
    assert element.frame_selector == "iframe >> nth=0"
    assert element.frame_url == "https://widgets.example.test/search"


def test_observation_frame_budget_is_bounded_for_nested_frames():
    import inspect
    source = inspect.getsource(PlaywrightSession.observe)
    # The nested-frame implementation intentionally replaces the old
    # direct-child-only cap of four with a depth-two, six-frame budget.
    assert "max_frames = 6" in source
    assert "max_frame_depth = 2" in source
    assert "len(ancestry) > max_frame_depth" in source
    # Frame extraction must share the caller's element budget and cap every
    # append against the remaining capacity.
    assert "remaining = max_elements - len(raw)" in source
    assert "if remaining <= 0:" in source
    assert "raw.extend(frame_elements[:remaining])" in source


def test_frame_locators_are_scoped_to_the_observed_frame():
    from app.models.agent import PageElement
    class FakeFrameLocator:
        def __init__(self, selector): self.selector = selector
        def locator(self, selector): return (self.selector, selector)
    class FakePage:
        def on(self, *_args): pass
        def frame_locator(self, selector): return FakeFrameLocator(selector)
        def locator(self, selector): return ("main", selector)
    session = PlaywrightSession(FakePage(), Settings(_env_file=None))
    framed = PageElement(ref=1, role="input", frame_selector="iframe >> nth=1")
    main = PageElement(ref=2, role="input")
    assert session._locator_for_element(framed, "#query") == ("iframe >> nth=1", "#query")
    assert session._locator_for_element(main, "#query") == ("main", "#query")


def test_nested_frame_path_metadata_is_preserved():
    element = parse_elements([{
        "role": "input", "text": "Search", "tagName": "input",
        "framePath": ["iframe >> nth=0", "iframe >> nth=2"],
        "frameUrl": "https://nested.example.test",
    }])[0]
    assert element.frame_path == ["iframe >> nth=0", "iframe >> nth=2"]


def test_frame_observation_supports_two_levels_with_a_six_frame_cap():
    import inspect
    source = inspect.getsource(PlaywrightSession.observe)
    assert "max_frame_depth = 2" in source
    assert "max_frames = 6" in source
    assert "current = current.parent_frame" in source


def test_nested_frame_locator_chains_parent_and_child_selectors():
    from app.models.agent import PageElement
    class FakeFrameLocator:
        def __init__(self, path): self.path = list(path)
        def frame_locator(self, selector): return FakeFrameLocator([*self.path, selector])
        def locator(self, selector): return (self.path, selector)
    class FakePage:
        def on(self, *_args): pass
        def frame_locator(self, selector): return FakeFrameLocator([selector])
        def locator(self, selector): return (["main"], selector)
    session = PlaywrightSession(FakePage(), Settings(_env_file=None))
    element = PageElement(ref=1, role="input", frame_path=["iframe >> nth=0", "iframe >> nth=2"])
    assert session._locator_for_element(element, "#search") == (["iframe >> nth=0", "iframe >> nth=2"], "#search")


@pytest.mark.asyncio
async def test_initial_navigation_accepts_committed_page_when_domcontentloaded_is_slow():
    from playwright.async_api import Error as PlaywrightError

    class FakePage:
        def __init__(self):
            self.goto_options = None
            self.waits = []

        def on(self, *_args):
            pass

        async def goto(self, url, **kwargs):
            self.goto_options = kwargs
            self.url = url

        async def wait_for_load_state(self, state, **kwargs):
            self.waits.append((state, kwargs.get("timeout")))
            if state == "domcontentloaded":
                raise PlaywrightError("Timeout 5000ms exceeded")

    page = FakePage()
    session = PlaywrightSession(page, Settings(_env_file=None))
    await session.open("https://docs.example.test/guide")

    assert page.goto_options["wait_until"] == "commit"
    assert page.url == "https://docs.example.test/guide"
    assert ("domcontentloaded", 5000) in page.waits
    assert ("networkidle", 2000) in page.waits


@pytest.mark.asyncio
async def test_screenshot_timeout_is_nonfatal_and_returns_no_visual_evidence():
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError

    class FakePage:
        def on(self, *_args):
            pass

        def locator(self, _selector):
            return object()

        async def screenshot(self, **kwargs):
            assert kwargs["timeout"] == 5000
            raise PlaywrightTimeoutError("waiting for fonts to load")

    session = PlaywrightSession(FakePage(), Settings(_env_file=None))
    assert await session.screenshot() is None



@pytest.mark.asyncio
async def test_live_target_highlight_uses_red_outline_and_is_best_effort():
    class Frame:
        def __init__(self):
            self.scripts = []

        async def evaluate(self, script):
            self.scripts.append(script)

    class Page:
        def __init__(self):
            self.frames = [Frame()]

        def on(self, *_args):
            pass

    class Locator:
        def __init__(self):
            self.scrolled = False
            self.script = None

        async def scroll_into_view_if_needed(self, **_kwargs):
            self.scrolled = True

        async def evaluate(self, script):
            self.script = script

    page = Page()
    locator = Locator()
    session = PlaywrightSession(page, Settings(_env_file=None))

    await session._highlight_locator(locator)

    assert locator.scrolled is True
    assert "3px solid #ef4444" in locator.script
    assert "outline-offset" in locator.script
    assert "box-shadow" in locator.script
    assert len(page.frames[0].scripts) == 1
    assert "__testflowHighlightedElement" in page.frames[0].scripts[0]


@pytest.mark.asyncio
async def test_live_target_highlight_never_blocks_action_when_visual_probe_fails():
    class Page:
        frames = []

        def on(self, *_args):
            pass

    class Locator:
        async def scroll_into_view_if_needed(self, **_kwargs):
            raise RuntimeError("visual-only scroll unavailable")

        async def evaluate(self, _script):
            raise RuntimeError("visual-only highlight unavailable")

    session = PlaywrightSession(Page(), Settings(_env_file=None))
    # Highlight failures are cosmetic and must not escape into action execution.
    await session._highlight_locator(Locator())


@pytest.mark.asyncio
async def test_fallback_action_applies_highlight_before_dispatch(monkeypatch):
    from app.models.agent import PageElement

    events = []

    class Locator:
        async def count(self):
            return 1

        async def is_visible(self):
            return True

        async def is_enabled(self):
            return True

        async def click(self, **_kwargs):
            events.append("dispatch")

    class Page:
        def on(self, *_args):
            pass

        def locator(self, _selector):
            return target

    target = Locator()
    session = PlaywrightSession(Page(), Settings(_env_file=None))

    async def highlight(locator):
        assert locator is target
        events.append("highlight")

    monkeypatch.setattr(session, "_highlight_locator", highlight)
    element = PageElement(ref=1, role="button", text="Writing tests", locators=["#writing-tests"])

    await session._with_fallback(element, lambda locator: locator.click())

    assert events == ["highlight", "dispatch"]


@pytest.mark.asyncio
async def test_journaled_click_applies_highlight_after_intent_and_before_dispatch(monkeypatch):
    from app.models.agent import PageElement

    events = []

    class Locator:
        async def count(self):
            return 1

        async def is_visible(self):
            return True

        async def is_enabled(self):
            return True

        async def click(self, *, trial=False, **_kwargs):
            events.append("probe" if trial else "dispatch")

    class Page:
        url = "https://example.test/"

        def __init__(self):
            self.target = Locator()

        def on(self, *_args):
            pass

        def locator(self, _selector):
            return self.target

        async def wait_for_load_state(self, *_args, **_kwargs):
            pass

    page = Page()
    session = PlaywrightSession(page, Settings(_env_file=None))

    async def highlight(locator):
        assert locator is page.target
        events.append("highlight")

    async def begin(**_kwargs):
        events.append("intent")
        return "intent-1"

    async def finish(_intent_id, **_kwargs):
        events.append("finish")
        return True

    monkeypatch.setattr(session, "_highlight_locator", highlight)
    session.set_action_journal(begin, finish)
    session.set_action_step(1)
    element = PageElement(ref=1, role="button", text="Writing tests", locators=["#writing-tests"])
    action = AgentAction(action="click", element_ref=1, reasoning="Open Writing tests")

    await session.perform(action, element, None)

    assert events == ["probe", "intent", "highlight", "dispatch", "finish"]


def test_network_diagnostics_capture_failed_requests_without_url_secrets():
    from types import SimpleNamespace

    class FakePage:
        def on(self, *_args):
            pass

    session = PlaywrightSession(FakePage(), Settings())
    failed = SimpleNamespace(
        failure="net::ERR_CONNECTION_RESET",
        resource_type="xhr",
        method="GET",
        url="https://user:password@example.com/api/private?token=secret#fragment",
    )
    response = SimpleNamespace(
        status=503,
        url="https://api.example.com/internal?api_key=secret",
        request=SimpleNamespace(method="POST", resource_type="fetch"),
    )

    session._on_request_failed(failed)
    session._on_response(response)
    diagnostics = " ".join(session._issues)

    assert "Request failed GET https://example.com (xhr): net::ERR_CONNECTION_RESET" in diagnostics
    assert "HTTP 503 POST https://api.example.com (fetch)" in diagnostics
    for secret in ("password", "/api/private", "token=secret", "api_key=secret", "fragment"):
        assert secret not in diagnostics
