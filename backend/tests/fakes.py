"""Test doubles: a scripted browser and runtime so no Chromium or API key is needed."""

import json
from contextlib import asynccontextmanager

from app.browser.base import ActionError, ActionResult
from app.models.agent import AgentAction, Observation, PageElement, StepRecord


def make_obs(*labels: str) -> Observation:
    elements = [
        PageElement(ref=i, role="button", text=label, locators=[f"#el{i}", f"text={label}"])
        for i, label in enumerate(labels, start=1)
    ]
    return Observation(url="http://demo.test/", title="Demo", elements=elements)


class FakeBrowser:
    def __init__(
        self, observations: list[Observation] | None = None, fail_times: int = 0, page_texts: list[str] | None = None
    ) -> None:
        self._page_texts = page_texts or ["Initial page", "Fake page text"]
        self._observations = observations or [make_obs("Sign up", "Checkout")]
        self.fail_times = fail_times
        self.performed: list[tuple] = []
        self.opened: list[str] = []

    @property
    def url(self) -> str:
        return "http://demo.test/"

    async def open(self, url: str) -> None:
        self.opened.append(url)

    async def observe(self, max_elements: int) -> Observation:
        if len(self._observations) > 1:
            return self._observations.pop(0)
        return self._observations[0]

    async def screenshot(self) -> bytes:
        return b"\x89PNG-fake"

    async def page_text(self, limit: int = 3000) -> str:
        if len(self._page_texts) > 1:  # first call = the start page, next = the page when the agent finishes
            return self._page_texts.pop(0)
        return self._page_texts[0]

    async def perform(self, action: AgentAction, element: PageElement | None, value: str | None) -> ActionResult:
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ActionError("element not found")
        self.performed.append((action.action, action.element_ref, value))
        return ActionResult(locator_used="#fake", fallback_used=False)


class FakeRuntime:
    def __init__(self, browser: FakeBrowser) -> None:
        self._browser = browser

    async def start(self) -> None: ...
    async def close(self) -> None: ...

    @asynccontextmanager
    async def new_session(self):
        yield self._browser


class MemoryRecorder:
    """Keeps everything the agent reports, so tests can assert on it."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []
        self.steps: list[StepRecord] = []
        self.screenshots: list[tuple[int, bytes]] = []

    async def event(self, type_: str, data: dict) -> None:
        self.events.append((type_, data))

    async def step(self, step: StepRecord) -> None:
        self.steps.append(step)

    async def screenshot(self, index: int, png: bytes) -> str:
        self.screenshots.append((index, png))
        return f"/shot/{index}"


def reply(**fields) -> str:
    """Build an LLM reply string from fields."""
    fields.setdefault("reasoning", "because")
    return json.dumps(fields)


def plan_reply(*actions: str) -> str:
    """An LLM reply that carries several actions (each argument is a reply() string)."""
    return json.dumps({"actions": [json.loads(a) for a in actions]})


TYPE_1 = reply(action="type", element_ref=1, value="a@b.com")
TYPE_2 = reply(action="type", element_ref=2, value="hunter2")
CLICK_3 = reply(action="click", element_ref=3)
CLICK_1 = reply(action="click", element_ref=1)
CLICK_2 = reply(action="click", element_ref=2)
DONE_WITH_EVIDENCE = reply(action="done", summary="Goal achieved", evidence="Order confirmed")
DONE = reply(action="done", summary="Goal achieved", evidence="Fake page text")
BUG = reply(action="report_bug", bug_title="Cart broken", expected="item in cart", actual="HTTP 500")
