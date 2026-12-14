"""The agent loop as a LangGraph state machine (same behaviour as agent/loop.py).

Nodes and the paths between them:
    observe -> decide -> dispatch -> act -> dispatch ...   next action of the same plan
                                         -> observe ...    plan finished
    act failed:           act -> heal -> observe ...
    risky click:          dispatch -> approve -> act       (a human must allow it first)
    finished:             dispatch -> finish               (done or report_bug)

`decide` asks the AI once and stores a plan (one or more actions). `dispatch` hands out the plan's
actions one at a time.

State holds only plain data (dicts, lists, strings) so a checkpointer can save it.
Things that cannot be saved (the live browser, the screenshot bytes) live in the closure below.
"""

import re
import time
from collections.abc import Awaitable, Callable
from typing import TypedDict
from urllib.parse import urljoin, urlparse, urlsplit

from langgraph.graph import END, START, StateGraph

from app.agent.approval import ApprovalGate, is_risky
from app.agent.evidence import product_report_evidence, safe_page_text, safe_page_title, verified_evidence, verify_product_report
from app.agent.loop import Agent, Recorder
from app.agent.parser import ActionParseError, get_next_plan
from app.agent.prompts import build_prompt
from app.browser.base import ActionError, BrowserPort
from app.cache import Cache
from app.config import Settings
from app.llm.base import LLMClient
from app.models.agent import (
    AgentAction,
    BugInfo,
    Observation,
    Outcome,
    PageElement,
    StepRecord,
)
from app.observability import Tracer, current_metrics, metrics_fields
from app.security import PlaceholderError, redact, site_domain_for_start, substitute_placeholders


class AgentState(TypedDict, total=False):
    goal: str
    step_index: int  # steps handed out so far (one step = one action)
    max_steps: int
    observation: dict
    screenshot_url: str
    plan: list[dict]  # the actions the AI returned for this page
    plan_pos: int  # how many of them were handed out
    action: dict  # the action being executed now
    llm_ms: int
    needs_approval: bool
    history: list[dict]  # StepRecord dumps
    heals: int
    failures_in_row: int  # the heal budget counter
    planning_failures: int  # bounded retries for invalid model plans
    repeat_replans: int  # bounded replans after duplicate successful actions
    requested_category_url: str | None  # resolved destination for an explicitly requested category
    category_product_selected: bool  # whether deterministic category-to-product navigation is complete
    last_error: str | None
    act_error: str | None
    outcome: dict | None


class GraphAgent(Agent):
    def __init__(
        self,
        *,
        llm: LLMClient,
        cache: Cache | None,
        settings: Settings,
        recorder: Recorder,
        run_id: str,
        gate: ApprovalGate,
        on_status: Callable[[str], Awaitable[None]],
        tracer: Tracer,
        checkpointer=None,
    ) -> None:
        super().__init__(llm=llm, cache=cache, settings=settings, recorder=recorder)
        self._run_id = run_id
        self._gate = gate
        self._on_status = on_status
        self._tracer = tracer
        self._checkpointer = checkpointer
        self._start_text = ""  # what the page showed before the agent did anything
        self._start_title = ""

    async def run(
        self,
        *,
        browser: BrowserPort,
        start_url: str,
        goal: str,
        credentials: dict[str, str],
        max_steps: int,
    ) -> Outcome:
        started = time.monotonic()
        start_host = (urlparse(start_url).hostname or "").lower()
        allowed = {site_domain_for_start(start_host)} | self._settings.allowed_domain_set
        graph = self._build_graph(browser, credentials, max_steps, allowed, set(), started)
        await browser.open(start_url)
        self._start_text = await safe_page_text(browser)
        self._start_title = await safe_page_title(browser)
        final = await graph.ainvoke(
            {
                "goal": goal,
                "step_index": 0,
                "max_steps": max_steps,
                "plan": [],
                "plan_pos": 0,
                "history": [],
                "heals": 0,
                "failures_in_row": 0,
                "planning_failures": 0,
                "repeat_replans": 0,
                "requested_category_url": None,
                "category_product_selected": False,
                "last_error": None,
                "act_error": None,
                "outcome": None,
            },
            config={
                "configurable": {"thread_id": self._run_id or "run"},
                "recursion_limit": max_steps * 6 + 10,  # a few nodes per step, plus slack
            },
        )
        if not final.get("outcome"):
            return Outcome(
                status="error", summary="The agent graph ended without a result", **metrics_fields(self._settings)
            )
        return Outcome.model_validate(final["outcome"])

    # --- helpers -------------------------------------------------------------------------
    def _outcome(
        self, status: str, summary: str, *, history: list[dict], heals: int, started: float, bug: BugInfo | None = None
    ) -> dict:
        return Outcome(
            status=status,
            summary=summary,
            bug=bug,
            steps=len(history),
            heals=heals,
            duration_seconds=round(time.monotonic() - started, 2),
            **metrics_fields(self._settings),
        ).model_dump()

    @staticmethod
    def _step(state: AgentState, action: AgentAction, element: PageElement | None, status: str, **extra) -> StepRecord:
        obs = state["observation"]
        return StepRecord(
            index=state["step_index"],
            action=action.action,
            element_ref=action.element_ref,
            element_label=element.text if element else "",
            element_role=element.role if element else "",
            value_display=action.value,
            reasoning=action.reasoning,
            status=status,
            url=obs["url"],
            screenshot_url=state["screenshot_url"],
            issues=obs.get("recent_issues", []),
            llm_ms=state.get("llm_ms", 0),
            **extra,
        )

    @staticmethod
    def _element(state: AgentState, action: AgentAction) -> PageElement | None:
        if action.element_ref is None:
            return None
        return Observation.model_validate(state["observation"]).element(action.element_ref)

    # --- the graph -----------------------------------------------------------------------
    def _build_graph(
        self,
        browser: BrowserPort,
        credentials: dict[str, str],
        max_steps: int,
        allowed: set[str],
        checked: set[str],
        started: float,
    ):
        settings = self._settings
        rec = self._rec
        batch = max(1, settings.max_actions_per_call)
        box = {"png": b""}  # screenshot bytes: too big and not needed in saved state

        async def observe(state: AgentState) -> dict:
            if state["step_index"] >= max_steps:
                return {
                    "outcome": self._outcome(
                        "failed",
                        f"Step limit of {max_steps} reached without completing the goal",
                        history=state["history"],
                        heals=state["heals"],
                        started=started,
                    )
                }
            await self._check_page_url(browser.url, allowed, checked)
            index = state["step_index"] + 1  # number of the first step planned from this page
            with self._tracer.span("observe", metadata={"step": index}):
                observation = await browser.observe(settings.max_elements)
                # Do not offer links that only navigate to the page already open.
                # Otherwise the model can repeatedly choose a category's own menu link;
                # duplicate-action replanning alone cannot make progress if that link
                # remains in every subsequent observation.
                current = urlsplit(observation.url)
                current_page = (
                    current.scheme.lower(),
                    current.netloc.lower(),
                    current.path.rstrip("/") or "/",
                    current.query,
                    current.fragment,
                )
                actionable_elements = []
                for element in observation.elements:
                    if element.role == "link" and element.href:
                        destination = urlsplit(urljoin(observation.url, element.href))
                        destination_page = (
                            destination.scheme.lower(),
                            destination.netloc.lower(),
                            destination.path.rstrip("/") or "/",
                            destination.query,
                            destination.fragment,
                        )
                        if destination_page == current_page:
                            continue
                    actionable_elements.append(element)
                if len(actionable_elements) != len(observation.elements):
                    observation = observation.model_copy(update={"elements": actionable_elements})
                box["png"] = await browser.screenshot()
            shot_url = await rec.screenshot(index, box["png"])
            await rec.event(
                "observation",
                {
                    "index": index,
                    "url": observation.url,
                    "title": observation.title,
                    "element_count": len(observation.elements),
                    "screenshot_url": shot_url,
                },
            )
            return {"observation": observation.model_dump(), "screenshot_url": shot_url}

        async def decide(state: AgentState) -> dict:
            observation = Observation.model_validate(state["observation"])
            # Handle the explicit "open category -> first book" path without spending
            # Gemini calls on choices that are fully determined by the goal and page.
            # This also prevents a neighboring category from being selected by mistake.
            category_match = re.search(
                r"\b(?:open|go\s+to|navigate\s+to)\s+the\s+(.+?)\s+category\b",
                state["goal"],
                re.IGNORECASE,
            )
            requested_category_url = state.get("requested_category_url")
            category_product_selected = state.get("category_product_selected", False)
            if category_match and not category_product_selected:
                category_name = " ".join(category_match.group(1).split()).casefold()

                def normalized_category_url(value: str) -> tuple[str, str, str, str, str]:
                    parsed = urlsplit(value)
                    return (
                        parsed.scheme.lower(),
                        parsed.netloc.lower(),
                        parsed.path.rstrip("/") or "/",
                        parsed.query,
                        parsed.fragment,
                    )

                if not requested_category_url:
                    category_link = next(
                        (
                            candidate for candidate in observation.elements
                            if candidate.role == "link"
                            and candidate.href
                            and candidate.text.strip().casefold() == category_name
                            and "/category/" in urlparse(urljoin(observation.url, candidate.href)).path.lower()
                        ),
                        None,
                    )
                    if category_link:
                        requested_category_url = urljoin(observation.url, category_link.href)

                forced_action = None
                if requested_category_url and normalized_category_url(observation.url) != normalized_category_url(requested_category_url):
                    target = next(
                        (
                            candidate for candidate in observation.elements
                            if candidate.role == "link"
                            and candidate.href
                            and normalized_category_url(urljoin(observation.url, candidate.href))
                            == normalized_category_url(requested_category_url)
                        ),
                        None,
                    )
                    if target:
                        forced_action = AgentAction(
                            action="click",
                            element_ref=target.ref,
                            target_label=target.text or None,
                            reasoning=f"Open the requested {category_match.group(1)} category.",
                        )
                elif requested_category_url and re.search(
                    r"\bfirst\s+(?:book|product)\b", state["goal"], re.IGNORECASE
                ):
                    product_link = next(
                        (
                            candidate for candidate in observation.elements
                            if candidate.role == "link"
                            and candidate.href
                            and "/catalogue/" in urlparse(urljoin(observation.url, candidate.href)).path.lower()
                            and "/category/" not in urlparse(urljoin(observation.url, candidate.href)).path.lower()
                            and urlparse(urljoin(observation.url, candidate.href)).path.lower().endswith("/index.html")
                        ),
                        None,
                    )
                    if product_link:
                        forced_action = AgentAction(
                            action="click",
                            element_ref=product_link.ref,
                            target_label=product_link.text or None,
                            reasoning="Open the first product link visible in the requested category listing.",
                        )
                        category_product_selected = True
                else:
                    # The category objective is complete; let the model handle the rest.
                    category_product_selected = True

                if forced_action:
                    return {
                        "plan": [forced_action.model_dump()],
                        "plan_pos": 0,
                        "requested_category_url": requested_category_url,
                        "category_product_selected": category_product_selected,
                        "planning_failures": 0,
                        "llm_ms": 0,
                    }
            history = [StepRecord.model_validate(h) for h in state["history"]]
            index = state["step_index"] + 1
            prompt = build_prompt(
                goal=state["goal"],
                observation=observation,
                history=history,
                last_error=state.get("last_error"),
                placeholders=sorted(credentials),
                step_index=index,
                max_steps=max_steps,
                max_actions=batch,
            )
            metrics = current_metrics()
            tokens_before = (metrics.input_tokens, metrics.output_tokens) if metrics else (0, 0)
            began = time.monotonic()
            try:
                with self._tracer.generation("decide", model=settings.active_model, input=prompt) as generation:
                    plan = await get_next_plan(
                        prompt,
                        observation,
                        self._llm,
                        image_png=box["png"] if settings.use_vision else None,
                        cache=self._cache,
                        cache_ttl=settings.llm_cache_ttl_seconds,
                        cache_namespace=f"{settings.llm_provider}",
                        llm_timeout=settings.llm_timeout_seconds,
                        max_actions=batch,
                    )
                    actions = plan.actions[: max_steps - state["step_index"]]  # never plan past the limit
                    update: dict = {"output": {"actions": [a.model_dump(exclude_none=True) for a in actions]}}
                    if metrics:
                        update["usage_details"] = {
                            "input": metrics.input_tokens - tokens_before[0],
                            "output": metrics.output_tokens - tokens_before[1],
                        }
                    generation.update(**update)
            except ActionParseError as exc:
                failures = state.get("planning_failures", 0) + 1
                message = f"Invalid plan ({failures}/3): {str(exc)[:300]}. Re-observe the page and use only references in the latest observation."
                if failures >= 3:
                    return {
                        "outcome": self._outcome(
                            "failed",
                            f"The agent could not produce a valid action after 3 fresh observations: {str(exc)[:240]}",
                            history=state["history"],
                            heals=state["heals"],
                            started=started,
                        ),
                        "planning_failures": failures,
                    }
                return {
                    "plan": [],
                    "plan_pos": 0,
                    "planning_failures": failures,
                    "last_error": message,
                }
            return {
                "plan": [a.model_dump() for a in actions],
                "plan_pos": 0,
                "planning_failures": 0,
                "requested_category_url": requested_category_url,
                "category_product_selected": category_product_selected,
                "llm_ms": int((time.monotonic() - began) * 1000),
            }

        async def dispatch(state: AgentState) -> dict:
            """Hand out the next action of the plan and decide whether it needs a human's approval."""
            position = state["plan_pos"]
            action = AgentAction.model_validate(state["plan"][position])
            # Enforce an explicitly requested category as a deterministic navigation
            # objective. The model must not wander into a neighboring category after
            # reaching the requested listing. Once there, first-book tasks advance to
            # the first observed product link without asking the model to choose again.
            goal = state["goal"]
            current_url = state["observation"]["url"]
            current_path = urlparse(current_url).path.lower()
            current_observation = Observation.model_validate(state["observation"])
            requested_category_url = state.get("requested_category_url")
            category_product_selected = state.get("category_product_selected", False)
            category_match = re.search(
                r"\b(?:open|go\s+to|navigate\s+to)\s+the\s+(.+?)\s+category\b",
                goal,
                re.IGNORECASE,
            )
            if category_match and requested_category_url and not state.get("category_product_selected", False):
                category_name = " ".join(category_match.group(1).split()).casefold()
                if not requested_category_url:
                    category_link = next(
                        (
                            candidate for candidate in current_observation.elements
                            if candidate.role == "link"
                            and candidate.href
                            and candidate.text.strip().casefold() == category_name
                            and "/category/" in urlparse(urljoin(current_url, candidate.href)).path.lower()
                        ),
                        None,
                    )
                    if category_link:
                        requested_category_url = urljoin(current_url, category_link.href)

                def normalized_url(value: str) -> tuple[str, str, str, str, str]:
                    parsed = urlsplit(value)
                    return (
                        parsed.scheme.lower(),
                        parsed.netloc.lower(),
                        parsed.path.rstrip("/") or "/",
                        parsed.query,
                        parsed.fragment,
                    )

                if requested_category_url and normalized_url(current_url) != normalized_url(requested_category_url):
                    target = next(
                        (
                            candidate for candidate in current_observation.elements
                            if candidate.role == "link"
                            and candidate.href
                            and normalized_url(urljoin(current_url, candidate.href)) == normalized_url(requested_category_url)
                        ),
                        None,
                    )
                    if target:
                        action = AgentAction(
                            action="click",
                            element_ref=target.ref,
                            target_label=target.text or None,
                            reasoning=f"Open the requested {category_match.group(1)} category.",
                        )
                elif (
                    requested_category_url
                    and normalized_url(current_url) == normalized_url(requested_category_url)
                    and re.search(r"\bfirst\s+(?:book|product)\b", goal, re.IGNORECASE)
                ):
                    product_links = [
                        candidate for candidate in current_observation.elements
                        if candidate.role == "link"
                        and candidate.href
                        and "/catalogue/" in urlparse(urljoin(current_url, candidate.href)).path.lower()
                        and "/category/" not in urlparse(urljoin(current_url, candidate.href)).path.lower()
                        and urlparse(urljoin(current_url, candidate.href)).path.lower().endswith("/index.html")
                    ]
                    if product_links:
                        first_product = product_links[0]
                        action = AgentAction(
                            action="click",
                            element_ref=first_product.ref,
                            target_label=first_product.text or None,
                            reasoning="Open the first product link visible in the requested category listing.",
                        )
                        category_product_selected = True
            # Keep the existing direct-navigation guard for tasks that start on a
            # category page without an explicit category-navigation objective.
            elif (
                action.action == "navigate"
                and re.search(r"\bfirst\s+(?:book|product)\b", goal, re.IGNORECASE)
                and "/category/" in current_path
            ):
                product_links = [
                    candidate for candidate in current_observation.elements
                    if candidate.role == "link"
                    and candidate.href
                    and "/catalogue/" in urlparse(urljoin(current_url, candidate.href)).path.lower()
                    and "/category/" not in urlparse(urljoin(current_url, candidate.href)).path.lower()
                    and urlparse(urljoin(current_url, candidate.href)).path.lower().endswith("/index.html")
                ]
                if product_links:
                    first_product = product_links[0]
                    action = AgentAction(
                        action="click",
                        element_ref=first_product.ref,
                        target_label=first_product.text or None,
                        reasoning="Open the first product link visible in the current category listing.",
                    )
                    category_product_selected = True
            element = self._element(state, action)
            number = state["step_index"] + 1
            await rec.event(
                "action",
                {
                    "index": number,
                    "action": action.action,
                    "element_ref": action.element_ref,
                    "element_label": element.text if element else "",
                    "value": action.value,
                    "reasoning": action.reasoning,
                },
            )
            update: dict = {
                "action": action.model_dump(),
                "step_index": number,
                "plan_pos": position + 1,
                "requested_category_url": requested_category_url,
                "category_product_selected": category_product_selected,
                "needs_approval": False,
            }
            if position > 0:
                update["llm_ms"] = 0  # the AI wait belongs to the first action of the plan
            history = [StepRecord.model_validate(h) for h in state["history"]]
            if action.action not in ("done", "report_bug") and self._is_repeating(
                history, action, element, state["observation"]["url"]
            ):
                repeats = state.get("repeat_replans", 0) + 1
                if repeats > 2:
                    update["outcome"] = self._outcome(
                        "failed",
                        "Stopped after repeated duplicate actions despite fresh observations",
                        history=state["history"],
                        heals=state["heals"],
                        started=started,
                    )
                else:
                    label = element.text if element else (action.value or action.action)
                    update.update({
                        "plan": [],
                        "plan_pos": 0,
                        "repeat_replans": repeats,
                        "last_error": (
                            f"Skipped repeated action on the current page: {label!r}. "
                            "The earlier action already succeeded. Do not click or navigate to that target again. "
                            "Use the current page and choose the next unfinished objective."
                        ),
                    })
            elif settings.require_approval and (
                (action.action == "click" and element is not None and is_risky(element.text, settings.risky_word_list))
                or (
                    action.action == "press_key"
                    and (action.value or "").lower() in {"enter", "numpadenter"}
                    and is_risky(state["goal"], settings.risky_word_list)
                )
            ):
                update["needs_approval"] = True
            return update

        async def approve(state: AgentState) -> dict:
            action = AgentAction.model_validate(state["action"])
            element = self._element(state, action)
            info = {
                "index": state["step_index"],
                "action": action.action,
                "element_label": element.text if element else "",
                "reasoning": action.reasoning,
            }
            await rec.event("approval_required", info)
            await self._on_status("needs_approval")
            approved = await self._gate.request(self._run_id, info, settings.approval_timeout_seconds)
            await self._on_status("running")
            await rec.event("approval_result", {"index": state["step_index"], "approved": approved})
            if approved:
                return {}
            return {
                "outcome": self._outcome(
                    "failed",
                    "Stopped: a reviewer rejected the action, or nobody answered in time",
                    history=state["history"],
                    heals=state["heals"],
                    started=started,
                )
            }

        async def act(state: AgentState) -> dict:
            action = AgentAction.model_validate(state["action"])
            element = self._element(state, action)
            try:
                value = substitute_placeholders(action.value, credentials) if action.value else None
                with self._tracer.span("act", metadata={"step": state["step_index"], "action": action.action}):
                    result = await browser.perform(action, element, value)
            except (ActionError, PlaceholderError) as exc:
                return {"act_error": redact(str(exc), credentials)}
            healed = result.fallback_used or state["failures_in_row"] > 0
            step = self._step(state, action, element, "ok", locator_used=result.locator_used, healed=healed)
            await rec.step(step)
            return {
                "history": state["history"] + [step.model_dump()],
                "heals": state["heals"] + (1 if healed else 0),
                "failures_in_row": 0,
                "repeat_replans": 0,
                "last_error": None,
                "act_error": None,
            }

        async def heal(state: AgentState) -> dict:
            """The action failed. Record it and drop the rest of the plan; the next round sees the error."""
            action = AgentAction.model_validate(state["action"])
            element = self._element(state, action)
            error = state["act_error"] or "unknown error"
            failures = state["failures_in_row"] + 1
            step = self._step(state, action, element, "failed", error=error)
            await rec.step(step)
            history = state["history"] + [step.model_dump()]
            update: dict = {
                "history": history,
                "failures_in_row": failures,
                "last_error": error,
                "act_error": None,
                "plan": [],
                "plan_pos": 0,
            }
            if failures > settings.max_heal_attempts:
                update["outcome"] = self._outcome(
                    "failed",
                    f"Agent could not recover after {failures} failed attempts: {error}",
                    history=history,
                    heals=state["heals"],
                    started=started,
                )
            return update

        async def finish(state: AgentState) -> dict:
            action = AgentAction.model_validate(state["action"])
            evidence = None
            page_text = ""
            page_title = ""
            page_url = browser.url
            if action.action == "done":
                page_text = await safe_page_text(browser)
                page_title = await safe_page_title(browser)
                evidence = verified_evidence(
                    action.evidence,
                    page_text,
                    self._start_text,
                    page_title=page_title,
                    start_title=self._start_title,
                )
            report_error = None
            product_retrieval = bool(
                re.search(r"\b(?:book|product)\b", state["goal"], re.IGNORECASE)
                and re.search(r"\b(?:title|price|availability|stock)\b", state["goal"], re.IGNORECASE)
            )
            if action.action == "done" and product_retrieval:
                report_error = verify_product_report(action.summary, page_text, page_url)
                # A fully page-grounded four-field product report is itself the completion
                # proof. Do not reject it because a separate generic evidence phrase was
                # already present on the start page or was omitted by the model.
                if report_error is None:
                    evidence = product_report_evidence(action.summary, page_text)
            verified = action.action != "done" or (evidence is not None and report_error is None)
            error = None if verified else (
                report_error
                or "Completion was not verified: the agent did not provide evidence visible on the final page."
            )
            step = self._step(
                state, action, None, "ok" if verified else "failed", evidence=evidence, error=error
            )
            await rec.step(step)
            history = state["history"] + [step.model_dump()]
            if action.action == "done":
                outcome = self._outcome(
                    "passed" if verified else "failed",
                    (action.summary or "Goal achieved") if verified else error,
                    history=history,
                    heals=state["heals"],
                    started=started,
                )
            else:
                bug = BugInfo(title=action.bug_title or "", expected=action.expected or "", actual=action.actual or "")
                outcome = self._outcome(
                    "failed",
                    f"Bug reported: {bug.title}",
                    history=history,
                    heals=state["heals"],
                    started=started,
                    bug=bug,
                )
            return {"history": history, "outcome": outcome}

        def after_observe(state: AgentState) -> str:
            return "end" if state.get("outcome") else "decide"

        def after_dispatch(state: AgentState) -> str:
            if state.get("outcome"):
                return "end"
            if not state.get("plan"):
                return "observe"
            if state["action"]["action"] in ("done", "report_bug"):
                return "finish"
            return "approve" if state.get("needs_approval") else "act"

        def after_approve(state: AgentState) -> str:
            return "end" if state.get("outcome") else "act"

        def after_act(state: AgentState) -> str:
            if state.get("act_error"):
                return "heal"
            # more actions left in the plan -> hand out the next one without asking the AI again
            return "dispatch" if state["plan_pos"] < len(state["plan"]) else "observe"

        def after_heal(state: AgentState) -> str:
            return "end" if state.get("outcome") else "observe"

        graph = StateGraph(AgentState)
        for name, node in [
            ("observe", observe),
            ("decide", decide),
            ("dispatch", dispatch),
            ("approve", approve),
            ("act", act),
            ("heal", heal),
            ("finish", finish),
        ]:
            graph.add_node(name, node)
        graph.add_edge(START, "observe")
        graph.add_conditional_edges("observe", after_observe, {"end": END, "decide": "decide"})
        def after_decide(state: AgentState) -> str:
            if state.get("outcome"):
                return "end"
            return "observe" if not state.get("plan") else "dispatch"

        graph.add_conditional_edges("decide", after_decide, {"end": END, "observe": "observe", "dispatch": "dispatch"})
        graph.add_conditional_edges(
            "dispatch", after_dispatch, {"end": END, "finish": "finish", "approve": "approve", "act": "act", "observe": "observe"}
        )
        graph.add_conditional_edges("approve", after_approve, {"end": END, "act": "act"})
        graph.add_conditional_edges("act", after_act, {"heal": "heal", "dispatch": "dispatch", "observe": "observe"})
        graph.add_conditional_edges("heal", after_heal, {"end": END, "observe": "observe"})
        graph.add_edge("finish", END)
        return graph.compile(checkpointer=self._checkpointer)
