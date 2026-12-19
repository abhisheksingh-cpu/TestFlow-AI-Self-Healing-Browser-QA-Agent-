"""The agent loop: observe -> decide -> act, with self-healing and hard limits.

One AI request may return several actions (MAX_ACTIONS_PER_CALL). They run in order on the page that
was observed, and the loop looks at the page again after the batch, or as soon as one action fails.
A "step" is one action, whether it worked or not.
"""

import logging
import re
import time
import json
from typing import Protocol
from urllib.parse import urljoin, urlparse, urlsplit, urlunsplit

from app.agent.approval import ApprovalGate, is_risky
from app.agent.verdict import assess_completion, resolve_verdict, unresolved_requirement
from app.agent.navigation_verifier import verify_navigation_goal
from app.agent.evidence import is_read_only_goal, safe_page_text, safe_page_title, verified_evidence, verify_read_only_report
from app.agent.parser import ActionParseError, get_next_plan
from app.agent.prompts import build_prompt
from app.browser.base import ActionError, ActionOutcomeUnknown, BrowserPort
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
    RequirementAssessment,
)
from app.observability import metrics_fields
from app.security import (
    PlaceholderError,
    UrlNotAllowedError,
    host_allowed,
    site_domain_for_start,
    redact,
    substitute_placeholders,
    validate_url,
)

log = logging.getLogger(__name__)


class Recorder(Protocol):
    """Where the agent reports progress. The runner stores it; tests keep it in memory."""

    async def event(self, type_: str, data: dict) -> None: ...
    async def step(self, step: StepRecord) -> None: ...
    async def screenshot(self, index: int, png: bytes) -> str: ...


def _label(element: PageElement | None) -> str:
    return element.text if element else ""

_VISUAL_GOAL = re.compile(
    r"\b(?:visual(?:ly)?|layout|colour|color|screenshot|image|icon|chart|graph|diagram|"
    r"alignment|overlap|position|spacing|font|design|pixel|rendered|appearance)\b",
    re.IGNORECASE,
)


def _should_send_vision(goal: str, observation: Observation, enabled: bool) -> bool:
    """Send screenshots to the model only when visual reasoning adds information.

    Screenshots are still captured for the run timeline and evidence. This gate
    only avoids attaching a large image to every DOM-rich planning request.
    """
    if not enabled:
        return False
    if _VISUAL_GOAL.search(goal):
        return True
    has_semantic_content = bool(observation.visible_text.strip() or observation.structures)
    return not has_semantic_content and len(observation.elements) < 4

def _step_command(action: AgentAction, element: PageElement | None) -> str:
    kinds = {"click":"CLICK", "type":"TYPE", "hover":"HOVER", "scroll":"SCROLL", "press_key":"PRESS_KEY", "navigate":"NAVIGATE", "done":"AI_ASSERTION", "report_bug":"AI_ASSERTION"}
    parts = ["--step-type", kinds.get(action.action, action.action.upper())]
    if element is not None:
        if element.text: parts += ["--target-label", json.dumps(element.text, ensure_ascii=False)]
        parts += ["--element-ref", str(element.ref)]
        if element.semantic_role: parts += ["--target-role", json.dumps(element.semantic_role)]
    if action.action == "type" and action.value: parts += ["--value", json.dumps(action.value, ensure_ascii=False)]
    elif action.action in {"scroll", "press_key", "navigate"} and action.value: parts += [("--url" if action.action == "navigate" else "--value"), json.dumps(action.value, ensure_ascii=False)]
    elif action.action == "done": parts += ["--assertion", json.dumps(action.evidence or action.summary or "Requested outcome is visible.", ensure_ascii=False)]
    elif action.action == "report_bug": parts += ["--assertion", json.dumps(action.actual or action.bug_title or "Potential issue reported.", ensure_ascii=False)]
    return " ".join(parts)


def _target_details(element: PageElement | None) -> dict:
    if element is None: return {}
    return {"tag": element.tag_name or None, "role": element.semantic_role or element.role or None, "accessible_name": element.accessible_name or element.text or None, "id_or_locator": element.locators[0] if element.locators else None, "bounding_box": element.bounding_box, "options": element.options[:20], "state": element.state, "context": element.context[:240]}


class Agent:
    def __init__(self, *, llm: LLMClient, cache: Cache | None, settings: Settings, recorder: Recorder,
                 gate: ApprovalGate | None = None, run_id: str = "", on_status=None) -> None:
        self._llm = llm
        self._cache = cache
        self._settings = settings
        self._rec = recorder
        self._gate = gate or ApprovalGate()
        self._run_id = run_id
        self._on_status = on_status

    async def _check_page_url(self, url: str, allowed: set[str], checked: set[str]) -> None:
        """Stay on the allowed sites, and re-run the SSRF check when the host changes."""
        host = (urlparse(url).hostname or "").lower()
        if not host or host in checked:
            return
        if not host_allowed(host, allowed):
            raise UrlNotAllowedError(f"Browser left the allowed domains: {host}")
        await validate_url(url, allow_private=self._settings.allow_private_urls)
        checked.add(host)

    @staticmethod
    def _make_step(
        number: int,
        action: AgentAction,
        element: PageElement | None,
        observation: Observation,
        shot_url: str,
        llm_ms: int,
        status: str,
        **extra,
    ) -> StepRecord:
        return StepRecord(
            index=number,
            action=action.action,
            element_ref=action.element_ref,
            element_label=_label(element),
            target_accessible_name=element.accessible_name if element else "",
            value_display=action.value,
            reasoning=action.reasoning,
            status=status,
            url=observation.url,
            source_url=observation.url,
            screenshot_url=shot_url,
            element_role=element.role if element else "",
            issues=observation.recent_issues,
            llm_ms=llm_ms,
            command=_step_command(action, element),
            target_details=_target_details(element),
            **extra,
        )

    async def run(
        self,
        *,
        browser: BrowserPort,
        start_url: str,
        goal: str,
        credentials: dict[str, str],
        max_steps: int,
        resume_checkpoint: dict | None = None,
    ) -> Outcome:
        started = time.monotonic()
        history: list[StepRecord] = [
            StepRecord.model_validate(item) for item in (resume_checkpoint or {}).get("history", [])
        ]
        heals = int((resume_checkpoint or {}).get("heals", 0))
        failures_in_row = int((resume_checkpoint or {}).get("failures_in_row", 0))
        last_error: str | None = (resume_checkpoint or {}).get("last_error")
        semantic_plan: list[dict] = list((resume_checkpoint or {}).get("semantic_plan") or [])
        step_no = len(history)
        planning_failures = 0
        batch = max(1, self._settings.max_actions_per_call)
        start_host = (urlparse(start_url).hostname or "").lower()
        allowed = {site_domain_for_start(start_host)} | self._settings.allowed_domain_set
        checked: set[str] = set()

        def outcome(
            status: str,
            summary: str,
            bug: BugInfo | None = None,
            *,
            reason_code: str | None = None,
            requirement_results: list | None = None,
            verdict_version: int | None = None,
        ) -> Outcome:
            return Outcome(
                status=status,
                summary=summary,
                bug=bug,
                steps=len(history),
                heals=heals,
                duration_seconds=round(time.monotonic() - started, 2),
                reason_code=reason_code,
                requirement_results=requirement_results or [],
                verdict_version=verdict_version,
                **metrics_fields(self._settings),
            )

        resume_url = (resume_checkpoint or {}).get("url") or start_url
        await browser.open(resume_url)
        start_text = (resume_checkpoint or {}).get("start_text")
        start_title = (resume_checkpoint or {}).get("start_title")
        if start_text is None:
            start_text = await safe_page_text(browser)  # baseline before the agent did anything
        if start_title is None:
            start_title = await safe_page_title(browser)

        async def persist_checkpoint(phase: str, *, url: str, title: str, action: dict | None = None) -> None:
            save = getattr(self._rec, "checkpoint", None)
            if save is None:
                return
            await save({
                "version": 1,
                "phase": phase,
                "url": url,
                "title": title,
                "step_index": step_no,
                "max_steps": max_steps,
                "history": [item.model_dump() for item in history],
                "heals": heals,
                "failures_in_row": failures_in_row,
                "last_error": last_error,
                "semantic_plan": semantic_plan,
                "start_text": start_text,
                "start_title": start_title,
                "has_credentials": bool(credentials),
                "action": action,
            })

        while step_no < max_steps:
            await self._check_page_url(browser.url, allowed, checked)
            index = step_no + 1  # number of the first step planned from this page

            # 1. OBSERVE
            observation = await browser.observe(self._settings.max_elements)
            # This is the only automatic-recovery boundary: the browser has been reopened
            # and observed, and no action from the next plan has started yet.
            await persist_checkpoint("ready", url=observation.url, title=observation.title)
            png = await browser.screenshot()
            shot_url = await self._rec.screenshot(index, png) if png else ""
            await self._rec.event(
                "observation",
                {
                    "index": index,
                    "url": observation.url,
                    "title": observation.title,
                    "element_count": len(observation.elements),
                    "vision_used": _should_send_vision(goal, observation, self._settings.use_vision),
                    "screenshot_url": shot_url,
                },
            )

            # 2. DECIDE: one AI request, possibly several actions
            prompt = build_prompt(
                goal=goal,
                observation=observation,
                history=history,
                last_error=last_error,
                placeholders=sorted(credentials),
                step_index=index,
                max_steps=max_steps,
                semantic_plan=semantic_plan,
                max_actions=batch,
            )
            llm_started = time.monotonic()
            try:
                plan = await get_next_plan(
                    prompt,
                    observation,
                    self._llm,
                    image_png=png if png and _should_send_vision(goal, observation, self._settings.use_vision) else None,
                    cache=self._cache,
                    cache_ttl=self._settings.llm_cache_ttl_seconds,
                    cache_namespace=f"{self._settings.llm_provider}",
                    llm_timeout=self._settings.llm_timeout_seconds,
                    max_actions=batch,
                    expected_task_plan=semantic_plan or None,
                )
            except ActionParseError as exc:
                planning_failures += 1
                last_error = (
                    f"Invalid plan ({planning_failures}/3): {str(exc)[:300]}. "
                    "The page was re-observed; use only references from the latest observation."
                )
                if planning_failures >= 3:
                    return outcome(
                        "error",
                        f"The agent could not produce a valid action after 3 fresh observations: {str(exc)[:240]}",
                        reason_code="harness_error",
                    )
                continue
            planning_failures = 0
            if not semantic_plan and plan.task_plan:
                semantic_plan = [item.model_dump() for item in plan.task_plan]
            llm_ms = int((time.monotonic() - llm_started) * 1000)
            actions = plan.actions[: max_steps - step_no]  # never plan past the step limit

            # 3. ACT, one action at a time
            for position, action in enumerate(actions):
                step_no += 1
                step_llm_ms = llm_ms if position == 0 else 0  # the wait belongs to the first action
                element = observation.element(action.element_ref) if action.element_ref is not None else None
                await self._rec.event(
                    "action",
                    {
                        "index": step_no,
                        "action": action.action,
                        "element_ref": action.element_ref,
                        "element_label": _label(element),
                        "value": action.value,
                        "reasoning": action.reasoning,
                    },
                )

                # Terminal actions end the run.
                if action.action in ("done", "report_bug"):
                    evidence = None
                    if action.action == "done":
                        final_text = await safe_page_text(browser)
                        final_title = await safe_page_title(browser)
                        navigation_result = verify_navigation_goal(
                            goal,
                            url=browser.url,
                            title=final_title,
                            visible_text=final_text,
                        )
                        if navigation_result.applicable:
                            # Keep terminal verification identical to the graph engine:
                            # explicit destinations are checked against the final browser snapshot,
                            # never against the model's completion narrative.
                            verifier_applicable = True
                            report_error = navigation_result.error
                            evidence = navigation_result.evidence if navigation_result.passed else None
                            evidence_ref = (
                                f"run:{self._run_id or 'local'}:step:{step_no}:page_snapshot"
                                if navigation_result.passed and evidence is not None
                                else None
                            )
                        else:
                            read_only = is_read_only_goal(goal)
                            evidence = verified_evidence(
                                action.evidence, final_text, start_text,
                                page_title=final_title, start_title=start_title,
                                allow_existing=read_only,
                            )
                            has_control_scope = bool(re.search(
                                r"\b(?:inputs?|text\s+fields?|form\s+fields?|form\s+controls?|buttons?)\b",
                                goal,
                                re.IGNORECASE,
                            ))
                            verifier_applicable = read_only and has_control_scope
                            report_error = (
                                verify_read_only_report(action.summary, observation, goal)
                                if verifier_applicable else None
                            )
                            evidence_ref = (
                                f"run:{self._run_id or 'local'}:step:{step_no}:screenshot:{shot_url}"
                                if evidence is not None and verifier_applicable and report_error is None else None
                            )
                        error = None if evidence is not None and report_error is None else (
                            report_error or "Completion was not verified against an independent harness check."
                        )
                        assessment, decision = assess_completion(
                            "goal:completion",
                            goal,
                            verifier_applicable=verifier_applicable,
                            verifier_error=report_error,
                            evidence_ref=evidence_ref,
                        )
                        if decision.status == "inconclusive" and error is None:
                            error = "The goal could not be independently verified; no pass or failure was established."
                        step = self._make_step(
                            step_no, action, element, observation, shot_url, step_llm_ms,
                            "ok" if decision.status == "passed" else "inconclusive",
                            evidence=evidence, error=error
                        )
                        history.append(step)
                        await self._rec.step(step)
                        summary = action.summary or "Goal achieved"
                        if decision.status == "inconclusive":
                            reason = error or "No independent harness verifier is registered for this goal."
                            summary = (
                                f"{action.summary or 'The agent completed its proposed steps.'}\n\n"
                                f"Verification: INCONCLUSIVE — {reason}"
                            )
                        return outcome(
                            decision.status,
                            summary,
                            reason_code=decision.reason_code,
                            requirement_results=[assessment],
                            verdict_version=1,
                        )

                    bug = BugInfo(
                        title=action.bug_title or "", expected=action.expected or "", actual=action.actual or ""
                    )
                    step = self._make_step(
                        step_no, action, element, observation, shot_url, step_llm_ms,
                        "inconclusive", error="The agent reported a possible issue; no independent verifier confirmed a violation."
                    )
                    history.append(step)
                    await self._rec.step(step)
                    assessment, decision = assess_completion(
                        "goal:completion",
                        goal,
                        verifier_applicable=False,
                        verifier_error=None,
                        evidence_ref=None,
                    )
                    return outcome(
                        decision.status,
                        f"Possible issue reported by the agent: {bug.title}. Independent verification is required.",
                        bug,
                        reason_code=decision.reason_code,
                        requirement_results=[assessment],
                        verdict_version=1,
                    )

                # Consequential actions pause for explicit human review in either engine.
                target_label = element.text if element else ""
                risky_action = (
                    action.action == "click" and is_risky(target_label, self._settings.risky_word_list)
                ) or (
                    action.action == "press_key"
                    and (action.value or "").lower() in {"enter", "numpadenter"}
                    and is_risky(goal, self._settings.risky_word_list)
                )
                if self._settings.require_approval and risky_action:
                    info = {
                        "index": step_no,
                        "action": action.action,
                        "element_label": target_label[:160],
                        "reasoning": action.reasoning[:300],
                    }
                    await self._rec.event("approval_required", info)
                    if self._on_status:
                        await self._on_status("needs_approval")
                    approved = await self._gate.request(
                        self._run_id, info, self._settings.approval_timeout_seconds
                    )
                    if self._on_status:
                        await self._on_status("running")
                    await self._rec.event("approval_result", {"index": step_no, "approved": approved})
                    if not approved:
                        assessment, decision = unresolved_requirement(
                            "goal:completion",
                            goal,
                            reason_code="approval_rejected",
                            explanation="A human reviewer declined or did not approve a consequential action; no website failure was established.",
                        )
                        return outcome(
                            decision.status,
                            "Stopped: a reviewer rejected the action, or approval timed out. The requested outcome remains unverified.",
                            reason_code=decision.reason_code,
                            requirement_results=[assessment],
                            verdict_version=1,
                        )

                # Loop detection: do not repeat a successful target from the same source page.
                if self._is_repeating(history, action, element, observation.url):
                    assessment = RequirementAssessment(
                        requirement_id="goal:completion",
                        requirement=goal,
                        verdict="undetermined",
                        reason_code="budget_exhausted",
                        explanation="The agent exhausted its loop guard without establishing the requested outcome.",
                    )
                    decision = resolve_verdict([assessment])
                    return outcome(
                        decision.status,
                        "Stopped: the agent kept repeating the same action. The requirement remains unverified.",
                        reason_code=decision.reason_code,
                        requirement_results=[assessment],
                        verdict_version=1,
                    )

                # Persist intent before touching the page. If the process dies during
                # this action, startup will refuse automatic replay because its outcome is unknown.
                await persist_checkpoint(
                    "action_started",
                    url=observation.url,
                    title=observation.title,
                    action=action.model_dump(),
                )
                await self._rec.event("action_intent", {
                    "step_index": step_no,
                    "action": action.action,
                    "element_ref": action.element_ref,
                    "source_url": observation.url,
                    "target_label": target_label[:160],
                })
                execution_started = time.monotonic()
                try:
                    value = substitute_placeholders(action.value, credentials) if action.value else None
                    set_action_step = getattr(browser, "set_action_step", None)
                    if set_action_step is not None:
                        set_action_step(step_no)
                    result = await browser.perform(action, element, value)
                except ActionOutcomeUnknown as exc:
                    message = redact(str(exc), credentials)
                    screenshot_url = shot_url
                    try:
                        png = await browser.screenshot()
                        if png:
                            screenshot_url = await self._rec.screenshot(step_no, png)
                    except Exception:
                        log.warning("Could not capture post-action screenshot for step %s", step_no, exc_info=True)
                    step = self._make_step(
                        step_no, action, element, observation, screenshot_url, step_llm_ms,
                        "inconclusive", error=message,
                        execution_ms=int((time.monotonic() - execution_started) * 1000),
                    )
                    step = step.model_copy(update={"url": browser.url})
                    history.append(step)
                    await self._rec.step(step)
                    await self._rec.event("action_outcome_unknown", {
                        "step_index": step_no, "action": action.action,
                        "reason_code": "ACTION_OUTCOME_UNKNOWN",
                    })
                    return outcome(
                        "inconclusive",
                        message,
                        reason_code="ACTION_OUTCOME_UNKNOWN",
                    )
                except (ActionError, PlaceholderError) as exc:
                    last_error = redact(str(exc), credentials)
                    failures_in_row += 1
                    step = self._make_step(
                        step_no, action, element, observation, shot_url, step_llm_ms, "failed", error=last_error,
                        execution_ms=int((time.monotonic() - execution_started) * 1000),
                    )
                    history.append(step)
                    await self._rec.step(step)
                    if failures_in_row > self._settings.max_heal_attempts:
                        assessment, decision = unresolved_requirement(
                            "goal:completion",
                            goal,
                            reason_code="budget_exhausted",
                            explanation="The browser agent exhausted its bounded recovery attempts without independently establishing the requested outcome.",
                        )
                        return outcome(
                            decision.status,
                            f"Agent could not recover after {failures_in_row} failed attempts: {last_error}. The website outcome remains unverified.",
                            reason_code=decision.reason_code,
                            requirement_results=[assessment],
                            verdict_version=1,
                        )
                    break  # 4. HEAL: drop the rest of the batch; the next round re-observes and the AI sees the error

                healed = result.fallback_used or failures_in_row > 0
                if healed:
                    heals += 1
                failures_in_row = 0
                last_error = None
                screenshot_url = shot_url
                try:
                    png = await browser.screenshot()
                    if png:
                        screenshot_url = await self._rec.screenshot(step_no, png)
                except Exception:
                    log.warning("Could not capture post-action screenshot for step %s", step_no, exc_info=True)
                step = self._make_step(
                    step_no,
                    action,
                    element,
                    observation,
                    screenshot_url,
                    step_llm_ms,
                    "ok",
                    locator_used=result.locator_used,
                    locator_cache_hit=result.cache_hit,
                    action_verified=result.verified,
                    verification_summary=result.verification,
                    healed=healed,
                    execution_ms=int((time.monotonic() - execution_started) * 1000),
                )
                step = step.model_copy(update={"url": browser.url})
                history.append(step)
                await self._rec.step(step)

        assessment, decision = unresolved_requirement(
            "goal:completion",
            goal,
            reason_code="budget_exhausted",
            explanation="The run reached its configured action limit before the requested outcome was independently verified.",
        )
        return outcome(
            decision.status,
            f"Step limit of {max_steps} reached without completing the goal. The website outcome remains unverified.",
            reason_code=decision.reason_code,
            requirement_results=[assessment],
            verdict_version=1,
        )

    @staticmethod
    def _is_repeating(
        history: list[StepRecord],
        action: AgentAction,
        element: PageElement | None = None,
        page_url: str = "",
    ) -> bool:
        """Stop an action already completed for the same target on the same page.

        Comparing only element IDs misses navigation cycles because IDs can change after
        every observation. The stable target label plus source URL catches those cycles
        without blocking a legitimate retry after a failed action.
        """
        def normalize(value: str | None) -> str:
            return " ".join((value or "").split()).casefold()

        def normalize_url(value: str) -> str:
            parts = urlsplit(value)
            path = parts.path.rstrip("/") or "/"
            return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))

        current_url = normalize(normalize_url(page_url).rstrip("/"))
        # A navigation link that resolves to the page already open is not a new
        # objective. This catches the common category-menu loop where the first
        # click successfully opened the category and the model clicks that same
        # category link again from inside it (the source URL has now changed).
        if action.action == "click" and element is not None and element.href:
            destination = normalize_url(urljoin(page_url, element.href))
            if destination == current_url:
                return True

        if action.action in ("click", "type"):
            target = normalize(element.text if element else "")
            if not target and action.element_ref is not None:
                target = f"ref:{action.element_ref}"
            if action.action == "type":
                target = f"{target}|{normalize(action.value)}"
        elif action.action == "navigate":
            target = normalize((action.value or "").rstrip("/"))
        else:
            target = normalize(action.value)

        def previous_target(step: StepRecord) -> str:
            if action.action == "click":
                return normalize(step.element_label)
            if action.action == "type":
                return f"{normalize(step.element_label)}|{normalize(step.value_display)}"
            if action.action == "navigate":
                return normalize((step.value_display or "").rstrip("/"))
            return normalize(step.value_display)

        return any(
            step.status == "ok"
            and step.action == action.action
            and normalize(step.url.rstrip("/")) == current_url
            and previous_target(step) == target
            for step in history
        )
