"""Same behaviour as tests/test_agent_loop.py, but for the LangGraph engine."""

import asyncio
import json

import pytest

pytest.importorskip("langgraph")  # skipped until requirements-week2.txt is installed

from app.agent.approval import ApprovalGate
from app.agent.graph import GraphAgent
from app.browser.playwright_browser import normalize_playwright_key
from app.config import Settings
from app.llm.fake import FakeLLM
from app.observability import Tracer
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


def build(tmp_path, replies, browser=None, gate=None, checkpointer=None, **overrides):
    settings = Settings(_env_file=None, data_dir=tmp_path, use_vision=False, allow_private_urls=True, **overrides)
    recorder = MemoryRecorder()
    statuses: list[str] = []

    async def on_status(status: str) -> None:
        statuses.append(status)

    agent = GraphAgent(
        llm=FakeLLM(replies),
        cache=None,
        settings=settings,
        recorder=recorder,
        run_id="run1",
        gate=gate or ApprovalGate(),
        on_status=on_status,
        tracer=Tracer(),
        checkpointer=checkpointer,
    )
    return agent, browser or FakeBrowser(), recorder, statuses


async def run(agent, browser, credentials=None, max_steps=10):
    return await agent.run(
        browser=browser,
        start_url="http://demo.test/",
        goal="Sign up and check out",
        credentials=credentials or {},
        max_steps=max_steps,
    )


async def test_objective_ledger_is_in_graph_state_and_unverified_objectives_stay_inconclusive(tmp_path):
    agent, browser, _rec, _ = build(tmp_path, [reply(action="done", summary="Profile inspected", evidence="Profile")])
    goal = "Open the profile, then inspect the account status."
    outcome = await agent.run(browser=browser, start_url="http://demo.test/", goal=goal, credentials={}, max_steps=4)
    assert outcome.status == "inconclusive"
    assert len(outcome.requirement_results) == 2
    assert all(item.verdict == "undetermined" for item in outcome.requirement_results)
    assert "objective-1" in agent._llm.prompts[0]
    assert "objective-2" in agent._llm.prompts[0]


async def test_done_without_visible_evidence_cannot_pass(tmp_path):
    agent, browser, rec, _ = build(tmp_path, [reply(action="done", summary="Goal achieved")])
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive"
    assert "Completion was not verified" in outcome.summary
    assert rec.steps[-1].status == "inconclusive"


async def test_goal_achieved(tmp_path):
    agent, browser, _rec, _ = build(tmp_path, [CLICK_1, DONE])
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and outcome.steps == 2
    assert browser.performed == [("click", 1, None)]


async def test_catalogue_inventory_does_not_require_product_url_or_model_evidence(tmp_path):
    page_text = "A Light in the Attic £51.77 In stock (22 available) Tipping the Velvet £53.74 In stock (20 available)"
    cards = [
        {"kind": "card", "label": "A Light in the Attic", "text": "A Light in the Attic £51.77 In stock (22 available)", "links": [{"text": "A Light in the Attic", "href": "https://books.test/book-1"}]},
        {"kind": "card", "label": "Tipping the Velvet", "text": "Tipping the Velvet £53.74 In stock (20 available)", "links": [{"text": "Tipping the Velvet", "href": "https://books.test/book-2"}]},
    ]
    observation = make_obs("A Light in the Attic", "Tipping the Velvet").model_copy(update={"visible_text": page_text, "structures": cards})
    browser = FakeBrowser([observation], page_texts=["Books to Scrape", page_text])
    goal = "Inspect every visible book card on the first catalogue page. Report each book's exact title, displayed price, and availability status. Do not open individual books or navigate to another page."
    summary = "1. A Light in the Attic — £51.77 — In stock (22 available)\n2. Tipping the Velvet — £53.74 — In stock (20 available)"
    agent, browser, recorder, _ = build(tmp_path, [reply(action="done", summary=summary)], browser)
    outcome = await agent.run(browser=browser, start_url="http://demo.test/", goal=goal, credentials={}, max_steps=3)
    assert outcome.status == "passed", outcome.summary
    assert recorder.steps[-1].evidence == "A Light in the Attic"


async def test_catalogue_inventory_accepts_full_dom_title_when_visible_text_is_clipped(tmp_path):
    visible = "A Light in the ... £51.77 In stock (22 available) Tipping the Velvet £53.74 In stock (20 available)"
    cards = [
        {
            "kind": "card",
            "label": "A Light in the ...",
            "text": "A Light in the ... £51.77 In stock (22 available)",
            "title_candidates": ["A Light in the Attic"],
            "links": [{"text": "A Light in the ...", "title": "A Light in the Attic", "href": "https://books.test/book-1"}],
        },
        {
            "kind": "card",
            "label": "Tipping the Velvet",
            "text": "Tipping the Velvet £53.74 In stock (20 available)",
            "title_candidates": ["Tipping the Velvet"],
            "links": [{"text": "Tipping the Velvet", "title": "Tipping the Velvet", "href": "https://books.test/book-2"}],
        },
    ]
    observation = make_obs("A Light in the ...", "Tipping the Velvet").model_copy(
        update={"visible_text": visible, "structures": cards}
    )
    browser = FakeBrowser([observation], page_texts=["Books to Scrape", visible])
    goal = "Inspect every visible book card on the first catalogue page. Report each book's exact title, displayed price, and availability status. Do not open individual books or navigate to another page."
    summary = (
        "1. A Light in the Attic — £51.77 — In stock (22 available)\n"
        "2. Tipping the Velvet — £53.74 — In stock (20 available)"
    )
    agent, browser, recorder, _ = build(tmp_path, [reply(action="done", summary=summary)], browser)
    outcome = await agent.run(browser=browser, start_url="http://demo.test/", goal=goal, credentials={}, max_steps=3)
    assert outcome.status == "passed", outcome.summary
    assert recorder.steps[-1].evidence == "A Light in the Attic"


async def test_agent_heals_after_a_failed_action(tmp_path):
    agent, browser, rec, _ = build(tmp_path, [CLICK_1, CLICK_1, DONE], FakeBrowser(fail_times=1))
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and outcome.heals == 1
    assert rec.steps[0].status == "failed" and rec.steps[1].healed is True
    assert "LAST ACTION FAILED: element not found" in agent._llm.prompts[1]


async def test_gives_up_after_heal_budget(tmp_path):
    agent, browser, rec, _ = build(tmp_path, [CLICK_1] * 5, FakeBrowser(fail_times=99), max_heal_attempts=2)
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and "could not recover" in outcome.summary
    assert outcome.reason_code == "budget_exhausted"
    assert len(rec.steps) == 3


async def test_bug_report_is_returned(tmp_path):
    agent, browser, _, _ = build(tmp_path, [CLICK_1, BUG])
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and outcome.bug.title == "Cart broken"


async def test_repeated_successful_action_triggers_replan_and_next_objective(tmp_path):
    agent, browser, _, _ = build(tmp_path, [CLICK_1, CLICK_1, CLICK_2, DONE])
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive"
    assert browser.performed == [("click", 1, None), ("click", 2, None)]
    assert "Skipped repeated action" in agent._llm.prompts[2]


async def test_click_to_current_page_url_is_skipped_after_navigation(tmp_path):
    home = make_obs("Travel").model_copy(update={
        "url": "https://books.toscrape.com/",
        "elements": [make_obs("Travel").elements[0].model_copy(
            update={"role": "link", "href": "/catalogue/category/books/travel_2/index.html"}
        )],
    })
    travel = make_obs("Travel", "It's Only the Himalayas").model_copy(update={
        "url": "http://demo.test/catalogue/category/books/travel_2/index.html",
        "elements": [
            make_obs("Travel", "It's Only the Himalayas").elements[0].model_copy(
                update={"role": "link", "href": "http://demo.test/catalogue/category/books/travel_2/index.html"}
            ),
            make_obs("Travel", "It's Only the Himalayas").elements[1].model_copy(
                update={"href": "/catalogue/its-only-the-himalayas_981/index.html"}
            ),
        ],
    })
    agent, browser, _, _ = build(
        tmp_path,
        [CLICK_1, CLICK_2, DONE],
        FakeBrowser([home, travel]),
    )
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive"
    assert browser.performed == [("click", 1, None), ("click", 2, None)]
    # Assert against the actionable element list, not prior-action history.
    prompt = agent._llm.prompts[1]
    interactive = prompt.split("Interactive elements:\n", 1)[1].split("Visible page text", 1)[0]
    assert '"Travel"' not in interactive
    assert '"It\'s Only the Himalayas"' in interactive


async def test_repeated_action_replans_are_bounded(tmp_path):
    agent, browser, _, _ = build(tmp_path, [CLICK_1] * 6)
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and "duplicate actions" in outcome.summary
    assert browser.performed == [("click", 1, None)]


async def test_step_limit(tmp_path):
    agent, browser, _, _ = build(tmp_path, [CLICK_1, CLICK_2, CLICK_1])
    outcome = await run(agent, browser, max_steps=2)
    assert outcome.status == "inconclusive" and "Step limit" in outcome.summary
    assert outcome.reason_code == "budget_exhausted"


async def test_secrets_never_reach_storage_or_prompts(tmp_path):
    type_pw = reply(action="type", element_ref=1, value="{{password}}")
    agent, browser, rec, _ = build(tmp_path, [type_pw, DONE])
    await run(agent, browser, credentials={"password": "s3cret"})
    assert browser.performed[0][2] == "s3cret" and rec.steps[0].value_display == "{{password}}"
    everything = json.dumps(rec.events) + "".join(s.model_dump_json() for s in rec.steps) + "".join(agent._llm.prompts)
    assert "s3cret" not in everything


async def test_state_can_be_checkpointed(tmp_path):
    """Passing a real checkpointer proves the graph state is plain, savable data."""
    from langgraph.checkpoint.memory import MemorySaver

    agent, browser, _, _ = build(tmp_path, [CLICK_1, DONE], checkpointer=MemorySaver())
    assert (await run(agent, browser)).status == "inconclusive"


async def wait_for_pending(gate, run_id="run1"):
    for _ in range(100):
        if gate.pending(run_id):
            return gate.pending(run_id)
        await asyncio.sleep(0.05)
    raise AssertionError("agent never asked for approval")


async def test_risky_click_waits_for_approval_and_continues_when_approved(tmp_path):
    gate = ApprovalGate()
    agent, browser, _rec, statuses = build(
        tmp_path, [CLICK_1, DONE], FakeBrowser([make_obs("Place order")]), gate, require_approval=True
    )
    task = asyncio.create_task(run(agent, browser))
    info = await wait_for_pending(gate)
    assert info["element_label"] == "Place order" and browser.performed == []  # nothing clicked yet
    gate.resolve("run1", True)
    outcome = await task
    assert outcome.status == "inconclusive" and browser.performed == [("click", 1, None)]
    assert statuses == ["needs_approval", "running"]


async def test_rejected_action_stops_the_run_without_clicking(tmp_path):
    gate = ApprovalGate()
    agent, browser, _, _ = build(
        tmp_path, [CLICK_1, DONE], FakeBrowser([make_obs("Place order")]), gate, require_approval=True
    )
    task = asyncio.create_task(run(agent, browser))
    await wait_for_pending(gate)
    gate.resolve("run1", False)
    outcome = await task
    assert outcome.status == "inconclusive" and "rejected" in outcome.summary and browser.performed == []
    assert outcome.reason_code == "approval_rejected"


async def test_safe_clicks_do_not_need_approval(tmp_path):
    agent, browser, _, statuses = build(
        tmp_path, [CLICK_1, DONE], FakeBrowser([make_obs("Add to cart")]), require_approval=True
    )
    assert (await run(agent, browser)).status == "inconclusive" and statuses == []


FORM = ("Email", "Password", "Sign up")


async def test_browser_run_reobserves_after_each_action(tmp_path):
    agent, browser, rec, _ = build(
        tmp_path,
        [TYPE_1, TYPE_2, CLICK_3, DONE],
        FakeBrowser([make_obs(*FORM)]),
        max_actions_per_call=4,
    )
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and outcome.steps == 4
    assert [p[0] for p in browser.performed] == ["type", "type", "click"]
    # Each action is planned from a fresh observation; done is a separate decision.
    assert len(agent._llm.prompts) == 4
    assert [s.index for s in rec.steps] == [1, 2, 3, 4]


async def test_a_failed_action_is_reobserved_before_the_next_action(tmp_path):
    browser = FakeBrowser([make_obs(*FORM)], fail_times=1)
    agent, browser, rec, _ = build(
        tmp_path, [TYPE_1, CLICK_3, DONE], browser, max_actions_per_call=4
    )
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and browser.performed == [("click", 3, None)]
    assert [s.status for s in rec.steps] == ["failed", "ok", "inconclusive"]


async def test_each_action_respects_the_step_limit(tmp_path):
    agent, browser, _, _ = build(
        tmp_path, [TYPE_1, TYPE_2], FakeBrowser([make_obs(*FORM)]), max_actions_per_call=4
    )
    outcome = await run(agent, browser, max_steps=2)
    assert len(browser.performed) == 2 and "Step limit" in outcome.summary


async def test_verified_evidence_is_stored_on_the_done_step(tmp_path):
    browser = FakeBrowser(page_texts=["Create your account", "Thanks! Order confirmed."])
    agent, browser, rec, _ = build(tmp_path, [CLICK_1, DONE_WITH_EVIDENCE], browser)
    outcome = await run(agent, browser)
    assert outcome.status == "inconclusive" and rec.steps[-1].evidence == "Order confirmed"


async def test_enter_submit_for_publication_goal_waits_for_approval(tmp_path):
    gate = ApprovalGate()
    enter = reply(action="press_key", value="Enter", reasoning="Submit the prepared post")
    agent, browser, _rec, statuses = build(
        tmp_path, [enter, DONE], FakeBrowser([make_obs("Post")]), gate, require_approval=True
    )
    task = asyncio.create_task(agent.run(
        browser=browser,
        start_url="http://demo.test/",
        goal="Publish a LinkedIn post",
        credentials={},
        max_steps=10,
    ))
    info = await wait_for_pending(gate)
    assert info["action"] == "press_key"
    assert browser.performed == []
    gate.resolve("run1", False)
    outcome = await task
    assert outcome.status == "inconclusive"
    assert outcome.reason_code == "approval_rejected"
    assert browser.performed == []
    assert statuses == ["needs_approval", "running"]



async def test_first_book_navigation_is_replaced_by_clicking_first_observed_product_link(tmp_path):
    listing = make_obs("Travel", "It's Only the Himalayas", "The First Book")
    listing = listing.model_copy(update={
        "url": "http://demo.test/catalogue/category/books/travel_2/index.html",
        "elements": [
            listing.elements[0].model_copy(update={"role": "link", "href": "/catalogue/its-only-the-himalayas_981/index.html"}),
            listing.elements[1].model_copy(update={"role": "link", "href": "/catalogue/another-book_982/index.html"}),
        ],
    })
    navigate_direct = reply(
        action="navigate",
        value="http://demo.test/catalogue/its-only-the-himalayas_981/index.html",
        reasoning="Open the first book",
    )
    agent, browser, _, _ = build(
        tmp_path,
        [navigate_direct, DONE],
        FakeBrowser([listing]),
    )
    outcome = await agent.run(
        browser=browser,
        start_url="http://demo.test/catalogue/category/books/travel_2/index.html",
        goal="Open the Travel category, select the first book, and report its title, price, availability, stock status, and product URL.",
        credentials={},
        max_steps=10,
    )
    assert browser.performed[0] == ("click", 1, None)
    assert outcome.status == "inconclusive"  # no independent product-page verifier evidence was supplied


def test_common_model_keyboard_aliases_are_normalized():
    assert normalize_playwright_key("Page_Down") == "PageDown"
    assert normalize_playwright_key("Page_Up") == "PageUp"
    assert normalize_playwright_key("Arrow_Down") == "ArrowDown"
    assert normalize_playwright_key("Enter") == "Enter"



async def test_first_book_retrieval_completes_end_to_end_with_page_grounded_report(tmp_path):
    """Exercise the real graph from category listing through verified product completion."""
    listing_url = "http://demo.test/catalogue/category/books/travel_2/index.html"
    product_url = "http://demo.test/catalogue/first-book_1/index.html"
    product_title = "A Deterministic Test Book"
    product_price = "£45.17"
    stock_status = "In stock (19 available)"
    final_page_text = (
        f"{product_title}\n"
        f"Price: {product_price}\n"
        f"Availability: {stock_status}\n"
    )

    listing = make_obs("First product", "Second product").model_copy(update={
        "url": listing_url,
        "elements": [
            make_obs("First product").elements[0].model_copy(
                update={"role": "link", "href": "/catalogue/first-book_1/index.html"}
            ),
            make_obs("Second product").elements[0].model_copy(
                update={"ref": 2, "role": "link", "href": "/catalogue/second-book_2/index.html"}
            ),
        ],
    })
    product_page = make_obs(product_title).model_copy(update={
        "url": product_url,
        "title": product_title,
    })

    class ProductFlowBrowser(FakeBrowser):
        def __init__(self):
            super().__init__(
                observations=[listing, product_page],
                page_texts=["Books to Scrape", final_page_text],
            )
            self._current_url = "http://demo.test/"

        @property
        def url(self):
            return self._current_url

        async def open(self, url):
            self._current_url = url
            await super().open(url)

        async def observe(self, max_elements):
            observation = await super().observe(max_elements)
            self._current_url = observation.url
            return observation

    report = (
        f"Title: {product_title}\n"
        f"Price: {product_price}\n"
        f"Availability and stock status: {stock_status}\n"
        f"Product URL: {product_url}"
    )
    navigate_to_first_book = reply(
        action="navigate",
        value=product_url,
        reasoning="Open the first product in the Travel category.",
    )
    done_with_report = reply(action="done", summary=report)
    browser = ProductFlowBrowser()
    agent, browser, recorder, _ = build(
        tmp_path,
        [navigate_to_first_book, done_with_report],
        browser,
    )

    outcome = await agent.run(
        browser=browser,
        start_url="http://demo.test/",
        goal=(
            "Open the Travel category, select the first book, and report its title, "
            "price, availability, stock status, and product URL."
        ),
        credentials={},
        max_steps=10,
    )

    assert browser.performed == [("click", 1, None)]
    assert browser.url == product_url
    assert outcome.status == "passed"
    assert outcome.steps == 2
    assert recorder.steps[-1].evidence == product_title
    assert all(value in outcome.summary for value in (
        product_title, product_price, stock_status, product_url
    ))


async def test_requested_category_is_enforced_before_first_product_selection(tmp_path):
    """A wrong model-selected category must not derail an ordered retrieval goal."""
    home = make_obs("Travel", "Thriller").model_copy(update={
        "url": "http://demo.test/",
        "elements": [
            make_obs("Travel").elements[0].model_copy(
                update={"role": "link", "href": "/catalogue/category/books/travel_2/index.html"}
            ),
            make_obs("Thriller").elements[0].model_copy(
                update={"ref": 2, "role": "link", "href": "/catalogue/category/books/thriller_37/index.html"}
            ),
        ],
    })
    travel = make_obs("Travel", "Thriller", "First book").model_copy(update={
        "url": "http://demo.test/catalogue/category/books/travel_2/index.html",
        "elements": [
            make_obs("Travel").elements[0].model_copy(
                update={"role": "link", "href": "/catalogue/category/books/travel_2/index.html"}
            ),
            make_obs("Thriller").elements[0].model_copy(
                update={"ref": 2, "role": "link", "href": "/catalogue/category/books/thriller_37/index.html"}
            ),
            make_obs("First book").elements[0].model_copy(
                update={"ref": 3, "role": "link", "href": "/catalogue/first-book_1/index.html"}
            ),
        ],
    })
    product = make_obs("Product details").model_copy(update={
        "url": "http://demo.test/catalogue/first-book_1/index.html",
        # Real product pages retain the category navigation menu. Once the first
        # product is selected, dispatch must not send the browser back to Travel.
        "elements": [
            make_obs("Travel").elements[0].model_copy(update={
                "role": "link",
                "href": "/catalogue/category/books/travel_2/index.html",
            })
        ],
    })
    # Category navigation and first-product selection are deterministic; Gemini is
    # called only after the product page is open.
    agent, browser, _, _ = build(
        tmp_path,
        [DONE],
        FakeBrowser([home, travel, product]),
    )
    outcome = await agent.run(
        browser=browser,
        start_url="http://demo.test/",
        goal="Open the Travel category and select the first book.",
        credentials={},
        max_steps=10,
    )
    assert browser.performed == [("click", 1, None), ("click", 3, None)]
    assert len(agent._llm.prompts) == 1
    assert outcome.status == "inconclusive"

async def test_dispatch_product_override_marks_category_selection_complete(tmp_path):
    """A dispatcher-forced first-product click must not trigger category navigation again."""
    listing_url = "http://demo.test/catalogue/category/books/travel_2/index.html"
    product_url = "http://demo.test/catalogue/first-book_1/index.html"
    listing = make_obs("First book").model_copy(update={
        "url": listing_url,
        "elements": [
            make_obs("First book").elements[0].model_copy(update={
                "role": "link",
                "href": "/catalogue/first-book_1/index.html",
            })
        ],
    })
    product = make_obs("Travel").model_copy(update={
        "url": product_url,
        "elements": [
            make_obs("Travel").elements[0].model_copy(update={
                "role": "link",
                "href": "/catalogue/category/books/travel_2/index.html",
            })
        ],
    })
    navigate = reply(
        action="navigate",
        value=product_url,
        reasoning="Open the first book in the current category.",
    )
    agent, browser, _, _ = build(
        tmp_path,
        [navigate, DONE],
        FakeBrowser([listing, product]),
    )
    outcome = await agent.run(
        browser=browser,
        start_url=listing_url,
        goal="Open the Travel category and select the first book.",
        credentials={},
        max_steps=6,
    )
    assert browser.performed == [("click", 1, None)]
    assert outcome.status == "inconclusive"


async def test_redundant_navigation_to_current_url_is_skipped_for_non_category_goal(tmp_path):
    """A generic task must not reload its current page when the model repeats its URL."""
    observation = make_obs("Dashboard ready").model_copy(update={"url": "http://demo.test/"})
    repeated_navigation = reply(
        action="navigate",
        value="http://demo.test/",
        reasoning="Open the dashboard.",
    )
    agent, browser, recorder, _ = build(
        tmp_path,
        [repeated_navigation, DONE],
        FakeBrowser([observation]),
    )

    outcome = await agent.run(
        browser=browser,
        start_url="http://demo.test/",
        goal="Verify that the dashboard is ready.",
        credentials={},
        max_steps=5,
    )

    assert outcome.status == "inconclusive"
    assert browser.performed == []
    assert len(recorder.steps) == 1
    assert "Skipped a redundant navigation" in agent._llm.prompts[1]


async def test_repeated_redundant_navigation_stops_after_bounded_replans(tmp_path):
    repeated_navigation = reply(
        action="navigate",
        value="http://demo.test/",
        reasoning="Navigate to the page that is already open.",
    )
    agent, browser, recorder, _ = build(
        tmp_path,
        [repeated_navigation] * 4,
        FakeBrowser([make_obs("Dashboard")]),
    )

    outcome = await run(agent, browser, max_steps=10)

    assert outcome.status == "inconclusive"
    assert outcome.reason_code == "budget_exhausted"
    assert "repeated attempts to navigate" in outcome.summary.lower()
    assert browser.performed == []
    assert recorder.steps == []
    assert len(agent._llm.prompts) == 3


async def test_unknown_action_outcome_is_terminal_and_never_replanned(tmp_path):
    from app.browser.base import ActionOutcomeUnknown

    class UnknownBrowser(FakeBrowser):
        async def perform(self, action, element, value):
            self.performed.append((action.action, action.element_ref, value))
            raise ActionOutcomeUnknown("Action may have been applied; stopped without retrying.")

    agent, browser, recorder, _ = build(tmp_path, [CLICK_1, CLICK_1, DONE], UnknownBrowser())
    outcome = await run(agent, browser)

    assert outcome.status == "inconclusive"
    assert outcome.reason_code == "ACTION_OUTCOME_UNKNOWN"
    assert len(agent._llm.prompts) == 1
    assert len(browser.performed) == 1
    assert recorder.steps[-1].status == "inconclusive"


async def test_login_wall_pauses_and_resumes_with_transient_credentials(tmp_path):
    from app.models.agent import PageElement

    login = make_obs().model_copy(update={
        "title": "Sign in",
        "visible_text": "Sign in to your account",
        "elements": [
            PageElement(
                ref=1, role="input", input_type="password",
                accessible_name="Password", placeholder="Password",
            )
        ],
    })
    gate = ApprovalGate()
    agent, browser, recorder, statuses = build(
        tmp_path,
        [reply(action="type", element_ref=1, value="{{password}}"), DONE],
        browser=FakeBrowser([login], page_texts=["Sign in", "Fake page text"]),
        gate=gate,
        approval_timeout_seconds=5,
    )
    task = asyncio.create_task(agent.run(
        browser=browser, start_url="http://demo.test/login",
        goal="Sign in and verify the account page", credentials={}, max_steps=5,
    ))
    for _ in range(100):
        if gate.credentials_pending("run1") is not None:
            break
        await asyncio.sleep(0.01)
    assert gate.credentials_pending("run1") is not None
    assert "needs_credentials" in statuses
    assert any(name == "access_required" for name, _ in recorder.events)
    assert gate.resolve_credentials("run1", {"password": "never-store-this"}) is True
    outcome = await task
    assert "running" in statuses
    assert browser.performed[0] == ("type", 1, "never-store-this")
    assert outcome.status in {"passed", "inconclusive"}
    assert all("never-store-this" not in str(data) for _, data in recorder.events)


async def test_successful_step_screenshot_captures_the_post_action_page(tmp_path):
    class ChangingScreenshotBrowser(FakeBrowser):
        async def screenshot(self):
            return f"page-state-{len(self.performed)}".encode()

    browser = ChangingScreenshotBrowser([make_obs("Continue")])
    agent, browser, recorder, _ = build(tmp_path, [CLICK_1, DONE], browser)

    await run(agent, browser)

    step_one_images = [png for index, png in recorder.screenshots if index == 1]
    assert step_one_images[0] == b"page-state-0"
    assert step_one_images[-1] == b"page-state-1"
    assert recorder.steps[0].screenshot_url == "/shot/1"
    assert recorder.steps[0].url == browser.url

async def test_graph_step_persists_browser_action_verification(tmp_path):
    class VerifiedFakeBrowser(FakeBrowser):
        async def perform(self, action, element, value):
            result = await super().perform(action, element, value)
            result.verified = True
            result.verification = "Control state matches the requested value."
            return result

    browser = VerifiedFakeBrowser([make_obs("Email", "Password", "Sign up")])
    agent, browser, recorder, _ = build(tmp_path, [TYPE_1, DONE], browser)

    await run(agent, browser)

    assert recorder.steps[0].action_verified is True
    assert recorder.steps[0].verification_summary == "Control state matches the requested value."


async def test_read_only_page_title_and_heading_goal_uses_navigation_verifier(tmp_path):
    """A read-only page assertion must reach navigation verification, not the form-inventory branch."""
    goal = (
        'Verify that the Playwright documentation page loads successfully, '
        'that the page title is exactly "Writing tests | Playwright", '
        'and that the main page heading is exactly "Writing tests". '
        'Report whether all checks pass.'
    )
    page_text = "Writing tests"
    observation = make_obs("Writing tests").model_copy(update={
        "url": "http://demo.test/docs/writing-tests",
        "title": "Writing tests | Playwright",
        "visible_text": page_text,
        "structures": [{"kind": "heading", "text": "Writing tests", "label": ""}],
    })

    class DocumentationBrowser(FakeBrowser):
        @property
        def url(self):
            return "http://demo.test/docs/writing-tests"

        async def page_title(self):
            return "Writing tests | Playwright"

    browser = DocumentationBrowser([observation], page_texts=["Home", page_text])
    agent, browser, recorder, _ = build(
        tmp_path,
        [reply(action="done", summary="All checks pass.", evidence="Writing tests")],
        browser,
    )
    outcome = await agent.run(
        browser=browser,
        start_url="http://demo.test/docs/writing-tests",
        goal=goal,
        credentials={},
        max_steps=3,
    )

    assert outcome.status == "passed", outcome.summary
    assert outcome.reason_code is None
    assert "INCONCLUSIVE" not in outcome.summary
    assert "Writing tests | Playwright" in recorder.steps[-1].evidence
    assert "Writing tests" in recorder.steps[-1].evidence
