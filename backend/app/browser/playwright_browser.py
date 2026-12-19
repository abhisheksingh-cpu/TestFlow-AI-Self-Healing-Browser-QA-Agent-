"""Playwright implementation of the browser interface."""

import asyncio
import hashlib
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from collections import OrderedDict, deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from playwright.async_api import Browser, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError

from app.browser.base import ActionError, ActionOutcomeUnknown, ActionResult
from app.browser.dom import COVER_JS, EXTRACT_JS, STRUCTURE_JS, parse_elements
from app.config import Settings
from app.browser.egress_proxy import EgressProxy
from app.models.agent import AgentAction, Observation, PageElement
from app.observability import record_action_journal


def _click_navigation_changed(before_url: str, after_url: str) -> bool:
    """Return true only when a click is followed by a different, valid web URL."""
    if not before_url or not after_url or before_url == after_url:
        return False
    try:
        before = urlsplit(before_url)
        after = urlsplit(after_url)
    except ValueError:
        return False
    return (
        after.scheme in {"http", "https"}
        and bool(after.hostname)
        and (before.scheme, before.netloc, before.path, before.query, before.fragment)
        != (after.scheme, after.netloc, after.path, after.query, after.fragment)
    )


def normalize_playwright_key(value: str) -> str:
    """Normalize common model-generated key aliases to Playwright key names."""
    compact = value.strip().replace("_", "").replace("-", "").replace(" ", "").casefold()
    aliases = {
        "pagedown": "PageDown",
        "pageup": "PageUp",
        "arrowdown": "ArrowDown",
        "arrowup": "ArrowUp",
        "arrowleft": "ArrowLeft",
        "arrowright": "ArrowRight",
        "numpadenter": "NumpadEnter",
        "esc": "Escape",
        "del": "Delete",
        "backspace": "Backspace",
        "enter": "Enter",
        "tab": "Tab",
        "home": "Home",
        "end": "End",
        "space": " ",
    }
    return aliases.get(compact, value.strip())


def parse_scroll_command(value: str) -> tuple[str, int]:
    """Validate a bounded, site-independent page scroll command."""
    parts = value.strip().casefold().split(":", 1)
    direction = parts[0]
    if direction not in {"down", "up", "top", "bottom", "into_view"}:
        raise ActionError("Scroll value must be down, up, top, bottom, or a direction with pixels.")
    if direction in {"top", "bottom", "into_view"} and len(parts) == 1:
        return direction, 0
    if direction == "into_view":
        raise ActionError("into_view does not accept a pixel distance.")
    if direction in {"top", "bottom"}:
        raise ActionError("Pixel distances are only supported for up and down scrolling.")
    try:
        pixels = int(parts[1]) if len(parts) == 2 else 600
    except ValueError as exc:
        raise ActionError("Scroll distance must be an integer number of pixels.") from exc
    if not 100 <= pixels <= 2000:
        raise ActionError("Scroll distance must be between 100 and 2000 pixels.")
    return direction, pixels


def _first_line(exc: Exception) -> str:
    return str(exc).strip().splitlines()[0][:200] if str(exc).strip() else type(exc).__name__


class PlaywrightSession:
    """One isolated browser tab for one run."""

    def __init__(self, page: Page, settings: Settings) -> None:
        self._page = page
        self._settings = settings
        self.recording_bytes: bytes | None = None
        self._action_guard: Callable[[], Awaitable[None]] | None = None
        self._action_journal: tuple[Callable[..., Awaitable[str]], Callable[..., Awaitable[bool]]] | None = None
        self._action_step = 0
        self._halted_unknown = False
        self._issues: deque[str] = deque(maxlen=10)  # console errors and failed requests
        # Per-session cache only: entries are reused only when the current fresh
        # observation still exposes the exact locator for the same semantic target.
        self._intent_locator_cache: OrderedDict[tuple[str, ...], str] = OrderedDict()
        self._intent_locator_cache_limit = 128
        page.on("console", self._on_console)
        page.on("pageerror", lambda exc: self._issues.append(f"Page error: {str(exc)[:150]}"))
        page.on("response", self._on_response)
        page.on("requestfailed", self._on_request_failed)

    # --- soft signals: collected here, judged by the LLM ---
    @staticmethod
    def _diagnostic_origin(raw_url: str) -> str:
        """Keep the host for triage while dropping paths, credentials, queries and fragments."""
        try:
            parts = urlsplit(raw_url)
            if not parts.scheme or not parts.hostname:
                return "unknown origin"
            host = parts.hostname.lower()
            if ":" in host:
                host = f"[{host}]"
            if parts.port:
                host = f"{host}:{parts.port}"
            return f"{parts.scheme.lower()}://{host}"
        except ValueError:
            return "unknown origin"

    def _on_console(self, msg) -> None:
        if msg.type == "error":
            self._issues.append(f"Console error: {msg.text[:150]}")

    def _on_response(self, response) -> None:
        try:
            is_favicon = urlsplit(response.url).path.endswith("favicon.ico")
        except ValueError:
            is_favicon = False
        if response.status >= 400 and not is_favicon:
            origin = self._diagnostic_origin(response.url)
            resource_type = getattr(response.request, "resource_type", "unknown")
            self._issues.append(
                f"HTTP {response.status} {response.request.method} {origin} ({resource_type})"
            )

    def _on_request_failed(self, request) -> None:
        failure = getattr(request, "failure", None) or "request failed"
        # Playwright failure strings are normally net::ERR_*; reject arbitrary text
        # so an exception cannot smuggle a full URL or response payload into evidence.
        failure_code = failure if re.fullmatch(r"net::ERR_[A-Z0-9_]+", str(failure)) else "request failed"
        resource_type = getattr(request, "resource_type", "unknown")
        origin = self._diagnostic_origin(request.url)
        self._issues.append(
            f"Request failed {request.method} {origin} ({resource_type}): {failure_code}"
        )

    @property
    def page(self) -> Page:
        """Expose the isolated page to deterministic, non-agent browser subsystems."""
        return self._page

    def set_action_guard(self, guard: Callable[[], Awaitable[None]]) -> None:
        """Install a fresh authority check immediately before each browser operation."""
        self._action_guard = guard

    def set_action_journal(
        self,
        begin_intent: Callable[..., Awaitable[str]],
        finish_intent: Callable[..., Awaitable[bool]],
    ) -> None:
        """Attach durable journal callbacks for queued-v1 side-effecting actions."""
        self._action_journal = (begin_intent, finish_intent)

    def set_action_step(self, step_ordinal: int) -> None:
        """Bind the durable agent step ordinal before the next action."""
        self._action_step = step_ordinal

    async def abort(self) -> None:
        """Close this run's isolated context when its execution lease is lost."""
        try:
            await self._page.context.close()
        except PlaywrightError:
            pass

    async def _assert_action_authority(self) -> None:
        if self._action_guard is not None:
            await self._action_guard()

    @property
    def url(self) -> str:
        return self._page.url

    async def _settle(self) -> None:
        """Give the page a moment to finish loading after an action. Never fails the action."""
        try:
            await self._page.wait_for_load_state("networkidle", timeout=2000)
        except PlaywrightError:
            pass

    async def _reconcile_click_navigation(self, before_url: str) -> bool:
        """Confirm a click after a Playwright timeout only when the page actually navigated."""
        try:
            await self._page.wait_for_load_state(
                "domcontentloaded",
                timeout=min(self._settings.action_timeout_ms, 3000),
            )
        except PlaywrightError:
            # A navigation can replace the execution context before this wait resolves.
            pass
        try:
            after_url = self._page.url
        except PlaywrightError:
            return False
        return _click_navigation_changed(before_url, after_url)

    async def open(self, url: str) -> None:
        await self._assert_action_authority()
        # A top-level GET navigation is safe to retry once when a remote docs
        # host is transiently slow. Keep the retry bounded; never retry actions.
        last_error = None
        for attempt in range(2):
            try:
                # "commit" returns as soon as the response is committed. Some
                # documentation sites keep DOMContentLoaded pending behind slow
                # scripts, even though the document is already usable.
                await self._page.goto(
                    url, timeout=self._settings.page_timeout_ms, wait_until="commit"
                )
                last_error = None
                break
            except PlaywrightError as exc:
                last_error = exc
                message = str(exc).casefold()
                is_timeout = "timeout" in message or "timed out" in message
                if attempt == 0 and is_timeout:
                    continue
                raise ActionError(f"Could not open {url}: {_first_line(exc)}") from exc
        if last_error is not None:
            raise ActionError(f"Could not open {url}: {_first_line(last_error)}") from last_error
        # DOMContentLoaded is useful but not a prerequisite for observing a
        # committed page. Bound this wait so analytics/widgets cannot block the
        # agent from inspecting the document indefinitely.
        try:
            await self._page.wait_for_load_state(
                "domcontentloaded",
                timeout=min(self._settings.page_timeout_ms, 5000),
            )
        except PlaywrightError:
            pass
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
        """Observe the main document plus a bounded two-level iframe tree."""
        main_budget = max(1, int(max_elements * 0.6))
        raw = await self._evaluate_after_navigation(EXTRACT_JS, main_budget)
        structures = await self._evaluate_after_navigation(STRUCTURE_JS)
        frame_text: list[str] = []
        main_frame = self._page.main_frame
        observed_frames = 0
        max_frames = 6
        max_frame_depth = 2
        for frame in self._page.frames:
            if frame == main_frame or observed_frames >= max_frames:
                continue
            ancestry = []
            current = frame
            while current is not None and current != main_frame and len(ancestry) <= max_frame_depth:
                ancestry.append(current)
                current = current.parent_frame
            if current != main_frame or not ancestry or len(ancestry) > max_frame_depth:
                continue
            observed_frames += 1
            remaining = max_elements - len(raw)
            if remaining <= 0:
                break
            try:
                frame_path = []
                for child_frame in reversed(ancestry):
                    frame_element = await child_frame.frame_element()
                    if not await frame_element.is_visible():
                        raise ValueError("frame ancestor is not visible")
                    frame_meta = await frame_element.evaluate("el => ({ index: [...el.ownerDocument.querySelectorAll('iframe,frame')].indexOf(el), tag: el.tagName.toLowerCase() })")
                    if frame_meta["index"] < 0:
                        raise ValueError("frame element is detached")
                    frame_path.append(f"{frame_meta['tag']} >> nth={frame_meta['index']}")
                parsed_url = urlsplit(frame.url)
                safe_frame_url = f"{parsed_url.scheme}://{parsed_url.hostname or ''}"[:200]
                remaining_slots = max(1, max_frames - observed_frames + 1)
                frame_budget = max(1, remaining // remaining_slots)
                frame_elements = await frame.evaluate(EXTRACT_JS, frame_budget)
                for item in frame_elements:
                    item["framePath"] = frame_path
                    item["frameSelector"] = frame_path[0] if len(frame_path) == 1 else ""
                    item["frameUrl"] = safe_frame_url
                raw.extend(frame_elements[:remaining])
                if len(structures) < 80:
                    frame_structures = await frame.evaluate(STRUCTURE_JS)
                    for item in frame_structures[:80 - len(structures)]:
                        item["frame_url"] = safe_frame_url
                        item["frame_path"] = frame_path
                        structures.append(item)
                if len(frame_text) < max_frames:
                    text = await frame.locator("body").inner_text(timeout=1000)
                    if text.strip():
                        frame_text.append(f"[Embedded frame: {safe_frame_url}]\n{text[:900]}")
            except (PlaywrightError, KeyError, TypeError, ValueError):
                continue
        issues = list(self._issues)
        self._issues.clear()
        visible_text = await self.page_text(limit=6500)
        if frame_text:
            visible_text = (visible_text + "\n\n" + "\n\n".join(frame_text))[:6500]
        return Observation(
            url=self._page.url,
            title=await self._page.title(),
            elements=parse_elements(raw),
            visible_text=visible_text,
            recent_issues=issues,
            structures=structures[:80],
        )

    async def screenshot(self) -> bytes | None:
        """Capture optional visual evidence without blocking browser-agent progress.

        Playwright waits for document fonts before screenshots by default. A remote
        font can remain pending, so bound capture and continue with DOM evidence
        when a visual snapshot is unavailable.
        """
        masks = [self._page.locator("input"), self._page.locator("textarea"), self._page.locator("[contenteditable=true]")]
        try:
            return await self._page.screenshot(
                type="png", mask=masks, mask_color="#222222", timeout=5000
            )
        except PlaywrightError:
            return None

    async def page_text(self, limit: int = 3000) -> str:
        """Visible text of the page. Used by the evaluation suite to check the final state."""
        return (await self._page.inner_text("body"))[:limit]

    async def page_title(self) -> str:
        """The current document title, used as an independent completion signal."""
        return await self._page.title()

    async def page_rating_class(self) -> str | None:
        """Return the CSS class of the Books to Scrape rating element, if present."""
        return await self._page.locator(".product_main .star-rating").get_attribute("class")

    def _locator_for_element(self, element: PageElement, selector: str):
        """Resolve a selector in its observed document, including child frames."""
        frame_path = element.frame_path or ([element.frame_selector] if element.frame_selector else [])
        if not frame_path:
            return self._page.locator(selector)
        frame_locator = self._page.frame_locator(frame_path[0])
        for child_selector in frame_path[1:]:
            frame_locator = frame_locator.frame_locator(child_selector)
        return frame_locator.locator(selector)

    @staticmethod
    def _intent_locator_key(element: PageElement) -> tuple[str, ...]:
        """Build a non-sensitive semantic cache key; never include typed values."""
        normalize = lambda value: " ".join((value or "").split()).casefold()
        return (
            normalize(element.semantic_role or element.role),
            normalize(element.accessible_name or element.text),
            normalize(element.placeholder),
            normalize(element.tag_name),
            normalize(element.context)[:120],
            normalize(element.frame_url),
            "frame-path:" + " >> ".join(element.frame_path or ([element.frame_selector] if element.frame_selector else [])),
        )

    def _ordered_intent_locators(self, element: PageElement) -> tuple[list[str], str | None]:
        """Prefer a cached selector only if the latest observation still lists it."""
        candidates = list(dict.fromkeys(element.locators))
        key = self._intent_locator_key(element)
        cached = self._intent_locator_cache.get(key)
        if cached is None:
            return candidates, None
        if cached not in candidates:
            self._intent_locator_cache.pop(key, None)
            return candidates, None
        self._intent_locator_cache.move_to_end(key)
        return [cached, *(item for item in candidates if item != cached)], cached

    def _remember_intent_locator(self, element: PageElement, selector: str) -> None:
        key = self._intent_locator_key(element)
        self._intent_locator_cache[key] = selector
        self._intent_locator_cache.move_to_end(key)
        while len(self._intent_locator_cache) > self._intent_locator_cache_limit:
            self._intent_locator_cache.popitem(last=False)

    def _forget_intent_locator(self, element: PageElement, selector: str) -> None:
        key = self._intent_locator_key(element)
        if self._intent_locator_cache.get(key) == selector:
            self._intent_locator_cache.pop(key, None)

    async def _perform_journaled(
        self, action: AgentAction, element: PageElement | None, value: str | None
    ) -> ActionResult:
        """Probe first, commit intent, then invoke exactly one side-effecting Playwright call."""
        if self._halted_unknown:
            raise ActionOutcomeUnknown(
                "A previous browser action has an unknown outcome. TestFlow halted and will not issue another action."
            )
        await self._assert_action_authority()
        if self._action_step < 1:
            raise ActionError("Queued-v1 side-effecting action is missing its durable step ordinal.")

        selector = None
        target = None
        selected_index = 0
        cache_hit = False
        probe_errors: list[str] = []
        if action.action in {"click", "type"}:
            if element is None:
                raise ActionError(f"Action {action.action!r} requires an observed target.")
            checkable = (
                element.component_type in {"checkbox", "switch", "radio"}
                or element.semantic_role in {"checkbox", "switch", "radio"}
            )
            if action.action == "type":
                normalized = (value or "").strip().casefold()
                if checkable and normalized not in {
                    "true", "yes", "checked", "on", "1", "select",
                    "false", "no", "unchecked", "off", "0",
                }:
                    raise ActionError("For checkable controls, value must express true or false.")
                if checkable and (element.component_type == "radio" or element.semantic_role == "radio") and normalized in {
                    "false", "no", "unchecked", "off", "0",
                }:
                    raise ActionError("Radio controls can only be selected, not cleared.")
                if element.role == "select" and element.tag_name != "select":
                    raise ActionError(
                        "This is a custom listbox/combobox. Open it with click, inspect its options, then select the matching option."
                    )
            candidates, cached_selector = self._ordered_intent_locators(element)
            for candidate_index, candidate in enumerate(candidates):
                await self._assert_action_authority()
                locator = self._locator_for_element(element, candidate)
                try:
                    if await locator.count() != 1:
                        if candidate == cached_selector:
                            self._forget_intent_locator(element, candidate)
                        probe_errors.append(f"{candidate}: expected exactly one match")
                        continue
                    if not await locator.is_visible() or not await locator.is_enabled():
                        if candidate == cached_selector:
                            self._forget_intent_locator(element, candidate)
                        probe_errors.append(f"{candidate}: target is hidden or disabled")
                        continue
                    if action.action == "click":
                        await locator.click(trial=True, timeout=self._settings.action_timeout_ms)
                    elif not checkable and not await locator.is_editable():
                        probe_errors.append(f"{candidate}: target is not editable")
                        continue
                    selector, target = candidate, locator
                    selected_index = len(probe_errors)
                    cache_hit = candidate == cached_selector
                    break
                except PlaywrightError as exc:
                    if candidate == cached_selector:
                        self._forget_intent_locator(element, candidate)
                    probe_errors.append(f"{candidate}: {_first_line(exc)}")
            if target is None:
                raise ActionError("No locator passed the pre-dispatch probe: " + " | ".join(probe_errors))
        elif action.action != "press_key":
            raise ActionError(f"Action {action.action!r} is not journaled as a side effect.")

        if selector and element is not None:
            self._remember_intent_locator(element, selector)
        frame_scope = " >> ".join(element.frame_path or ([element.frame_selector] if element and element.frame_selector else [])) if element else ""
        locator_scope = f"{element.frame_url}|{frame_scope}|{selector}" if selector and element else (selector or "")
        locator_hash = hashlib.sha256(locator_scope.encode()).hexdigest() if selector else None
        value_fingerprint = hashlib.sha256((value or "").encode()).hexdigest() if value is not None else None
        parsed = urlsplit(self._page.url)
        page_path = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"[:512]
        fingerprint_data = {
            "step": self._action_step,
            "action": action.action,
            "locator_hash": locator_hash,
            "value_fingerprint": value_fingerprint,
            "page_path": page_path,
        }
        action_fingerprint = hashlib.sha256(
            json.dumps(fingerprint_data, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        begin_intent, finish_intent = self._action_journal
        intent_id = await begin_intent(
            step_ordinal=self._action_step,
            action_kind=action.action,
            locator_hash=locator_hash,
            value_fingerprint=value_fingerprint,
            page_origin_path=page_path,
            action_fingerprint=action_fingerprint,
        )
        record_action_journal("intent")
        if selected_index > 0:
            record_action_journal("probe_fallback")

        try:
            await self._assert_action_authority()
        except asyncio.CancelledError:
            try:
                await finish_intent(
                    intent_id, outcome="not_sent", reason_code="cancelled_before_dispatch",
                    error_class="CancelledError",
                )
                record_action_journal("not_sent")
            finally:
                raise
        except Exception as exc:
            try:
                await finish_intent(
                    intent_id, outcome="not_sent", reason_code="authority_lost",
                    error_class=type(exc).__name__,
                )
                record_action_journal("not_sent")
            finally:
                raise

        before_dispatch_url = self._page.url
        try:
            # Apply the visual cue only after the durable intent is committed and
            # immediately before dispatch. It is cosmetic and cannot block the action.
            if target is not None:
                await self._highlight_locator(target)
            if action.action == "click":
                await target.click(timeout=self._settings.action_timeout_ms)
            elif action.action == "type":
                await self._type(target, element, value or "")
            else:
                await self._page.keyboard.press(normalize_playwright_key(value or ""))
        except asyncio.CancelledError:
            self._halted_unknown = True
            try:
                await finish_intent(
                    intent_id, outcome="unknown", reason_code="worker_cancelled_during_dispatch",
                    error_class="CancelledError",
                )
                record_action_journal("unknown")
            except Exception:
                pass
            raise
        except Exception as exc:
            # A click can navigate and then time out while Playwright waits for the old
            # document. Reconcile browser state; never issue the click a second time.
            if action.action == "click" and await self._reconcile_click_navigation(before_dispatch_url):
                try:
                    recorded = await finish_intent(intent_id, outcome="succeeded")
                except Exception as journal_exc:
                    self._halted_unknown = True
                    record_action_journal("unknown")
                    raise ActionOutcomeUnknown(
                        "The click navigated the page, but its outcome could not be durably recorded. "
                        "TestFlow halted without retrying it."
                    ) from journal_exc
                if recorded:
                    record_action_journal("succeeded")
                    await self._settle()
                    return ActionResult(
                        locator_used=selector,
                        fallback_used=selected_index > 0 and not cache_hit,
                        cache_hit=cache_hit,
                    )
            self._halted_unknown = True
            try:
                await finish_intent(
                    intent_id, outcome="unknown", reason_code="browser_dispatch_error",
                    error_class=type(exc).__name__,
                )
                record_action_journal("unknown")
            except Exception:
                pass
            raise ActionOutcomeUnknown(
                "The browser action may have been dispatched, but its outcome is unknown. "
                "TestFlow stopped without retrying it. Check the target system before starting a new run."
            ) from exc

        try:
            recorded = await finish_intent(intent_id, outcome="succeeded")
        except Exception as exc:
            self._halted_unknown = True
            record_action_journal("unknown")
            raise ActionOutcomeUnknown(
                "The browser action returned, but its outcome could not be durably recorded. "
                "TestFlow halted without retrying it."
            ) from exc
        if not recorded:
            self._halted_unknown = True
            record_action_journal("unknown")
            raise ActionOutcomeUnknown(
                "The browser action returned, but the journal outcome was already closed. "
                "TestFlow halted without retrying it."
            )
        record_action_journal("succeeded")
        await self._settle()
        return ActionResult(
            locator_used=selector,
            fallback_used=selected_index > 0 and not cache_hit,
            cache_hit=cache_hit,
        )

    async def perform(self, action: AgentAction, element: PageElement | None, value: str | None) -> ActionResult:
        await self._assert_action_authority()
        if self._action_journal is not None and action.action in {"click", "type", "press_key"}:
            result = await self._perform_journaled(action, element, value)
            if action.action == "type" and element and value is not None and result.locator_used:
                target = self._locator_for_element(element, result.locator_used)
                await self._verify_typed_control(target, element, value)
                result.verified = True
                result.verification = "Control state matches the requested value."
            return result
        try:
            if action.action == "click" and element:
                result = await self._with_fallback(
                    element,
                    lambda loc: loc.click(timeout=self._settings.action_timeout_ms),
                    preflight_click=True,
                )
            elif action.action == "type" and element and value is not None:
                result = await self._with_fallback(element, lambda loc: self._type(loc, element, value))
                if result.locator_used:
                    target = self._locator_for_element(element, result.locator_used)
                    await self._verify_typed_control(target, element, value)
                    result.verified = True
                    result.verification = "Control state matches the requested value."
            elif action.action == "hover" and element:
                result = await self._with_fallback(
                    element, lambda loc: loc.hover(timeout=self._settings.action_timeout_ms)
                )
            elif action.action == "scroll" and value:
                direction, pixels = parse_scroll_command(value)
                if direction == "into_view":
                    if element is None:
                        raise ActionError("Scroll into_view requires an observed element_ref.")
                    result = await self._with_fallback(
                        element,
                        lambda loc: loc.scroll_into_view_if_needed(timeout=self._settings.action_timeout_ms),
                    )
                elif direction == "top":
                    await self._page.evaluate("window.scrollTo(0, 0)")
                    result = ActionResult(locator_used=None, fallback_used=False)
                elif direction == "bottom":
                    await self._page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
                    result = ActionResult(locator_used=None, fallback_used=False)
                else:
                    await self._page.mouse.wheel(0, pixels if direction == "down" else -pixels)
                    result = ActionResult(locator_used=None, fallback_used=False)
            elif action.action == "press_key" and value:
                await self._page.keyboard.press(normalize_playwright_key(value))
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

    async def _verify_typed_control(self, locator, element: PageElement, value: str) -> None:
        """Verify typed/selected control state without retaining or logging user input."""
        timeout = self._settings.action_timeout_ms
        component = element.component_type
        semantic_role = element.semantic_role
        normalized = value.strip().casefold()

        if component in {"checkbox", "switch", "radio"} or semantic_role in {"checkbox", "switch", "radio"}:
            desired = normalized in {"true", "yes", "checked", "on", "1", "select"}
            native = element.tag_name == "input" and element.input_type in {"checkbox", "radio"}
            if native:
                actual = await locator.is_checked(timeout=timeout)
            else:
                actual_value = await locator.get_attribute("aria-checked", timeout=timeout)
                if actual_value is None:
                    actual_value = await locator.get_attribute("aria-pressed", timeout=timeout)
                if actual_value not in {"true", "false"}:
                    raise ActionError("Could not independently verify the checkable control state.")
                actual = actual_value == "true"
            if actual is not desired:
                raise ActionError("The control state did not match the requested selection.")
            return

        if element.role == "select" and element.tag_name == "select":
            selected = await locator.evaluate(
                "(el) => el.selectedOptions.length ? (el.selectedOptions[0].label || el.selectedOptions[0].textContent || '') : ''",
                timeout=timeout,
            )
            if str(selected).strip().casefold() != normalized:
                raise ActionError("The selected option did not match the requested option.")
            return

        try:
            if element.is_contenteditable:
                actual = await locator.evaluate("(el) => el.innerText", timeout=timeout)
            else:
                actual = await locator.input_value(timeout=timeout)
        except PlaywrightError as exc:
            raise ActionError("Could not independently verify the entered control value.") from exc
        if actual != value:
            raise ActionError("The control value did not match the requested input.")

    async def _type(self, locator, element: PageElement, value: str) -> None:
        """Apply type-like intent to native controls without assuming a site's markup."""
        timeout = self._settings.action_timeout_ms
        component = element.component_type
        normalized = value.strip().casefold()
        if component in {"checkbox", "switch", "radio"} or element.semantic_role in {"checkbox", "switch", "radio"}:
            desired = normalized in {"true", "yes", "checked", "on", "1", "select"}
            if normalized not in {"true", "yes", "checked", "on", "1", "select", "false", "no", "unchecked", "off", "0"}:
                raise ActionError("For checkable controls, value must express true or false.")
            if (component == "radio" or element.semantic_role == "radio") and not desired:
                raise ActionError("Radio controls can only be selected, not cleared.")
            current = element.state.get("checked")
            native_checkable = element.tag_name == "input" and element.input_type in {"checkbox", "radio"}
            if native_checkable:
                if desired:
                    await locator.check(timeout=timeout)
                else:
                    await locator.uncheck(timeout=timeout)
            elif current is not desired:
                # ARIA widgets and custom components are not native inputs; click only
                # when their observed state differs from the requested state.
                await locator.click(timeout=timeout)
        elif element.role == "select" and element.tag_name == "select":
            await locator.select_option(label=value, timeout=timeout)
        elif element.role == "select":
            raise ActionError(
                "This is a custom listbox/combobox. Open it with click, inspect its options, then select the matching option."
            )
        elif element.component_type == "slider":
            await locator.fill(value, timeout=timeout)
        else:
            await locator.fill(value, timeout=timeout)

    async def _highlight_locator(self, locator) -> None:
        """Show a persistent red outline around the element TestFlow is interacting with.

        The real DOM element is highlighted (including iframe elements). This is
        best-effort visual feedback and can never block a browser action.
        """
        clear_script = """() => {
            const previous = window.__testflowHighlightedElement;
            const saved = window.__testflowHighlightOriginalStyle;
            if (previous && saved) {
                for (const [name, value, priority] of saved) {
                    if (value) previous.style.setProperty(name, value, priority);
                    else previous.style.removeProperty(name);
                }
            }
            window.__testflowHighlightedElement = null;
            window.__testflowHighlightOriginalStyle = null;
        }"""
        try:
            for frame in self._page.frames:
                try:
                    await frame.evaluate(clear_script)
                except Exception:
                    continue
            try:
                await locator.scroll_into_view_if_needed(timeout=self._settings.action_timeout_ms)
            except Exception:
                pass
            await locator.evaluate("""el => {
                const names = ['outline', 'outline-offset', 'box-shadow'];
                window.__testflowHighlightedElement = el;
                window.__testflowHighlightOriginalStyle = names.map(
                    name => [name, el.style.getPropertyValue(name), el.style.getPropertyPriority(name)]
                );
                el.style.setProperty('outline', '3px solid #ef4444', 'important');
                el.style.setProperty('outline-offset', '3px', 'important');
                el.style.setProperty('box-shadow', '0 0 0 3px rgba(239, 68, 68, 0.22)', 'important');
            }""")
        except Exception:
            # A cosmetic failure must not alter action execution or verification.
            return

    async def _covering_element(self, locator) -> str | None:
        """Name the element sitting on top of the target (a popup or overlay), or None."""
        try:
            return await locator.evaluate(COVER_JS, timeout=1000)
        except PlaywrightError:
            return None

    async def _with_fallback(
        self, element: PageElement, operation, *, preflight_click: bool = False
    ) -> ActionResult:
        """Tier 1 self-healing with uniqueness and actionability checks.

        Never click the first of several matches: a stale CSS path can silently point
        at a different control after a UI change. Probe click actionability before
        dispatch so fallback selection cannot accidentally repeat a side effect.
        """
        errors: list[str] = []
        candidates, cached_selector = self._ordered_intent_locators(element)
        for index, selector in enumerate(candidates):
            await self._assert_action_authority()
            target = self._locator_for_element(element, selector)
            try:
                count = await target.count()
                if count != 1:
                    if selector == cached_selector:
                        self._forget_intent_locator(element, selector)
                    errors.append(f"{selector}: expected exactly one match, found {count}")
                    continue
                if not await target.is_visible():
                    if selector == cached_selector:
                        self._forget_intent_locator(element, selector)
                    errors.append(f"{selector}: target is hidden")
                    continue
                if not await target.is_enabled():
                    if selector == cached_selector:
                        self._forget_intent_locator(element, selector)
                    errors.append(f"{selector}: target is disabled")
                    continue
                if preflight_click:
                    await target.click(trial=True, timeout=self._settings.action_timeout_ms)
                # The previous PR defined the highlight helper but never invoked it.
                # Apply it on the resolved locator immediately before the real action.
                await self._highlight_locator(target)
                await operation(target)
                self._remember_intent_locator(element, selector)
                cache_hit = selector == cached_selector
                return ActionResult(
                    locator_used=selector,
                    fallback_used=index > 0 and not cache_hit,
                    cache_hit=cache_hit,
                )
            except PlaywrightError as exc:
                if selector == cached_selector:
                    self._forget_intent_locator(element, selector)
                message = _first_line(exc)
                covering = await self._covering_element(target)
                if covering or "intercepts pointer events" in str(exc):
                    by = f" by {covering}" if covering else ""
                    raise ActionError(f"Element is covered{by}: {message}") from exc
                errors.append(f"{selector}: {message}")
        raise ActionError("No unique actionable locator succeeded: " + " | ".join(errors))


class PlaywrightRuntime:
    """Starts Chromium once at app startup; each run gets its own isolated context."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._egress = EgressProxy(allow_private=settings.allow_private_urls)
        self._proxy_username: str | None = None

    async def start(self) -> None:
        if self._settings.browser_engine != "chromium":
            raise RuntimeError("The enforced egress proxy currently supports Chromium only.")
        self._playwright = await async_playwright().start()
        try:
            await self._egress.start()
            self._proxy_username, proxy_password = self._egress.issue_credentials()
            engine = getattr(self._playwright, self._settings.browser_engine)
            # A single launch-level proxy avoids per-context bypass configuration drift.
            launch_options = {
                "headless": self._settings.headless,
                "proxy": {
                    "server": self._egress.url,
                    "username": self._proxy_username,
                    "password": proxy_password,
                    "bypass": "<-loopback>",
                },
            }
            if self._settings.browser_engine == "chromium":
                launch_options["channel"] = self._settings.browser_channel or None
                launch_options["args"] = [
                    "--disable-dev-shm-usage",
                    "--disable-background-networking",
                    "--disable-extensions",
                    "--disable-default-apps",
                    "--disable-sync",
                    "--disable-translate",
                    "--no-first-run",
                    "--mute-audio",
                    "--disable-gpu",
                    "--disable-quic",
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                ]
                if self._settings.browser_no_sandbox:
                    launch_options["args"].append("--no-sandbox")
            self._browser = await engine.launch(**launch_options)
        except Exception:
            await self._egress.close()
            self._proxy_username = None
            await self._playwright.stop()  # do not leave the Playwright driver process running
            raise

    async def close(self) -> None:
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        await self._egress.close()
        self._proxy_username = None

    @asynccontextmanager
    async def new_session(self) -> AsyncIterator[PlaywrightSession]:
        assert self._browser is not None, "runtime.start() was not called"
        # Video is written to a task-scoped temporary directory and copied into
        # the in-memory run manager only after Playwright finalizes the context.
        with TemporaryDirectory(prefix="testflow-video-") as recording_dir:
            context = await self._browser.new_context(
                viewport={"width": 1280, "height": 720},
                record_video_dir=recording_dir,
                record_video_size={"width": 1280, "height": 720},
            )
            session: PlaywrightSession | None = None
            try:
                page = await context.new_page()
                await context.add_init_script("""
                    (() => {
                      const css = 'input[type="password"], input[type="email"], input[autocomplete*="username" i], input[autocomplete*="one-time-code" i], input[name*="user" i], input[name*="email" i], input[placeholder*="email" i] { color: transparent !important; text-shadow: none !important; caret-color: transparent !important; }';
                      const install = () => {
                        if (document.head && !document.getElementById('testflow-video-redaction')) {
                          const style = document.createElement('style');
                          style.id = 'testflow-video-redaction';
                          style.textContent = css;
                          document.head.appendChild(style);
                        }
                      };
                      install();
                      new MutationObserver(install).observe(document, {childList: true, subtree: true});
                    })();
                """)
                session = PlaywrightSession(page, self._settings)
                yield session
            finally:
                try:
                    await context.close()  # finalizes recording and releases browser resources
                finally:
                    if session is not None:
                        try:
                            video = session.page.video
                            if video is not None:
                                session.recording_bytes = Path(await video.path()).read_bytes()
                        except (PlaywrightError, OSError):
                            session.recording_bytes = None
