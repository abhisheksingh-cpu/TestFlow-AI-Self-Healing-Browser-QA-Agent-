"""Regression tests: category enforcement must end once a product detail page is open.

Site model: books.toscrape.com (home, Books category, Travel category, a product page that still
carries a Travel link in its sidebar/breadcrumb). The model ("Gemini") is scripted; the browser is a fake.
"""

import asyncio
from contextlib import contextmanager
from types import SimpleNamespace
from urllib.parse import urljoin

import pytest

from app.agent import graph as graph_mod
from app.agent.graph import GraphAgent
from app.models.agent import AgentAction, Observation, PageElement

BASE = "http://books.toscrape.com"
HOME = f"{BASE}/index.html"
BOOKS = f"{BASE}/catalogue/category/books_1/index.html"
TRAVEL = f"{BASE}/catalogue/category/books/travel_2/index.html"
SCIENCE = f"{BASE}/catalogue/category/books/science_22/index.html"
PRODUCT = f"{BASE}/catalogue/its-only-the-himalayas_981/index.html"
SECOND = f"{BASE}/catalogue/full-moon-over-noahs-ark_811/index.html"
GOAL = (
    "Open the Travel category. Select the first book listed and open its product detail page. "
    "Report its exact title, price, availability and stock status, and product URL."
)
SUMMARY = (
    "Title: It's Only the Himalayas\n"
    "Price: £45.17\n"
    "Availability: In stock (19 available)\n"
    "Product URL: " + PRODUCT
)
PRODUCT_TEXT = "It's Only the Himalayas £45.17 In stock (19 available)"


def _page(url: str, *, products_visible: bool = True):
    """(role, text, href) entries of each fake page, in DOM order."""
    if url == HOME:
        return [
            ("link", "Books", "catalogue/category/books_1/index.html"),
            ("link", "Travel", "catalogue/category/books/travel_2/index.html"),
            ("link", "A Light in the Attic", "catalogue/a-light-in-the-attic_1000/index.html"),
        ]
    if url == BOOKS:
        return [
            ("link", "Home", "../../index.html"),
            ("link", "Books", "index.html"),
            ("link", "Travel", "../books/travel_2/index.html"),
            ("link", "A Light in the Attic", "../a-light-in-the-attic_1000/index.html"),
        ]
    if url == TRAVEL:
        links = [
            ("link", "Home", "../../../../index.html"),
            ("link", "Books", "../../books_1/index.html"),
            ("link", "Travel", "index.html"),  # the page's own menu link
        ]
        if products_visible:
            links += [
                ("link", "", "../../../its-only-the-himalayas_981/index.html"),  # image link, first book
                ("link", "It's Only the Himalayas", "../../../its-only-the-himalayas_981/index.html"),
                ("link", "Full Moon over Noah's Ark", "../../../full-moon-over-noahs-ark_811/index.html"),
            ]
        return links
    if url == SCIENCE:
        return [
            ("link", "Home", "../../../../index.html"),
            ("link", "Science", "index.html"),
            ("link", "Immunity", "../../immunity_900/index.html"),
        ]
    if url == PRODUCT:
        return [
            ("link", "Home", "../index.html"),
            ("link", "Books", "../category/books_1/index.html"),
            ("link", "Travel", "../category/books/travel_2/index.html"),  # retained menu link
        ]
    raise AssertionError(f"unexpected url {url}")


class FakeBrowser:
    def __init__(self, start: str, *, products_visible: bool = True, science_late: bool = False):
        self.url = start
        self.products_visible = products_visible
        self.science_late = science_late
        self.observe_limits: list[int] = []
        self.performed: list[tuple[str, str, str | None]] = []  # (action, label, resulting url)
        self.title = ""

    @property
    def text(self):
        if self.url == PRODUCT:
            return PRODUCT_TEXT
        if self.url == SCIENCE:
            return "Science category books"
        return ""

    async def open(self, url):
        self.url = url

    async def observe(self, max_elements):
        self.observe_limits.append(max_elements)
        entries = _page(self.url, products_visible=self.products_visible)
        if self.science_late and self.url == HOME:
            entries.extend(
                ("link", f"Unrelated product {index}", f"catalogue/unrelated-{index}_1/index.html")
                for index in range(70)
            )
            entries.append(("link", "Science", "catalogue/category/books/science_22/index.html"))
        entries = entries[:max_elements]
        elements = [PageElement(ref=i + 1, role=r, text=t, href=h) for i, (r, t, h) in enumerate(entries)]
        return Observation(url=self.url, title="", elements=elements)

    async def screenshot(self):
        return b""

    async def perform(self, action, element, value):
        if action.action == "click":
            self.url = urljoin(self.url, element.href)
            label = element.text or element.href
        elif action.action == "navigate":
            self.url = urljoin(self.url, value)
            label = value
        else:
            raise AssertionError(f"unexpected action {action.action}")
        self.performed.append((action.action, label, self.url))
        return SimpleNamespace(fallback_used=False, locator_used="fake")

    @property
    def visited(self):
        return [url for _, _, url in self.performed]


class FakeRecorder:
    async def screenshot(self, index, png):
        return f"shot://{index}"

    async def event(self, kind, data):
        pass

    async def step(self, step):
        pass


class FakeTracer:
    @contextmanager
    def span(self, name, metadata=None):
        yield

    @contextmanager
    def generation(self, name, **kwargs):
        yield SimpleNamespace(update=lambda **kw: None)


def _settings():
    return SimpleNamespace(
        max_actions_per_call=1, max_elements=50, use_vision=False, active_model="fake", llm_provider="fake",
        llm_cache_ttl_seconds=0, llm_timeout_seconds=1, require_approval=False, risky_word_list=[],
        max_heal_attempts=2, allowed_domain_set=set(), allow_private_urls=False,
        llm_cost_per_1m_input=0.0, llm_cost_per_1m_output=0.0,
    )


def done():
    return AgentAction(action="done", summary=SUMMARY, evidence=PRODUCT_TEXT, reasoning="Report the product.")


def click(obs, text):
    el = next(e for e in obs.elements if e.text == text)
    return AgentAction(action="click", element_ref=el.ref, target_label=text, reasoning="model click")


def navigate(url):
    return AgentAction(action="navigate", value=url, reasoning="model navigate")


def run_agent(monkeypatch, policy, *, start=HOME, products_visible=True, max_steps=12, goal=GOAL, science_late=False, browser=None):
    """Run the real graph. `policy(observation, calls)` is the scripted model; returns (outcome, browser, model_calls)."""
    calls: list[str] = []

    async def fake_get_next_plan(prompt, observation, llm, **kwargs):
        calls.append(observation.url)
        return SimpleNamespace(actions=[policy(observation, calls)])

    monkeypatch.setattr(graph_mod, "get_next_plan", fake_get_next_plan)
    monkeypatch.setattr(graph_mod, "build_prompt", lambda **kw: "")

    async def page_text(browser):
        return browser.text

    async def page_title(browser):
        return browser.title

    monkeypatch.setattr(graph_mod, "safe_page_text", page_text)
    monkeypatch.setattr(graph_mod, "safe_page_title", page_title)

    agent = GraphAgent(
        llm=None, cache=None, settings=_settings(), recorder=FakeRecorder(), run_id="t",
        gate=None, on_status=lambda s: asyncio.sleep(0), tracer=FakeTracer(),
    )
    browser = browser or FakeBrowser(start, products_visible=products_visible, science_late=science_late)
    outcome = asyncio.run(
        agent.run(browser=browser, start_url=start, goal=goal, credentials={}, max_steps=max_steps)
    )
    return outcome, browser, calls


# --- helpers ------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "url,expected",
    [
        (PRODUCT, True),
        (SECOND, True),
        (TRAVEL, False),
        (BOOKS, False),
        (HOME, False),
        (f"{BASE}/catalogue/page-2.html", False),
    ],
)
def test_is_product_detail_url(url, expected):
    assert graph_mod._is_product_detail_url(url) is expected


# --- deterministic path (products visible): the model is never asked ----------------------------
def test_deterministic_first_product_then_done(monkeypatch):
    def policy(obs, calls):
        assert obs.url == PRODUCT, f"model consulted on {obs.url}; deterministic steps must not ask it"
        return done()

    outcome, browser, calls = run_agent(monkeypatch, policy)
    assert browser.visited == [TRAVEL, PRODUCT]  # Travel, then the FIRST book (not the second)
    assert calls == [PRODUCT]
    assert outcome.status == "passed", outcome.summary


# --- the reported bug: model navigates directly to the product URL ------------------------------
def test_model_navigate_to_product_never_returns_to_travel(monkeypatch):
    """Travel listing offers no product link to the planner; the model navigates straight to the product."""

    def policy(obs, calls):
        if obs.url == TRAVEL:
            return navigate(PRODUCT)
        assert obs.url == PRODUCT
        return done()

    outcome, browser, calls = run_agent(monkeypatch, policy, products_visible=False)
    assert browser.visited == [TRAVEL, PRODUCT]  # no third navigation back to Travel
    assert outcome.status == "passed", outcome.summary
    assert "duplicate" not in outcome.summary.lower()


def test_full_reported_sequence_does_not_loop(monkeypatch):
    """Travel, (model wrongly clicks) Books, Travel, model navigate to product, then stop on the product page."""

    def policy(obs, calls):
        if obs.url == TRAVEL:
            return click(obs, "Books") if calls.count(TRAVEL) == 1 else navigate(PRODUCT)
        assert obs.url == PRODUCT, f"unexpected model call on {obs.url}"
        return done()

    outcome, browser, calls = run_agent(monkeypatch, policy, products_visible=False)
    assert browser.visited == [TRAVEL, BOOKS, TRAVEL, PRODUCT]
    assert browser.visited[-1] == PRODUCT  # the Travel link on the product page was never followed
    assert calls[-1] == PRODUCT
    assert outcome.status == "passed", outcome.summary


def test_product_page_travel_menu_link_is_not_followed(monkeypatch):
    """Even when the run starts on a product page, its retained Travel link must not trigger a forced click."""

    def policy(obs, calls):
        assert obs.url == PRODUCT
        return done()

    outcome, browser, calls = run_agent(monkeypatch, policy, start=PRODUCT)
    assert browser.performed == []
    assert outcome.status == "passed", outcome.summary


def test_model_navigates_to_product_from_home_is_respected(monkeypatch):
    """Home offers a Travel link, so decide() forces Travel first; afterwards a model navigate is final."""

    def policy(obs, calls):
        return navigate(PRODUCT) if obs.url == TRAVEL else done()

    outcome, browser, _ = run_agent(monkeypatch, policy, products_visible=False)
    assert browser.visited == [TRAVEL, PRODUCT]
    assert outcome.status == "passed", outcome.summary


def test_done_on_product_page_is_not_overwritten(monkeypatch):
    """A valid model `done` on a product page is executed as is (it is the last performed step)."""
    seen = {}

    def policy(obs, calls):
        action = done() if obs.url == PRODUCT else navigate(PRODUCT)
        seen[obs.url] = action.action
        return action

    outcome, browser, _ = run_agent(monkeypatch, policy, products_visible=False)
    assert seen[PRODUCT] == "done"
    assert browser.visited[-1] == PRODUCT
    assert outcome.status == "passed"

@pytest.mark.parametrize(
    "url,category,expected",
    [
        (TRAVEL, "Travel", True),
        (BOOKS, "Books", True),
        (TRAVEL, "Science", False),
        (PRODUCT, "Travel", False),
        (HOME, "Travel", False),
    ],
)
def test_requested_category_url_recognizes_current_category(url, category, expected):
    assert graph_mod._is_requested_category_url(url, category) is expected



def test_unresolved_category_fails_closed_without_model_selected_product(monkeypatch):
    goal = "Navigate to the Science category and inspect the books."

    def unexpected_model_call(obs, calls):
        pytest.fail("The model must not choose a product before the requested category is resolved.")

    outcome, browser, calls = run_agent(monkeypatch, unexpected_model_call, goal=goal)

    assert browser.observe_limits[0] >= 200
    assert browser.visited == []
    assert calls == []
    assert outcome.status == "inconclusive"
    assert outcome.reason_code == "missing_evidence"
    assert "could not find a link" in outcome.summary.lower()


def test_category_link_beyond_normal_dom_limit_is_found_before_product_links(monkeypatch):
    goal = "Navigate to the Science category and inspect the books."

    def policy(obs, calls):
        assert obs.url == SCIENCE
        return AgentAction(
            action="done",
            summary="The Science category is open.",
            evidence="Science category books",
            reasoning="The requested category is open.",
        )

    outcome, browser, calls = run_agent(
        monkeypatch, policy, goal=goal, science_late=True
    )

    assert browser.observe_limits[0] >= 200
    assert browser.visited == [SCIENCE]
    assert calls == [SCIENCE]
    assert outcome.status == "inconclusive", outcome.summary


@pytest.mark.parametrize(
    "url,category,expected",
    [
        ("https://webscraper.io/test-sites/e-commerce/static/computers/laptops", "Laptops", True),
        ("https://webscraper.io/test-sites/e-commerce/static/computers/tablets", "Laptops", False),
        ("https://books.toscrape.com/catalogue/category/books/science_22/index.html", "Science", True),
        ("https://books.toscrape.com/catalogue/category/books/travel_2/index.html", "Travel", True),
    ],
)
def test_category_url_matching_supports_terminal_slugs_without_category_segment(url, category, expected):
    assert graph_mod._is_requested_category_url(url, category) is expected


def test_category_link_with_nested_non_category_url_is_discovered(monkeypatch):
    home = "https://webscraper.io/test-sites/e-commerce/static"
    laptops = "https://webscraper.io/test-sites/e-commerce/static/computers/laptops"

    class LaptopCategoryBrowser(FakeBrowser):
        @property
        def text(self):
            # Completion verification reads the browser's final visible page text,
            # not Observation.visible_text. Keep the fake browser contract realistic.
            return "Computers / Laptops" if self.url == laptops else ""

        async def observe(self, max_elements):
            self.observe_limits.append(max_elements)
            if self.url == home:
                elements = [
                    PageElement(ref=1, role="link", text="Laptops", href="/test-sites/e-commerce/static/computers/laptops")
                ]
                return Observation(url=self.url, title="Static", elements=elements)
            return Observation(url=self.url, title="Computers / Laptops", visible_text="Computers / Laptops", elements=[])

    def policy(obs, calls):
        assert obs.url == laptops
        return AgentAction(
            action="done",
            summary="The Laptops category is open.",
            evidence="Computers / Laptops",
            reasoning="The exact requested category is open.",
        )

    browser = LaptopCategoryBrowser(home)
    outcome, browser, calls = run_agent(
        monkeypatch,
        policy,
        start=home,
        goal="Navigate to the Laptops category.",
        browser=browser,
    )

    assert browser.visited == [laptops]
    assert calls == [laptops]
    assert outcome.status == "inconclusive", outcome.summary


def test_price_comparison_selects_highest_price_and_preserves_first_tie():
    observation = Observation(
        url=SCIENCE,
        title="Science",
        elements=[
            PageElement(ref=1, role="link", text="Book A", href="/catalogue/a_1/index.html"),
            PageElement(ref=2, role="link", text="Book B", href="/catalogue/b_2/index.html"),
            PageElement(ref=3, role="link", text="Book C", href="/catalogue/c_3/index.html"),
        ],
        visible_text="Book A\n£40.00\nBook B\n£55.00\nBook C\n£55.00",
    )
    selected, facts = graph_mod._comparison_selection(
        observation, "Select the book with the highest displayed price."
    )
    assert selected.text == "Book B"
    assert facts["count"] == 3
    assert facts["winner_price"] == "£55.00"
    assert facts["records"][1]["position"] == 2


def test_price_comparison_fails_closed_when_listing_is_incomplete():
    observation = Observation(
        url=SCIENCE,
        title="Science",
        elements=[
            PageElement(ref=1, role="link", text="Book A", href="/catalogue/a_1/index.html"),
            PageElement(ref=2, role="link", text="Book B", href="/catalogue/b_2/index.html"),
        ],
        visible_text="Book A\n£40.00",
    )
    assert graph_mod._comparison_selection(
        observation, "Select the most expensive book."
    ) is None


def test_price_comparison_selects_lowest_price():
    observation = Observation(
        url=SCIENCE,
        title="Science",
        elements=[
            PageElement(ref=1, role="link", text="Book A", href="/catalogue/a_1/index.html"),
            PageElement(ref=2, role="link", text="Book B", href="/catalogue/b_2/index.html"),
        ],
        visible_text="Book A\n£40.00\nBook B\n£25.00",
    )
    selected, facts = graph_mod._comparison_selection(
        observation, "Choose the cheapest product."
    )
    assert selected.text == "Book B"
    assert facts["winner_price"] == "£25.00"


def test_graph_compares_full_listing_before_opening_price_winner(monkeypatch):
    selected_url = SECOND
    listing_url = SCIENCE
    listing_text = "Book A\n£40.00\nBook B\n£55.00\nBook C\n£55.00"
    report = (
        "Books inspected: 3\n"
        "Title: Book B\n"
        "Price: £55.00\n"
        "Availability and stock status: In stock (7 available)\n"
        f"Product URL: {selected_url}\n"
        "Comparison: Book B has the highest displayed price (£55.00). "
        "The tie was resolved by selecting the first book in page order."
    )

    class ComparisonBrowser(FakeBrowser):
        @property
        def text(self):
            return "Book B £55.00 In stock (7 available)" if self.url == selected_url else ""

        async def observe(self, max_elements):
            self.observe_limits.append(max_elements)
            if self.url == listing_url:
                elements = [
                    PageElement(ref=1, role="link", text="Book A", href=PRODUCT),
                    PageElement(ref=2, role="link", text="Book B", href=SECOND),
                    PageElement(ref=3, role="link", text="Book C", href="/catalogue/book-c_810/index.html"),
                ]
                return Observation(
                    url=self.url, title="Science", elements=elements, visible_text=listing_text
                )
            return Observation(url=self.url, title="Book B", elements=[], visible_text=self.text)

    def policy(obs, calls):
        assert obs.url == selected_url, "The model must not choose a product before deterministic comparison."
        return AgentAction(
            action="done", summary=report, evidence="Book B", reasoning="Report verified comparison."
        )

    outcome, browser, calls = run_agent(
        monkeypatch,
        policy,
        start=SCIENCE,
        goal=(
            "Navigate to the Science category. Inspect every book on the first page and identify "
            "the highest displayed price. Open the winner and report its title, price, availability "
            "and stock status, product URL, the number of books inspected, and the comparison."
        ),
        max_steps=8,
        browser=ComparisonBrowser(SCIENCE),
    )

    assert browser.visited == [selected_url]
    assert calls == [selected_url]
    assert outcome.status == "passed", outcome.summary
    assert "Books inspected: 3" in outcome.summary
    assert "Book B" in outcome.summary
