"""Playwright implementation of the browser interface."""

import asyncio
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from playwright.async_api import Browser, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError

from app.browser.base import ActionError, ActionResult
from app.browser.dom import COVER_JS, EXTRACT_JS, parse_elements
from app.config import Settings
from app.models.agent import AgentAction, Observation, PageElement


def _first_line(exc: Exception) -> str:
    return str(exc).strip().splitlines()[0][:200] if str(exc).strip() else type(exc).__name__


class PlaywrightSession:
    """One isolated browser tab for one run."""

    def __init__(self, page: Page, settings: Settings) -> None:
        self._page = page
        self._settings = settings
        self._issues: deque[str] = deque(maxlen=10)  # console errors and failed requests
        page.on("console", self._on_console)
        page.on("pageerror", lambda exc: self._issues.append(f"Page error: {str(exc)[:150]}"))
        page.on("response", self._on_response)

    # --- soft signals: collected here, judged by the LLM ---
    def _on_console(self, msg) -> None:
        if msg.type == "error":
            self._issues.append(f"Console error: {msg.text[:150]}")

    def _on_response(self, response) -> None:
        if response.status >= 400 and not response.url.endswith("favicon.ico"):
            self._issues.append(f"HTTP {response.status} {response.request.method} {response.url[:120]}")

    @property
    def url(self) -> str:
        return self._page.url

    async def _settle(self) -> None:
        """Give the page a moment to finish loading after an action. Never fails the action."""
        try:
            await self._page.wait_for_load_state("networkidle", timeout=2000)
        except PlaywrightError:
            pass

    async def open(self, url: str) -> None:
        try:
            await self._page.goto(url, timeout=self._settings.page_timeout_ms, wait_until="domcontentloaded")
        except PlaywrightError as exc:
            raise ActionError(f"Could not open {url}: {_first_line(exc)}") from exc
        await self._settle()

    async def _evaluate_after_navigation(self, script: str, *args):
        """Retry DOM inspection when a navigation replaces the document mid-evaluation.

        This is a normal browser race (for example, pressing Enter submits a search).
        Wait for the new document to become available instead of turning it into a run error.
        """
        for attempt in range(3):
            try:
                return await self._page.evaluate(script, *args)
            except PlaywrightError as exc:
                message = str(exc).lower()
                if "execution context was destroyed" not in message and "most likely because of a navigation" not in message:
                    raise
                if attempt == 2:
                    raise ActionError("The page kept navigating while TestFlow was inspecting it. Retry the test.") from exc
                try:
                    await self._page.wait_for_load_state("domcontentloaded", timeout=self._settings.page_timeout_ms)
                except PlaywrightError:
                    # A second navigation may have started; pause briefly and inspect the newest document.
                    await asyncio.sleep(0.2)
        raise ActionError("The page kept navigating while TestFlow was inspecting it. Retry the test.")

    async def observe(self, max_elements: int) -> Observation:
        raw = await self._evaluate_after_navigation(EXTRACT_JS, max_elements)
        issues = list(self._issues)
        self._issues.clear()  # each issue is reported once
        return Observation(
            url=self._page.url,
            title=await self._page.title(),
            elements=parse_elements(raw),
            recent_issues=issues,
        )

    async def screenshot(self) -> bytes:
        return await self._page.screenshot(type="png")

    async def page_text(self, limit: int = 3000) -> str:
        """Visible text of the page. Used by the evaluation suite to check the final state."""
        return (await self._page.inner_text("body"))[:limit]

    async def page_title(self) -> str:
        """The current document title, used as an independent completion signal."""
        return await self._page.title()

    async def cursor_position(self, action: AgentAction, element: PageElement | None) -> dict | None:
        """Return the real target point in page-viewport pixels for the live preview."""
        try:
            if action.action in ("click", "type") and element:
                for selector in element.locators:
                    locator = self._page.locator(selector).first
                    if await locator.count() == 0 or not await locator.is_visible():
                        continue
                    await locator.scroll_into_view_if_needed()
                    box = await locator.bounding_box()
                    if box:
                        viewport = self._page.viewport_size or {"width": 1280, "height": 720}
                        return {
                            "x": round(box["x"] + box["width"] / 2, 1),
                            "y": round(box["y"] + box["height"] / 2, 1),
                            "viewport_width": viewport["width"],
                            "viewport_height": viewport["height"],
                            "kind": action.action,
                        }
            if action.action == "press_key":
                box = await self._page.evaluate("""() => {
                    const el = document.activeElement;
                    if (!el) return null;
                    const r = el.getBoundingClientRect();
                    return {x:r.x, y:r.y, width:r.width, height:r.height};
                }""")
                if box:
                    viewport = self._page.viewport_size or {"width": 1280, "height": 720}
                    return {
                        "x": round(box["x"] + box["width"] / 2, 1),
                        "y": round(box["y"] + box["height"] / 2, 1),
                        "viewport_width": viewport["width"],
                        "viewport_height": viewport["height"],
                        "kind": "press_key",
                    }
        except PlaywrightError:
            return None
        return None

    async def perform(self, action: AgentAction, element: PageElement | None, value: str | None) -> ActionResult:
        try:
            if action.action == "click" and element:
                result = await self._with_fallback(
                    element, lambda loc: loc.click(timeout=self._settings.action_timeout_ms)
                )
            elif action.action == "type" and element and value is not None:
                result = await self._with_fallback(element, lambda loc: self._type(loc, element, value))
            elif action.action == "press_key" and value:
                await self._page.keyboard.press(value)
                result = ActionResult(locator_used=None, fallback_used=False)
            elif action.action == "navigate" and value:
                await self._page.goto(value, timeout=self._settings.page_timeout_ms, wait_until="domcontentloaded")
                result = ActionResult(locator_used=None, fallback_used=False)
            else:
                raise ActionError(f"Cannot perform '{action.action}' with the given arguments")
        except PlaywrightError as exc:
            raise ActionError(_first_line(exc)) from exc
        await self._settle()
        return result

    async def _type(self, locator, element: PageElement, value: str) -> None:
        timeout = self._settings.action_timeout_ms
        if element.role == "select":
            await locator.select_option(label=value, timeout=timeout)
        else:
            await locator.fill(value, timeout=timeout)

    async def _covering_element(self, locator) -> str | None:
        """Name the element sitting on top of the target (a popup or overlay), or None."""
        try:
            return await locator.evaluate(COVER_JS, timeout=1000)
        except PlaywrightError:
            return None

    async def _with_fallback(self, element: PageElement, operation) -> ActionResult:
        """Tier 1 self-healing: try each locator of the element until one works."""
        errors: list[str] = []
        for index, selector in enumerate(element.locators):
            target = self._page.locator(selector)
            try:
                if await target.count() == 0:
                    errors.append(f"{selector}: not found")
                    continue
                await operation(target.first)
                return ActionResult(locator_used=selector, fallback_used=index > 0)
            except PlaywrightError as exc:
                message = _first_line(exc)
                covering = await self._covering_element(target.first)
                if covering or "intercepts pointer events" in str(exc):
                    # Another element (a popup/overlay) sits on top of the target. Other locators
                    # would hit the same cover, so stop and let the LLM decide what to do.
                    by = f" by {covering}" if covering else ""
                    raise ActionError(f"Element is covered{by}: {message}") from exc
                errors.append(f"{selector}: {message}")
        raise ActionError("All locators failed: " + " | ".join(errors))


class PlaywrightRuntime:
    """Starts Chromium once at app startup; each run gets its own isolated context."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None

    async def start(self) -> None:
        self._playwright = await async_playwright().start()
        try:
            self._browser = await self._playwright.chromium.launch(
                headless=self._settings.headless,
                channel=self._settings.browser_channel or None,  # None = bundled Chromium
                # inside containers Chromium cannot use its sandbox, and /dev/shm is tiny
                args=["--no-sandbox", "--disable-dev-shm-usage"] if self._settings.browser_no_sandbox else [],
            )
        except Exception:
            await self._playwright.stop()  # do not leave the Playwright driver process running
            raise

    async def close(self) -> None:
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()

    @asynccontextmanager
    async def new_session(self) -> AsyncIterator[PlaywrightSession]:
        assert self._browser is not None, "runtime.start() was not called"
        context = await self._browser.new_context(viewport={"width": 1280, "height": 720})
        try:
            page = await context.new_page()
            yield PlaywrightSession(page, self._settings)
        finally:
            await context.close()  # always release cookies, tabs and memory
