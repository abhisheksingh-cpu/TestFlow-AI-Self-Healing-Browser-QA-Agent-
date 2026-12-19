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

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from typing import TypedDict
from urllib.parse import urljoin, urlparse, urlsplit

from langgraph.graph import END, START, StateGraph

from app.agent.approval import ApprovalGate, is_risky
from app.agent.verdict import assess_completion, resolve_verdict, unresolved_requirement
from app.agent.evidence import catalogue_inventory_evidence, is_catalogue_inventory_goal, is_read_only_goal, product_report_evidence, safe_page_star_rating, safe_page_text, safe_page_title, verified_evidence, verify_catalogue_inventory_report, verify_product_report, verify_read_only_report, is_table_inventory_goal, verify_table_inventory_report, table_inventory_evidence
from app.agent.loop import Agent, Recorder
from app.agent.parser import ActionParseError, get_next_plan
from app.agent.prompts import build_prompt
from app.agent.task_plan import build_objective_ledger, finalize_objective_ledger, finalize_navigation_objectives
from app.agent.navigation_verifier import verify_navigation_goal
from app.agent.navigation_target import resolve_section_link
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
from app.observability import Tracer, current_metrics, metrics_fields
from app.memory_probe import log_memory
from app.security import PlaceholderError, redact, site_domain_for_start, substitute_placeholders


_CATEGORY_GOAL = re.compile(r"\b(?:open|visit|browse|select|choose|go\s+to|navigate\s+to)\s+(?:the\s+)?(.+?)\s+category\b", re.IGNORECASE)
_FIRST_PRODUCT_GOAL = re.compile(r"\bfirst\s+(?:book|product)\b", re.IGNORECASE)

_COMPARISON_GOAL = re.compile(r"\b(?:highest|most\s+expensive|lowest|cheapest)\b", re.IGNORECASE)
_PRICE_PATTERN = re.compile(r"(?<![\w])(?:£|\$|€|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)")

def _is_single_product_report_goal(goal: str) -> bool:
    """Apply the detail-page verifier only when the goal targets one selected product."""
    has_product_fields = bool(
        re.search(r"\b(?:book|product)\b", goal, re.IGNORECASE)
        and re.search(r"\b(?:title|price|availability|stock)\b", goal, re.IGNORECASE)
    )
    if not has_product_fields:
        return False

    # Collection inventories are listing-page tasks, not single-product reports.
    collection_inventory = re.search(
        r"\b(?:every|each|all)\b.{0,120}\b(?:books?|products?|cards?|items?)\b",
        goal,
        re.IGNORECASE | re.DOTALL,
    )
    if collection_inventory and not _COMPARISON_GOAL.search(goal):
        return False

    single_product_target = (
        _FIRST_PRODUCT_GOAL.search(goal)
        or _COMPARISON_GOAL.search(goal)
        or re.search(
            r"\b(?:product|book)\s+(?:detail\s+)?url\b"
            r"|\bproduct\s+detail\s+page\b"
            r"|\bselected\s+(?:book|product)\b",
            goal,
            re.IGNORECASE,
        )
    )
    return bool(single_product_target)



def _comparison_selection(observation: Observation, goal: str):
    """Select a price winner only when every product link has a matching visible price."""
    if not _COMPARISON_GOAL.search(goal):
        return None
    links = []
    seen = set()
    for element in observation.elements:
        if element.role != "link" or not element.href or not element.text.strip():
            continue
        url = urljoin(observation.url, element.href)
        if not _is_product_detail_url(url) or url in seen:
            continue
        seen.add(url)
        links.append((element, url))
    prices = [float(value.replace(",", "")) for value in _PRICE_PATTERN.findall(observation.visible_text)]
    if not links or len(prices) != len(links):
        return None
    records = [
        {"title": el.text.strip(), "price": prices[i], "href": url, "position": i + 1}
        for i, (el, url) in enumerate(links)
    ]
    highest = bool(re.search(r"\b(?:highest|most\s+expensive)\b", goal, re.I))
    winner = (max if highest else min)(records, key=lambda item: item["price"])
    currency_match = re.search(r"[£$€₹]", observation.visible_text)
    currency = currency_match.group(0) if currency_match else ""
    facts = {
        "records": records,
        "count": len(records),
        "winner_title": winner["title"],
        "winner_price": f"{currency}{winner['price']:.2f}",
        "winner_url": winner["href"],
        "comparison_text": (
            f"Books inspected: {len(records)}. "
            f"{'Highest' if highest else 'Lowest'} displayed price: "
            f"{currency}{winner['price']:.2f}. Selected: {winner['title']} "
            f"(position {winner['position']}); ties use first page order."
        ),
        "listing_evidence": "\n".join(
            f"{item['position']}. {item['title']} - {currency}{item['price']:.2f} - URL: {item['href']}"
            for item in records
        ),
    }
    selected = next(el for el, url in links if url == winner["href"])
    return selected, facts



def _normalized_url(value: str) -> tuple[str, str, str, str, str]:
    parsed = urlsplit(value)
    return (
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        parsed.path.rstrip("/") or "/",
        parsed.query,
        parsed.fragment,
    )


def _is_requested_category_url(url: str, category_name: str) -> bool:
    """Recognize a category listing by its terminal path segment, independent of URL scheme."""
    wanted = re.sub(r"[^a-z0-9]+", "-", category_name.casefold()).strip("-")
    segments = [
        segment for segment in urlparse(url).path.casefold().split("/")
        if segment and segment not in {"index.html", "index.htm"}
    ]
    if not segments:
        return False
    terminal = re.sub(r"_\d+$", "", segments[-1]).replace("_", "-")
    return terminal == wanted


def _is_product_detail_url(url: str) -> bool:
    """True for a product detail page (.../catalogue/<slug>/index.html), never for a category listing."""
    path = urlparse(url).path.lower()
    return "/catalogue/" in path and "/category/" not in path and path.endswith("/index.html")


def _first_product_link(observation: Observation) -> PageElement | None:
    """The first product link in observation order (the deterministic "first book" choice)."""
    return next(
        (
            candidate for candidate in observation.elements
            if candidate.role == "link"
            and candidate.href
            and _is_product_detail_url(urljoin(observation.url, candidate.href))
        ),
        None,
    )


class AgentState(TypedDict, total=False):
    goal: str
    application_knowledge: dict
    task_objectives: list[dict]
    semantic_plan: list[dict]
    step_index: int  # steps handed out so far (one step = one action)
    max_steps: int
    observation: dict
    page_evidence: list[dict]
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
    listing_comparison: dict | None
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
                "task_objectives": build_objective_ledger(goal),
                "semantic_plan": [],
                "step_index": 0,
                "max_steps": max_steps,
                "plan": [],
                "plan_pos": 0,
                "history": [],
                "page_evidence": [],
                "heals": 0,
                "failures_in_row": 0,
                "planning_failures": 0,
                "repeat_replans": 0,
                "requested_category_url": None,
                "category_product_selected": False,
                "listing_comparison": None,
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
        self,
        status: str,
        summary: str,
        *,
        history: list[dict],
        heals: int,
        started: float,
        bug: BugInfo | None = None,
        reason_code: str | None = None,
        requirement_results: list | None = None,
        verdict_version: int | None = None,
    ) -> dict:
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
        ).model_dump()

    @staticmethod
    def _step(state: AgentState, action: AgentAction, element: PageElement | None, status: str, **extra) -> StepRecord:
        obs = state["observation"]
        return StepRecord(
            index=state["step_index"],
            action=action.action,
            element_ref=action.element_ref,
            element_label=element.text if element else "",
            target_accessible_name=element.accessible_name if element else "",
            element_role=element.role if element else "",
            value_display=action.value,
            reasoning=action.reasoning,
            status=status,
            url=obs["url"],
            source_url=obs["url"],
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
        # Re-observe after every action. A DOM mutation invalidates numeric refs and
        # can make the remainder of a previously generated plan unsafe.
        batch = 1
        box = {"png": b""}  # screenshot bytes: too big and not needed in saved state

        async def capture_step_screenshot(index: int, fallback_url: str) -> str:
            """Replace the pre-action observation image with evidence of the resulting page."""
            try:
                png = await browser.screenshot()
                if png:
                    return await rec.screenshot(index, png)
            except Exception:
                log.warning("Could not capture post-action screenshot for step %s", index, exc_info=True)
            return fallback_url

        async def observe(state: AgentState) -> dict:
            if state["step_index"] >= max_steps:
                assessment, decision = unresolved_requirement(
                    "goal:completion",
                    state["goal"],
                    reason_code="budget_exhausted",
                    explanation="The run reached its configured action limit before the requested outcome was independently verified.",
                )
                return {
                    "outcome": self._outcome(
                        decision.status,
                        f"Step limit of {max_steps} reached without completing the goal. The website outcome remains unverified.",
                        history=state["history"],
                        heals=state["heals"],
                        started=started,
                        reason_code=decision.reason_code,
                        requirement_results=[assessment],
                        verdict_version=1,
                    )
                }
            await self._check_page_url(browser.url, allowed, checked)
            index = state["step_index"] + 1  # number of the first step planned from this page
            with self._tracer.span("observe", metadata={"step": index}):
                # Category links can appear after product cards in long sidebars.
                # Expand the scan only until the requested category has been resolved.
                category_unresolved = bool(
                    _CATEGORY_GOAL.search(state["goal"]) and not state.get("requested_category_url")
                )
                element_limit = max(settings.max_elements, 200) if category_unresolved else settings.max_elements
                observation = await browser.observe(element_limit)
                log_memory(
                    "observe.dom",
                    step=index,
                    host=urlsplit(observation.url).netloc,
                    elements=len(observation.elements),
                )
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
                if box["png"]:
                    log_memory("observe.screenshot", step=index, png_kb=len(box["png"]) // 1024)
            shot_url = await rec.screenshot(index, box["png"]) if box["png"] else ""
            knowledge_elements = [
                {
                    "role": item.semantic_role or item.role,
                    "name": item.accessible_name or item.text or item.placeholder,
                    "tag": item.tag_name,
                    "selector_hint": item.locators[0] if item.locators else "",
                    "href": item.href if item.role == "link" else "",
                }
                for item in observation.elements[:300]
            ]
            knowledge_links = [
                {"label": item.accessible_name or item.text, "url": item.href}
                for item in observation.elements if item.role == "link" and item.href
            ][:200]
            headings = [
                str(item.get("text", "")) for item in observation.structures
                if item.get("kind") == "heading" and item.get("text")
            ][:100]
            await rec.event(
                "observation",
                {
                    "index": index,
                    "url": observation.url,
                    "title": observation.title,
                    "element_count": len(observation.elements),
                    "screenshot_url": shot_url,
                    "_application_knowledge": {
                        "page_url": observation.url,
                        "title": observation.title,
                        "summary": observation.visible_text[:4000],
                        "headings": headings,
                        "elements": knowledge_elements,
                        "links": knowledge_links,
                    },
                },
            )
            context_loader = getattr(rec, "application_context", None)
            if callable(context_loader):
                try:
                    knowledge_context = await context_loader(observation.url)
                except Exception:
                    log.warning("Could not load application knowledge for %s", observation.url, exc_info=True)
            else:
                knowledge_context = {}
            password_inputs = [
                item for item in observation.elements
                if item.role == "input" and item.input_type.lower() == "password"
            ]
            auth_context = bool(re.search(
                r"\b(sign\s*in|log\s*in|login|authentication|password|your\s+account)\b",
                f"{observation.url} {observation.title} {observation.visible_text[:1200]}",
                re.IGNORECASE,
            ))
            if password_inputs and auth_context and "password" not in credentials:
                fields = []
                for item in observation.elements:
                    if item.role != "input":
                        continue
                    kind = item.input_type.lower()
                    label = " ".join((item.text, item.accessible_name, item.placeholder, item.description)).lower()
                    if kind == "password":
                        fields.append({"name": "password", "label": item.accessible_name or item.placeholder or "Password", "type": "password"})
                    elif kind == "email" or any(word in label for word in ("email", "username", "user name")):
                        name = "email" if kind == "email" or "email" in label else "username"
                        fields.append({"name": name, "label": item.accessible_name or item.placeholder or name.title(), "type": "text"})
                unique_fields = {field["name"]: field for field in fields}
                if "password" not in unique_fields:
                    unique_fields["password"] = {"name": "password", "label": "Password", "type": "password"}
                info = {
                    "title": "Sign in to continue",
                    "url": observation.url,
                    "fields": list(unique_fields.values()),
                }
                credential_wait = asyncio.create_task(
                    self._gate.request_credentials(self._run_id, info, settings.approval_timeout_seconds)
                )
                # Register the in-memory waiter before the event reaches the UI, avoiding
                # a fast-submit race where the endpoint sees no pending credential request.
                await asyncio.sleep(0)
                await self._on_status("needs_credentials")
                await rec.event("access_required", info)
                supplied = await credential_wait
                await self._on_status("running")
                if not supplied:
                    assessment, decision = unresolved_requirement(
                        "goal:completion",
                        state["goal"],
                        reason_code="access_not_provided",
                        explanation="The requested authenticated page could not be observed because required access was not provided.",
                    )
                    return {
                        "outcome": self._outcome(
                            decision.status,
                            "The run stopped because access was not provided before the credential request timed out. The website outcome remains unverified.",
                            history=state["history"],
                            heals=state["heals"],
                            started=started,
                            reason_code=decision.reason_code,
                            requirement_results=[assessment],
                            verdict_version=1,
                        )
                    }
                credentials.update(supplied)
                await rec.event("access_resolved", {"field_names": sorted(supplied)})
            return {
                "observation": observation.model_dump(),
                "application_knowledge": knowledge_context,
                "screenshot_url": shot_url,
                "page_evidence": state.get("page_evidence", []) + [{"url": observation.url, "text": observation.visible_text}],
            }

        async def decide(state: AgentState) -> dict:
            observation = Observation.model_validate(state["observation"])
            # Handle the explicit "open category -> first book" path without spending
            # Gemini calls on choices that are fully determined by the goal and page.
            # This also prevents a neighboring category from being selected by mistake.
            category_match = _CATEGORY_GOAL.search(state["goal"])
            requested_category_url = state.get("requested_category_url")
            category_product_selected = state.get("category_product_selected", False)
            listing_comparison = state.get("listing_comparison")
            # Category enforcement is over for good once a product detail page is open, however
            # the agent got there (forced click, model click or model navigate). Product pages
            # keep sidebar/breadcrumb links back to their category; those must never be treated as
            # an unfinished objective. The flag is latched into state below.
            if _is_product_detail_url(observation.url):
                category_product_selected = True
            if category_match and not category_product_selected:
                category_name = " ".join(category_match.group(1).split()).casefold()

                # A run may begin on the requested category itself. Its self-link is
                # filtered from actionable elements, so recognize the URL directly.
                if not requested_category_url and _is_requested_category_url(observation.url, category_name):
                    requested_category_url = observation.url

                if not requested_category_url:
                    category_link = next(
                        (
                            candidate for candidate in observation.elements
                            if candidate.role == "link"
                            and candidate.href
                            and candidate.text.strip().casefold() == category_name
                            and _is_requested_category_url(
                                urljoin(observation.url, candidate.href), category_name
                            )
                        ),
                        None,
                    )
                    if category_link:
                        requested_category_url = urljoin(observation.url, category_link.href)

                forced_action = None
                if requested_category_url and _normalized_url(observation.url) != _normalized_url(requested_category_url):
                    target = next(
                        (
                            candidate for candidate in observation.elements
                            if candidate.role == "link"
                            and candidate.href
                            and _normalized_url(urljoin(observation.url, candidate.href))
                            == _normalized_url(requested_category_url)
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
                elif requested_category_url and _COMPARISON_GOAL.search(state["goal"]):
                    selection = _comparison_selection(observation, state["goal"])
                    if selection is None:
                        assessment, decision = unresolved_requirement(
                            "goal:completion",
                            state["goal"],
                            reason_code="incomplete_observation",
                            explanation="The listing evidence was not complete enough to compare every product and its displayed price safely.",
                        )
                        return {
                            "outcome": self._outcome(
                                decision.status,
                                "Could not safely compare the complete first-page listing: product links and displayed prices did not match one-to-one. No product was opened; the requested outcome remains unverified.",
                                history=state["history"], heals=state["heals"], started=started,
                                reason_code=decision.reason_code,
                                requirement_results=[assessment],
                                verdict_version=1,
                            ),
                            "listing_comparison": None,
                        }
                    product_link, listing_comparison = selection
                    forced_action = AgentAction(
                        action="click", element_ref=product_link.ref,
                        target_label=product_link.text or None,
                        reasoning="Open the deterministically selected price winner after comparing every captured first-page product.",
                    )
                    category_product_selected = True
                elif requested_category_url and _FIRST_PRODUCT_GOAL.search(state["goal"]):
                    product_link = _first_product_link(observation)
                    if product_link:
                        forced_action = AgentAction(
                            action="click",
                            element_ref=product_link.ref,
                            target_label=product_link.text or None,
                            reasoning="Open the first product link visible in the requested category listing.",
                        )
                        category_product_selected = True
                elif requested_category_url:
                    # The requested category is open; category navigation is complete.
                    category_product_selected = True
                else:
                    # Fail closed rather than letting the model pick a similarly named
                    # product or an unrelated category when the requested one is missing.
                    assessment, decision = unresolved_requirement(
                        "goal:completion",
                        state["goal"],
                        reason_code="missing_evidence",
                        explanation="The current page observation did not establish whether the requested category exists outside the captured actionable elements.",
                    )
                    return {
                        "outcome": self._outcome(
                            decision.status,
                            f"Could not find a link for the requested {category_match.group(1)} category. "
                            "No unrelated page or product was opened; the requested outcome remains unverified.",
                            history=state["history"],
                            heals=state["heals"],
                            started=started,
                            reason_code=decision.reason_code,
                            requirement_results=[assessment],
                            verdict_version=1,
                        ),
                        "category_product_selected": False,
                    }

                if forced_action:
                    return {
                        "plan": [forced_action.model_dump()],
                        "plan_pos": 0,
                        "requested_category_url": requested_category_url,
                        "category_product_selected": category_product_selected,
                        "listing_comparison": listing_comparison,
                        "planning_failures": 0,
                        "llm_ms": 0,
                    }
            # Resolve explicit in-page section destinations from the latest DOM before
            # asking Gemini to infer a link. This is deliberately exact and same-document:
            # it cannot guess a destination or bypass the normal browser/security checks.
            section_link = resolve_section_link(observation, state["goal"])
            if section_link is not None:
                forced_action = AgentAction(
                    action="click",
                    element_ref=section_link.ref,
                    target_label=section_link.text or None,
                    reasoning="Open the exact requested section using its observed same-page anchor link.",
                )
                return {
                    "plan": [forced_action.model_dump()],
                    "plan_pos": 0,
                    "requested_category_url": requested_category_url,
                    "category_product_selected": category_product_selected,
                    "listing_comparison": listing_comparison,
                    "planning_failures": 0,
                    "llm_ms": 0,
                }

            history = [StepRecord.model_validate(h) for h in state["history"]]
            index = state["step_index"] + 1
            verified_facts: dict[str, str] = {}
            if listing_comparison:
                verified_facts["Verified first-page comparison"] = listing_comparison["comparison_text"]
                verified_facts["Complete first-page price table"] = listing_comparison["listing_evidence"]
                verified_facts["Selected product URL"] = listing_comparison["winner_url"]
            if _is_product_detail_url(observation.url) and "star rating" in state["goal"].casefold():
                verified_facts["Star rating"] = await safe_page_star_rating(browser) or "unavailable"
            prompt = build_prompt(
                goal=state["goal"],
                objective_ledger=state.get("task_objectives", []),
                semantic_plan=state.get("semantic_plan", []),
                observation=observation,
                verified_facts=verified_facts,
                application_knowledge=state.get("application_knowledge", {}),
                history=history,
                last_error=state.get("last_error"),
                placeholders=sorted(credentials),
                step_index=index,
                max_steps=max_steps,
                max_actions=batch,
            )
            log_memory(
                "decide.before_llm",
                step=index,
                png_kb=len(box["png"] or b"") // 1024,
                vision=settings.use_vision,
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
                        image_png=box["png"] if settings.use_vision and box["png"] else None,
                        cache=self._cache,
                        cache_ttl=settings.llm_cache_ttl_seconds,
                        cache_namespace=f"{settings.llm_provider}",
                        llm_timeout=settings.llm_timeout_seconds,
                        max_actions=batch,
                    )
                    actions = plan.actions[: max_steps - state["step_index"]]  # never plan past the limit
                    semantic_plan = state.get("semantic_plan", [])
                    returned_task_plan = getattr(plan, "task_plan", None) or []
                    if not semantic_plan and returned_task_plan:
                        semantic_plan = [
                            item.model_dump() if hasattr(item, "model_dump") else item
                            for item in returned_task_plan
                        ]
                    update: dict = {"output": {"task_plan": semantic_plan, "actions": [a.model_dump(exclude_none=True) for a in actions]}}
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
                            "error",
                            f"The agent could not produce a valid action after 3 fresh observations: {str(exc)[:240]}",
                            history=state["history"],
                            heals=state["heals"],
                            started=started,
                            reason_code="harness_error",
                        ),
                        "planning_failures": failures,
                    }
                return {
                    "plan": [],
                    "plan_pos": 0,
                    "planning_failures": failures,
                    "last_error": message,
                    "requested_category_url": requested_category_url,
                    "category_product_selected": category_product_selected,
                }
            return {
                "plan": [a.model_dump() for a in actions],
                "semantic_plan": semantic_plan,
                "plan_pos": 0,
                "planning_failures": 0,
                "requested_category_url": requested_category_url,
                "category_product_selected": category_product_selected,
                "listing_comparison": listing_comparison,
                "llm_ms": int((time.monotonic() - began) * 1000),
            }

        async def dispatch(state: AgentState) -> dict:
            """Hand out the next action of the plan and decide whether it needs a human's approval."""
            position = state["plan_pos"]
            action = AgentAction.model_validate(state["plan"][position])
            # decide() is the only place that plans category / first-product navigation: it runs
            # before the model is asked, on the observation the plan is made from. dispatch() must
            # not rewrite model actions with category navigation: it used the same flag, so it could
            # replace a valid model action (even `done`) and, for later actions of a multi-action
            # plan, it worked from a stale observation.
            #
            # Only guard kept: a task that starts on a category listing without an explicit
            # category objective must not `navigate` away; open the first product instead.
            goal = state["goal"]
            current_url = state["observation"]["url"]
            # Never reload the page when the planner repeats the exact current URL.
            # Reloads can reset forms, scroll position, and client-side application state.
            if (
                action.action == "navigate"
                and action.value
                and _normalized_url(urljoin(current_url, action.value)) == _normalized_url(current_url)
            ):
                repeats = state.get("repeat_replans", 0) + 1
                if repeats > 2:
                    assessment, decision = unresolved_requirement(
                        "goal:completion",
                        state["goal"],
                        reason_code="budget_exhausted",
                        explanation="Repeated navigation to the already-open page exhausted the bounded replanning budget without verifying the goal.",
                    )
                    return {
                        "outcome": self._outcome(
                            decision.status,
                            "Stopped after repeated attempts to navigate to the page already open. The goal could not be advanced safely and remains unverified.",
                            history=state["history"],
                            heals=state["heals"],
                            started=started,
                            reason_code=decision.reason_code,
                            requirement_results=[assessment],
                            verdict_version=1,
                        ),
                        "repeat_replans": repeats,
                    }
                return {
                    "plan": [],
                    "plan_pos": 0,
                    "last_error": (
                        "Skipped a redundant navigation because the browser is already at "
                        "the requested URL. Continue with the next unfinished objective "
                        "using the current page."
                    ),
                    "repeat_replans": repeats,
                }
            if (
                position == 0  # later actions of a plan were not planned from the page now open
                and action.action == "navigate"
                and _FIRST_PRODUCT_GOAL.search(goal)
                and "/category/" in urlparse(current_url).path.lower()
            ):
                first_product = _first_product_link(Observation.model_validate(state["observation"]))
                if first_product:
                    action = AgentAction(
                        action="click",
                        element_ref=first_product.ref,
                        target_label=first_product.text or None,
                        reasoning="Open the first product link visible in the current category listing.",
                    )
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
                    assessment = RequirementAssessment(
                        requirement_id="goal:completion",
                        requirement=state["goal"],
                        verdict="undetermined",
                        reason_code="budget_exhausted",
                        explanation="The agent exhausted its bounded replans without advancing the observed page state.",
                    )
                    decision = resolve_verdict([assessment])
                    update["outcome"] = self._outcome(
                        decision.status,
                        "Stopped after repeated duplicate actions despite fresh observations. "
                        "The requirement remains unverified.",
                        history=state["history"],
                        heals=state["heals"],
                        started=started,
                        reason_code=decision.reason_code,
                        requirement_results=[assessment],
                        verdict_version=1,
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
            assessment, decision = unresolved_requirement(
                "goal:completion",
                state["goal"],
                reason_code="approval_rejected",
                explanation="A human reviewer declined or did not approve a consequential action; no website failure was established.",
            )
            return {
                "outcome": self._outcome(
                    decision.status,
                    "Stopped: a reviewer rejected the action, or nobody answered in time. The requested outcome remains unverified.",
                    history=state["history"],
                    heals=state["heals"],
                    started=started,
                    reason_code=decision.reason_code,
                    requirement_results=[assessment],
                    verdict_version=1,
                )
            }

        async def act(state: AgentState) -> dict:
            action = AgentAction.model_validate(state["action"])
            element = self._element(state, action)
            try:
                value = substitute_placeholders(action.value, credentials) if action.value else None
                set_action_step = getattr(browser, "set_action_step", None)
                if set_action_step is not None:
                    set_action_step(state["step_index"])
                await rec.event("action_intent", {
                    "step_index": state["step_index"],
                    "action": action.action,
                    "element_ref": action.element_ref,
                    "source_url": state["observation"]["url"],
                    "target_label": element.text[:160] if element else "",
                })
                with self._tracer.span("act", metadata={"step": state["step_index"], "action": action.action}):
                    result = await browser.perform(action, element, value)
                    log_memory("act.after", step=state["step_index"], action=action.action)
            except ActionOutcomeUnknown as exc:
                message = redact(str(exc), credentials)
                screenshot_url = await capture_step_screenshot(state["step_index"], state["screenshot_url"])
                step = self._step(state, action, element, "inconclusive", error=message)
                step = step.model_copy(update={"screenshot_url": screenshot_url, "url": browser.url})
                history = state["history"] + [step.model_dump()]
                await rec.step(step)
                await rec.event("action_outcome_unknown", {
                    "step_index": state["step_index"], "action": action.action,
                    "reason_code": "ACTION_OUTCOME_UNKNOWN",
                })
                return {
                    "history": history,
                    "outcome": self._outcome(
                        "inconclusive", message, history=history,
                        heals=state["heals"], started=started,
                        reason_code="ACTION_OUTCOME_UNKNOWN",
                    ),
                    "act_error": None,
                }
            except (ActionError, PlaceholderError) as exc:
                return {"act_error": redact(str(exc), credentials)}
            healed = result.fallback_used or state["failures_in_row"] > 0
            screenshot_url = await capture_step_screenshot(state["step_index"], state["screenshot_url"])
            step = self._step(
                state,
                action,
                element,
                "ok",
                locator_used=result.locator_used,
                healed=healed,
                action_verified=getattr(result, "verified", None),
                verification_summary=getattr(result, "verification", None),
            )
            step = step.model_copy(update={"screenshot_url": screenshot_url, "url": browser.url})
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
                assessment, decision = unresolved_requirement(
                    "goal:completion",
                    state["goal"],
                    reason_code="budget_exhausted",
                    explanation="The browser agent exhausted its bounded recovery attempts without independently establishing the requested outcome.",
                )
                update["outcome"] = self._outcome(
                    decision.status,
                    f"Agent could not recover after {failures} failed attempts: {error}. The website outcome remains unverified.",
                    history=history,
                    heals=state["heals"],
                    started=started,
                    reason_code=decision.reason_code,
                    requirement_results=[assessment],
                    verdict_version=1,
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
                read_only = is_read_only_goal(state["goal"])
                evidence = verified_evidence(
                    action.evidence, page_text, self._start_text,
                    page_title=page_title, start_title=self._start_title,
                    allow_existing=read_only,
                )
            report_error = None
            verifier_applicable = False
            navigation_result = None
            product_retrieval = _is_single_product_report_goal(state["goal"])
            if action.action == "done" and product_retrieval:
                verifier_applicable = True
                listing_texts = [
                    item.get("text", "") for item in state.get("page_evidence", [])
                    if "/category/" in urlparse(item.get("url", "")).path.lower()
                ]
                if state.get("listing_comparison"):
                    listing_texts = [state["listing_comparison"]["listing_evidence"]]
                page_star_rating = (
                    await safe_page_star_rating(browser)
                    if "star rating" in state["goal"].casefold()
                    else None
                )
                report_error = verify_product_report(
                    action.summary, page_text, page_url,
                    goal=state["goal"], listing_texts=listing_texts,
                    page_star_rating=page_star_rating,
                )
                if report_error is None:
                    evidence = product_report_evidence(action.summary, page_text)
            elif action.action == "done" and is_catalogue_inventory_goal(state["goal"]):
                verifier_applicable = True
                observation = Observation.model_validate(state["observation"])
                report_error = verify_catalogue_inventory_report(action.summary, observation)
                if report_error is None:
                    first_url = state.get("page_evidence", [{}])[0].get("url", page_url)
                    if page_url.rstrip("/") != first_url.rstrip("/"):
                        report_error = "The catalogue inventory task changed pages; the first-page URL was not preserved."
                    else:
                        evidence = catalogue_inventory_evidence(observation)
                        if evidence is None:
                            report_error = "The verified catalogue inventory has no complete title evidence in the captured DOM."
            elif action.action == "done" and is_table_inventory_goal(state["goal"]):
                verifier_applicable = True
                observation = Observation.model_validate(state["observation"])
                report_error = verify_table_inventory_report(action.summary, observation)
                if report_error is None:
                    evidence = table_inventory_evidence(observation)
                    if evidence is None:
                        report_error = "The verified table inventory has no usable header evidence."
            elif action.action == "done" and is_read_only_goal(state["goal"]) and re.search(
                r"\b(?:inputs?|text\s+fields?|form\s+fields?|form\s+controls?|buttons?)\b",
                state["goal"],
                re.IGNORECASE,
            ):
                verifier_applicable = True
                report_error = verify_read_only_report(
                    action.summary, Observation.model_validate(state["observation"]), state["goal"]
                )

            elif action.action == "done":
                navigation_result = verify_navigation_goal(
                    state["goal"],
                    url=page_url,
                    title=page_title,
                    visible_text=page_text,
                    structures=Observation.model_validate(state["observation"]).structures,
                    action_events=state.get("history", []),
                )
                if navigation_result.applicable:
                    verifier_applicable = True
                    report_error = navigation_result.error
                    if navigation_result.passed:
                        evidence = navigation_result.evidence

            error = None
            if action.action == "done":
                if report_error:
                    error = report_error
                elif evidence is None:
                    error = "Completion was not verified against an independent harness check."
                evidence_ref = (
                    f"run:{self._run_id or 'local'}:step:{state['step_index']}:page_snapshot"
                    if navigation_result and navigation_result.passed and evidence is not None
                    else (
                        f"run:{self._run_id or 'local'}:step:{state['step_index']}:screenshot:{state['screenshot_url']}"
                        if verifier_applicable and report_error is None and evidence is not None else None
                    )
                )
                assessment, decision = assess_completion(
                    "goal:completion",
                    state["goal"],
                    verifier_applicable=verifier_applicable,
                    verifier_error=report_error,
                    evidence_ref=evidence_ref,
                )
                if navigation_result and navigation_result.passed and evidence_ref:
                    objective_ledger = finalize_navigation_objectives(
                        state.get("task_objectives", []), evidence_ref=evidence_ref
                    )
                    final_objective = objective_ledger[-1] if objective_ledger else None
                    objective_assessments = [
                        RequirementAssessment(
                            requirement_id=final_objective["id"],
                            requirement=final_objective["description"],
                            verdict="supported",
                            evidence_refs=final_objective["evidence_refs"],
                            explanation="The final navigation destination matched an explicit page-title or section-heading check.",
                        )
                    ] if final_objective else [assessment]
                    decision = resolve_verdict(objective_assessments)
                else:
                    objective_ledger = finalize_objective_ledger(
                        state.get("task_objectives", []),
                        supported=decision.status == "passed",
                        evidence_ref=evidence_ref,
                        reason=error or assessment.explanation,
                    )
                    objective_assessments = [
                        RequirementAssessment(
                            requirement_id=item["id"],
                            requirement=item["description"],
                            verdict="supported" if item["status"] == "supported" else "undetermined",
                            evidence_refs=item.get("evidence_refs", []),
                            reason_code=None if item["status"] == "supported" else (decision.reason_code or "missing_evidence"),
                            explanation=(
                                "The complete objective ledger was accepted by the independent harness verifier."
                                if item["status"] == "supported"
                                else item.get("reason", "Objective was not independently verified.")
                            ),
                        )
                        for item in objective_ledger
                    ]
                    if objective_assessments:
                        decision = resolve_verdict(objective_assessments)
                step = self._step(
                    state, action, None, "ok" if decision.status == "passed" else "inconclusive",
                    evidence=evidence, error=error,
                )
                await rec.step(step)
                history = state["history"] + [step.model_dump()]
                summary = action.summary or "Goal achieved"
                if decision.status == "inconclusive":
                    reason = error or "No independent harness verifier is registered for this goal."
                    summary = (
                        f"{action.summary or 'The agent completed its proposed steps.'}\n\n"
                        f"Verification: INCONCLUSIVE — {reason}"
                    )
                outcome = self._outcome(
                    decision.status,
                    summary,
                    history=history,
                    heals=state["heals"],
                    started=started,
                    reason_code=decision.reason_code,
                    requirement_results=objective_assessments or [assessment],
                    verdict_version=1,
                )
                return {"history": history, "task_objectives": objective_ledger, "outcome": outcome}

            bug = BugInfo(title=action.bug_title or "", expected=action.expected or "", actual=action.actual or "")
            step = self._step(
                state, action, None, "inconclusive",
                error="The agent reported a possible issue; no independent verifier confirmed a violation.",
            )
            await rec.step(step)
            history = state["history"] + [step.model_dump()]
            assessment, decision = assess_completion(
                "goal:completion",
                state["goal"],
                verifier_applicable=False,
                verifier_error=None,
                evidence_ref=None,
            )
            outcome = self._outcome(
                decision.status,
                f"Possible issue reported by the agent: {bug.title}. Independent verification is required.",
                history=history,
                heals=state["heals"],
                started=started,
                bug=bug,
                reason_code=decision.reason_code,
                requirement_results=[assessment],
                verdict_version=1,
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
