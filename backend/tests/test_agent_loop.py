import json

from app.agent.loop import Agent, _should_send_vision
from app.config import Settings
from app.llm.fake import FakeLLM
from tests.fakes import (
    BUG,
    CLICK_1,
    CLICK_2,
    CLICK_3,
    DONE,
    DONE_WITH_EVIDENCE,
    TYPE_1,
    TYPE_2,
    FakeBrowser,
    MemoryRecorder,
    make_obs,
    plan_reply,
    reply,
)


def build(tmp_path, replies, browser=None, **overrides):
    settings = Settings(_env_file=None, data_dir=tmp_path, use_vision=False, allow_private_urls=True, **overrides)
    recorder = MemoryRecorder()
    agent = Agent(llm=FakeLLM(replies), cache=None, settings=settings, recorder=recorder)
    return agent, browser or FakeBrowser(), recorder


async def run(agent, browser, credentials=None, max_steps=10):
    return await agent.run(
        browser=browser,
        start_url="http://demo.test/",
        goal="Sign up and check out",
        credentials=credentials or {},
        max_steps=max_steps,
    )


async def test_done_without_visible_evidence_cannot_pass(tmp_path):
    agent, browser, rec = build(tmp_path, [reply(action="done", summary="Goal achieved")])
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive"
    assert "Completion was not verified" in outcome.summary
    assert rec.steps[-1].status == "inconclusive"


async def test_goal_achieved(tmp_path):
    agent, browser, _rec = build(tmp_path, [CLICK_1, DONE])
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and outcome.steps == 2
    assert browser.performed == [("click", 1, None)]


async def test_agent_heals_after_a_failed_action(tmp_path):
    agent, browser, rec = build(tmp_path, [CLICK_1, CLICK_1, DONE], FakeBrowser(fail_times=1))
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and outcome.heals == 1
    assert rec.steps[0].status == "failed"
    assert rec.steps[1].status == "ok" and rec.steps[1].healed is True


async def test_error_is_shown_to_llm_after_failure(tmp_path):
    agent, browser, _ = build(tmp_path, [CLICK_1, CLICK_1, DONE], FakeBrowser(fail_times=1))
    llm = agent._llm
    await run(agent, browser)
    assert "LAST ACTION FAILED: element not found" in llm.prompts[1]


async def test_gives_up_after_heal_budget(tmp_path):
    agent, browser, rec = build(tmp_path, [CLICK_1] * 5, FakeBrowser(fail_times=99), max_heal_attempts=2)
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and "could not recover" in outcome.summary
    assert outcome.reason_code == "budget_exhausted"
    assert len(rec.steps) == 3  # original attempt + 2 heals


async def test_bug_report_is_returned(tmp_path):
    agent, browser, _ = build(tmp_path, [CLICK_1, BUG])
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and outcome.bug.title == "Cart broken"


async def test_repeating_action_is_stopped(tmp_path):
    agent, browser, _ = build(tmp_path, [CLICK_1] * 5)
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and "repeating" in outcome.summary


async def test_successful_target_is_not_repeated_after_element_refs_change(tmp_path):
    from app.models.agent import AgentAction, PageElement, StepRecord

    agent, _browser, _rec = build(tmp_path, [CLICK_1])
    history = [
        StepRecord(
            index=1,
            action="click",
            element_ref=4,
            element_label="Travel",
            status="ok",
            url="https://books.toscrape.com/catalogue/book_1/index.html",
        )
    ]
    action = AgentAction.model_validate(json.loads(CLICK_1))
    # A newly observed element may have a different numeric ref; the visible target is unchanged.
    element = PageElement(ref=19, role="link", text="Travel", locators=["a"])
    assert agent._is_repeating(
        history, action.model_copy(update={"element_ref": 19}), element,
        "https://books.toscrape.com/catalogue/book_1/index.html",
    )
    assert not agent._is_repeating(
        history, action.model_copy(update={"element_ref": 19}), element,
        "https://books.toscrape.com/catalogue/category/books/travel_32/index.html",
    )


async def test_step_limit(tmp_path):
    agent, browser, _ = build(tmp_path, [CLICK_1, CLICK_2, CLICK_1])
    outcome = await run(agent, browser, max_steps=2)
    assert outcome.status == "inconclusive" and "Step limit" in outcome.summary
    assert outcome.reason_code == "budget_exhausted"


async def test_secrets_never_reach_storage_or_prompts(tmp_path):
    type_pw = reply(action="type", element_ref=1, value="{{password}}")
    agent, browser, rec = build(tmp_path, [type_pw, DONE])
    await run(agent, browser, credentials={"password": "s3cret"})
    assert browser.performed[0][2] == "s3cret"  # the browser got the real value
    assert rec.steps[0].value_display == "{{password}}"  # storage got the placeholder
    everything = json.dumps(rec.events) + "".join(s.model_dump_json() for s in rec.steps) + "".join(agent._llm.prompts)
    assert "s3cret" not in everything


FORM = ("Email", "Password", "Sign up")


async def test_one_ai_request_can_carry_several_actions(tmp_path):
    agent, browser, rec = build(
        tmp_path, [plan_reply(TYPE_1, TYPE_2, CLICK_3), DONE], FakeBrowser([make_obs(*FORM)]), max_actions_per_call=4
    )
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and outcome.steps == 4
    assert [p[0] for p in browser.performed] == ["type", "type", "click"]
    assert len(agent._llm.prompts) == 2  # two AI requests for four steps
    assert [s.index for s in rec.steps] == [1, 2, 3, 4]


async def test_a_failure_in_the_middle_drops_the_rest_of_the_batch(tmp_path):
    browser = FakeBrowser([make_obs(*FORM)], fail_times=1)
    agent, browser, rec = build(tmp_path, [plan_reply(TYPE_1, CLICK_3), CLICK_3, DONE], browser, max_actions_per_call=4)
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive"
    assert browser.performed == [("click", 3, None)]  # the batched click never ran; only the retry did
    assert [s.status for s in rec.steps] == ["failed", "ok", "inconclusive"]
    assert "LAST ACTION FAILED" in agent._llm.prompts[1]


async def test_a_plan_is_cut_at_the_step_limit(tmp_path):
    agent, browser, _ = build(
        tmp_path, [plan_reply(TYPE_1, TYPE_2, CLICK_3)], FakeBrowser([make_obs(*FORM)]), max_actions_per_call=4
    )
    outcome = await run(agent, browser, max_steps=2)
    assert len(browser.performed) == 2
    assert outcome.status == "inconclusive" and "Step limit" in outcome.summary
    assert outcome.reason_code == "budget_exhausted"


async def test_batching_is_off_by_default(tmp_path):
    agent, browser, _ = build(tmp_path, [plan_reply(TYPE_1, CLICK_3), CLICK_1, DONE], FakeBrowser([make_obs(*FORM)]))
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and "too many actions" in agent._llm.prompts[1]
    assert browser.performed == [("click", 1, None)]


async def test_verified_evidence_is_stored_on_the_done_step(tmp_path):
    browser = FakeBrowser(page_texts=["Create your account", "Thanks! Order confirmed."])
    agent, browser, rec = build(tmp_path, [CLICK_1, DONE_WITH_EVIDENCE], browser)
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and rec.steps[-1].evidence == "Order confirmed"


async def test_evidence_that_is_not_on_the_page_is_dropped(tmp_path):
    browser = FakeBrowser(page_texts=["Create your account", "Something else entirely"])
    agent, browser, rec = build(tmp_path, [CLICK_1, DONE_WITH_EVIDENCE], browser)
    await run(agent, browser)
    assert rec.steps[-1].evidence is None


async def test_evidence_that_was_already_on_the_start_page_is_dropped(tmp_path):
    browser = FakeBrowser(page_texts=["Order confirmed banner", "Order confirmed banner"])
    agent, browser, rec = build(tmp_path, [CLICK_1, DONE_WITH_EVIDENCE], browser)
    await run(agent, browser)
    assert rec.steps[-1].evidence is None



async def test_agent_resumes_from_a_safe_checkpoint_without_replaying_completed_steps(tmp_path):
    from app.models.agent import StepRecord

    browser = FakeBrowser(page_texts=["Order confirmed"])
    agent, browser, recorder = build(tmp_path, [DONE_WITH_EVIDENCE], browser)
    prior_step = StepRecord(
        index=1, action="click", element_ref=1, element_label="Open product",
        status="ok", url="http://demo.test/catalog",
    )
    checkpoint = {
        "phase": "ready",
        "url": "http://demo.test/product/1",
        "title": "Product",
        "step_index": 1,
        "max_steps": 5,
        "history": [prior_step.model_dump()],
        "heals": 0,
        "failures_in_row": 0,
        "last_error": None,
        "start_text": "Catalog",
        "start_title": "Store",
        "has_credentials": False,
    }

    outcome = await agent.run(
        browser=browser,
        start_url="http://demo.test/",
        goal="Inspect the product",
        credentials={},
        max_steps=5,
        resume_checkpoint=checkpoint,
    )

    assert browser.opened == ["http://demo.test/product/1"]
    assert outcome.status == "inconclusive"
    assert outcome.steps == 2
    assert recorder.steps[-1].index == 2


async def test_invalid_element_reference_reobserves_before_retrying_plan(tmp_path):
    invalid = reply(action="click", element_ref=41)
    agent, browser, _rec = build(
        tmp_path,
        [invalid, invalid, invalid, DONE_WITH_EVIDENCE],
        FakeBrowser(page_texts=["Initial page", "Order confirmed"]),
    )
    outcome = await run(agent, browser)

    assert outcome.status == "inconclusive"
    assert outcome.steps == 1
    assert len(agent._llm.prompts) == 4
    assert "Invalid plan (1/3)" in agent._llm.prompts[3]
    assert browser.performed == []


async def test_read_only_inventory_can_pass_without_changing_the_page(tmp_path):
    from app.models.agent import Observation, PageElement
    observation = Observation(
        url="http://demo.test/login", title="Sign in",
        visible_text="Demo Login Username Password",
        elements=[
            PageElement(ref=1, role="input", text="Username", input_type="text", accessible_name="Username"),
            PageElement(ref=2, role="input", text="Password", input_type="password", accessible_name="Password"),
            PageElement(ref=3, role="button", text="Login", input_type="submit", accessible_name="Login"),
        ],
    )
    report = "Username — input (text); Password — input (password); Login — button (submit)."
    done = reply(action="done", summary=report, evidence="Demo Login")
    agent, browser, recorder = build(
        tmp_path, [done],
        FakeBrowser([observation], page_texts=["Demo Login Username Password", "Demo Login Username Password"]),
    )
    outcome = await agent.run(
        browser=browser, start_url="http://demo.test/login",
        goal="Inspect every visible input and button. Report each label and type. Do not enter credentials or submit the form.",
        credentials={}, max_steps=5,
    )
    assert outcome.status == "passed"
    assert browser.performed == []
    assert recorder.steps[-1].evidence == "Demo Login"


async def test_read_only_inventory_fails_when_a_visible_control_is_omitted(tmp_path):
    from app.models.agent import Observation, PageElement
    observation = Observation(
        url="http://demo.test/login", title="Sign in",
        visible_text="Username Password Login",
        elements=[
            PageElement(ref=1, role="input", text="Username", input_type="text"),
            PageElement(ref=2, role="input", text="Password", input_type="password"),
            PageElement(ref=3, role="button", text="Login", input_type="submit"),
        ],
    )
    done = reply(action="done", summary="Username — input (text); Login — button (submit).", evidence="Username")
    agent, browser, recorder = build(
        tmp_path, [done],
        FakeBrowser([observation], page_texts=["Username Password Login", "Username Password Login"]),
    )
    outcome = await agent.run(
        browser=browser, start_url="http://demo.test/login",
        goal="Inspect every visible input and button. Report each label and type. Do not submit.",
        credentials={}, max_steps=5,
    )
    assert outcome.status == "inconclusive"
    assert "Password" in outcome.summary
    assert recorder.steps[-1].status == "inconclusive"


async def test_unknown_action_outcome_is_terminal_and_never_replanned(tmp_path):
    from app.browser.base import ActionOutcomeUnknown

    class UnknownBrowser(FakeBrowser):
        async def perform(self, action, element, value):
            self.performed.append((action.action, action.element_ref, value))
            raise ActionOutcomeUnknown("Action may have been applied; stopped without retrying.")

    agent, browser, recorder = build(tmp_path, [CLICK_1, CLICK_1, DONE], UnknownBrowser())
    outcome = await run(agent, browser)

    assert outcome.status == "inconclusive"
    assert outcome.reason_code == "ACTION_OUTCOME_UNKNOWN"
    assert len(agent._llm.prompts) == 1
    assert len(browser.performed) == 1
    assert recorder.steps[-1].status == "inconclusive"


def test_adaptive_vision_skips_images_for_dom_rich_documentation_pages():
    from app.models.agent import Observation

    observation = Observation(
        url="https://docs.example.dev/",
        title="API Documentation",
        elements=make_obs("Search", "Guides", "API reference").elements,
        visible_text="API reference authentication endpoints request response examples " * 20,
        structures=[{"type": "heading", "text": "Getting started"}],
    )
    assert _should_send_vision("Find the authentication guide", observation, enabled=True) is False


def test_adaptive_vision_keeps_screenshots_for_visual_goals():
    from app.models.agent import Observation

    observation = Observation(
        url="https://docs.example.dev/",
        title="Charts",
        elements=make_obs("Search", "Guides").elements,
        visible_text="A page containing chart documentation and text.",
    )
    assert _should_send_vision("Check whether the chart is visually aligned", observation, enabled=True) is True


def test_adaptive_vision_uses_screenshot_for_sparse_observations():
    from app.models.agent import Observation

    observation = Observation(url="https://app.example.dev/", title="Canvas", elements=[])
    assert _should_send_vision("Inspect this page", observation, enabled=True) is True


def test_adaptive_vision_respects_global_vision_disable():
    from app.models.agent import Observation

    observation = Observation(url="https://app.example.dev/", title="Canvas", elements=[])
    assert _should_send_vision("Inspect the chart visually", observation, enabled=False) is False



def test_stale_ref_rebinds_to_unique_semantic_name_with_minor_wording_change():
    from app.agent.parser import _resolve_element_by_label
    from app.models.agent import AgentAction, Observation, PageElement

    observation = Observation(
        url="https://docs.example.dev/",
        title="Docs",
        elements=[
            PageElement(ref=7, role="input", text="Search", accessible_name="Search", semantic_role="searchbox"),
            PageElement(ref=8, role="button", text="Get started", accessible_name="Get started"),
        ],
    )
    action = AgentAction(
        action="type", element_ref=99, target_label="Search field",
        value="authentication", reasoning="Search the documentation",
    )
    resolved = _resolve_element_by_label(action, observation)
    assert resolved is not None
    assert resolved.element_ref == 7


def test_stale_ref_does_not_rebind_when_semantic_targets_are_ambiguous():
    from app.agent.parser import _resolve_element_by_label
    from app.models.agent import AgentAction, Observation, PageElement

    observation = Observation(
        url="https://docs.example.dev/",
        title="Docs",
        elements=[
            PageElement(ref=2, role="button", text="Continue", accessible_name="Continue"),
            PageElement(ref=9, role="button", text="Continue", accessible_name="Continue"),
        ],
    )
    action = AgentAction(
        action="click", element_ref=99, target_label="Continue",
        reasoning="Continue to the next page",
    )
    assert _resolve_element_by_label(action, observation) is None


def test_stale_ref_never_rebinds_by_position_or_unrelated_context():
    from app.agent.parser import _resolve_element_by_label
    from app.models.agent import AgentAction, Observation, PageElement

    observation = Observation(
        url="https://docs.example.dev/",
        title="Docs",
        elements=[PageElement(ref=1, role="button", text="Settings")],
    )
    action = AgentAction(
        action="click", element_ref=99, target_label="Deploy",
        reasoning="The target is near the top right",
    )
    assert _resolve_element_by_label(action, observation) is None


async def test_successful_loop_step_screenshot_captures_the_post_action_page(tmp_path):
    class ChangingScreenshotBrowser(FakeBrowser):
        async def screenshot(self):
            return f"page-state-{len(self.performed)}".encode()

    browser = ChangingScreenshotBrowser([make_obs("Continue")])
    agent, browser, recorder = build(tmp_path, [CLICK_1, DONE], browser)

    await run(agent, browser)

    step_one_images = [png for index, png in recorder.screenshots if index == 1]
    assert step_one_images[0] == b"page-state-0"
    assert step_one_images[-1] == b"page-state-1"
    assert recorder.steps[0].screenshot_url == "/shot/1"
    assert recorder.steps[0].url == browser.url



async def test_explicit_navigation_goal_uses_final_snapshot_verifier(tmp_path, monkeypatch):
    from app.agent.navigation_verifier import NavigationVerification

    monkeypatch.setattr(
        "app.agent.loop.verify_navigation_goal",
        lambda goal, **snapshot: NavigationVerification(
            applicable=True, passed=True, evidence="First Steps"
        ),
    )
    settings = Settings(_env_file=None, data_dir=tmp_path, use_vision=False, allow_private_urls=True)
    recorder = MemoryRecorder()
    agent = Agent(llm=FakeLLM([DONE]), cache=None, settings=settings, recorder=recorder)
    browser = FakeBrowser(page_texts=["Initial page", "First Steps tutorial"])

    outcome = await agent.run(
        browser=browser,
        start_url="http://demo.test/",
        goal="Navigate to the page titled 'First Steps' and stop there.",
        credentials={},
        max_steps=5,
    )

    assert outcome.status == "passed"
    assert outcome.requirement_results[0].verdict == "supported"
    assert recorder.steps[-1].evidence == "First Steps"


async def test_explicit_navigation_goal_cannot_pass_when_final_target_is_not_verified(tmp_path, monkeypatch):
    from app.agent.navigation_verifier import NavigationVerification

    monkeypatch.setattr(
        "app.agent.loop.verify_navigation_goal",
        lambda goal, **snapshot: NavigationVerification(
            applicable=True,
            passed=False,
            error="Final navigation target 'First Steps' was not verified.",
        ),
    )
    settings = Settings(_env_file=None, data_dir=tmp_path, use_vision=False, allow_private_urls=True)
    recorder = MemoryRecorder()
    agent = Agent(llm=FakeLLM([DONE]), cache=None, settings=settings, recorder=recorder)
    browser = FakeBrowser(page_texts=["Initial page", "Wrong page"])

    outcome = await agent.run(
        browser=browser,
        start_url="http://demo.test/",
        goal="Navigate to the page titled 'First Steps' and stop there.",
        credentials={},
        max_steps=5,
    )

    assert outcome.status == "inconclusive"
    assert outcome.requirement_results[0].verdict == "undetermined"
    assert "Final navigation target" in outcome.summary
