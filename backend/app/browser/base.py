"""What the agent needs from a browser. Real (Playwright) and fake (tests) both fit this shape."""

from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any, Protocol

from app.models.agent import AgentAction, Observation, PageElement


class ActionError(Exception):
    """An action could not be performed (element missing, covered, timeout, ...)."""


class ActionOutcomeUnknown(ActionError):
    """A side-effecting browser call may have been dispatched; never retry it."""


@dataclass
class ActionResult:
    locator_used: str | None
    fallback_used: bool  # True = first locator failed, a later one worked
    cache_hit: bool = False  # cached semantic locator was revalidated against this observation (Tier 1 healing)
    verified: bool | None = None  # deterministic postcondition check; None means not applicable
    verification: str | None = None  # safe summary; never contains entered values


class BrowserPort(Protocol):
    @property
    def page(self) -> Any: ...
    @property
    def url(self) -> str: ...
    async def open(self, url: str) -> None: ...
    async def observe(self, max_elements: int) -> Observation: ...
    async def screenshot(self) -> bytes | None: ...
    async def page_text(self, limit: int = 3000) -> str: ...
    async def page_title(self) -> str: ...
    async def page_rating_class(self) -> str | None: ...
    async def perform(self, action: AgentAction, element: PageElement | None, value: str | None) -> ActionResult: ...


class BrowserRuntime(Protocol):
    """Owns the browser process; hands out one isolated session per run."""

    async def start(self) -> None: ...
    async def close(self) -> None: ...
    def new_session(self) -> AbstractAsyncContextManager[BrowserPort]: ...
