"""Turn raw LLM text into a validated plan of actions.

Flow: cache lookup -> call LLM -> validate against the current observation -> retry with
page-specific feedback -> cache ONLY replies that passed validation.
"""
import asyncio
import hashlib
import json
import logging
from typing import Any

from pydantic import ValidationError

from app.cache import Cache
from app.llm.base import LLMClient, LLMError
from app.models.agent import AgentAction, AgentPlan, Observation

logger = logging.getLogger(__name__)

MAX_RETRIES = 2


class ActionParseError(Exception):
    """The LLM never produced a valid action."""


class InvalidActionError(ValueError):
    """The reply is not usable: bad JSON, too many actions, or an element not on the page."""


def _strip_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        text = text.rsplit("```", 1)[0]
    return text.strip()


def _validate_plan(
    raw: str,
    observation: Observation,
    max_actions: int,
    expected_task_plan: list[dict] | None = None,
) -> AgentPlan:
    try:
        data = json.loads(_strip_fences(raw))
    except json.JSONDecodeError as exc:
        raise InvalidActionError(f"reply is not valid JSON ({exc.msg})") from exc
    if isinstance(data, dict) and "actions" in data:
        plan = AgentPlan.model_validate(data)
    elif isinstance(data, dict) and "action" in data:
        plan = AgentPlan(
            actions=[AgentAction.model_validate({key: value for key, value in data.items() if key != "task_plan"})],
            task_plan=data.get("task_plan", []),
        )
    else:
        plan = AgentPlan(actions=[AgentAction.model_validate(data)])
    if expected_task_plan:
        returned_task_plan = [item.model_dump() for item in plan.task_plan]
        if returned_task_plan and returned_task_plan != expected_task_plan:
            raise InvalidActionError(
                "semantic task_plan changed during the run; preserve the original objectives and criteria"
            )
        if not returned_task_plan:
            plan = AgentPlan(actions=plan.actions, task_plan=expected_task_plan)
    if len(plan.actions) > max_actions:
        raise InvalidActionError(f"too many actions ({len(plan.actions)}); return at most {max_actions}")
    resolved_actions = []
    for action in plan.actions:
        if action.element_ref is not None and observation.element(action.element_ref) is None:
            action = _resolve_element_by_label(action, observation)
            if action is None:
                raise InvalidActionError(
                    f"element_ref {plan.actions[len(resolved_actions)].element_ref} does not exist on this page"
                )
        resolved_actions.append(action)
    return AgentPlan(actions=resolved_actions, task_plan=plan.task_plan)


def _resolve_element_by_label(action: AgentAction, observation: Observation) -> AgentAction | None:
    """Rebind a stale numeric ref only through a strong, unique semantic match.

    Exact accessible-name matches win. Conservative token overlap handles harmless
    wording changes (for example, "Search field" vs "Search") while refusing ties.
    Positional and bounding-box-only guesses are deliberately never accepted.
    """
    if action.action not in ("click", "type", "hover"):
        return None

    def normalized(value: str) -> str:
        import re
        return " ".join(re.findall(r"[\w]+", (value or "").casefold()))

    def compatible(element: Any) -> bool:
        if action.action == "type":
            return element.role in ("input", "select")
        if action.action == "hover":
            return element.role in ("button", "link")
        return element.role in ("button", "link")

    def labels(element: Any) -> set[str]:
        return {
            normalized(value)
            for value in (
                element.accessible_name,
                element.text,
                element.placeholder,
                element.description,
            )
            if normalized(value)
        }

    target = normalized(action.target_label or "")
    if target:
        target_tokens = set(target.split())
        ranked: list[tuple[float, Any]] = []
        for element in observation.elements:
            if not compatible(element):
                continue
            best = 0.0
            for label in labels(element):
                if label == target:
                    best = max(best, 1.0)
                    continue
                label_tokens = set(label.split())
                if not label_tokens or not target_tokens:
                    continue
                overlap = len(label_tokens & target_tokens)
                precision = overlap / len(label_tokens)
                recall = overlap / len(target_tokens)
                # Prefer labels whose complete meaning is contained in the requested target.
                score = (0.75 * precision) + (0.25 * recall)
                if target in label or label in target:
                    score = max(score, 0.88)
                best = max(best, score)
            if best >= 0.78:
                ranked.append((best, element))

        ranked.sort(key=lambda item: item[0], reverse=True)
        if not ranked:
            return None
        # A near-tie is ambiguous: let the normal fresh-observation/LLM path decide.
        if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.12:
            return None
        return action.model_copy(update={"element_ref": ranked[0][1].ref})

    # Compatibility path for older model replies: accept an exact current semantic
    # label only when it is explicitly named in the model's reasoning/value.
    import re
    context = " ".join(part for part in (action.reasoning, action.value or "") if part).casefold()
    matches = []
    for element in observation.elements:
        if not compatible(element):
            continue
        for label in labels(element):
            if len(label) < 2:
                continue
            pattern = rf"(?<![\w]){re.escape(label)}(?![\w])"
            if re.search(pattern, context):
                matches.append(element)
                break
    if len(matches) != 1:
        return None
    return action.model_copy(update={"element_ref": matches[0].ref})
def _describe(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'reply'}: {e['msg']}" for e in exc.errors()
        )[:400]
    return str(exc)[:400]


def _retry_context(observation: Observation) -> str:
    """List valid element refs without repeating labels already present in the base prompt."""
    if not observation.elements:
        return (
            "Available element references: none. "
            "For navigate, press_key, done, and report_bug, use null element_ref."
        )

    refs = ", ".join(str(element.ref) for element in observation.elements)
    return (
        f"Valid element_ref values on the current page: {refs}. "
        "Use only these numbers; never reuse an ID from another page. "
        "For navigate, press_key, done, and report_bug, use null element_ref."
    )


def _cache_key(namespace: str, prompt: str, image_png: bytes | None) -> str:
    digest = hashlib.sha256(namespace.encode() + prompt.encode() + (image_png or b"")).hexdigest()
    return f"llm:{digest}"


async def get_next_plan(
    prompt: str,
    observation: Observation,
    llm: LLMClient,
    *,
    image_png: bytes | None = None,
    cache: Cache | None = None,
    cache_ttl: int = 3600,
    cache_namespace: str = "",
    llm_timeout: int = 30,
    max_retries: int = MAX_RETRIES,
    max_actions: int = 1,
    expected_task_plan: list[dict] | None = None,
) -> AgentPlan:
    key = _cache_key(cache_namespace, prompt, image_png)
    if cache is not None:
        cached = await cache.get(key)
        if cached:
            try:
                return _validate_plan(cached, observation, max_actions, expected_task_plan)
            except (ValidationError, InvalidActionError):
                pass  # stale or invalid cache entry: ask the LLM again

    attempt_prompt = prompt
    last_problem = ""
    for attempt in range(max_retries + 1):
        logger.info(
            "llm_attempt attempt=%d/%d prompt_chars=%d has_image=%s",
            attempt + 1,
            max_retries + 1,
            len(attempt_prompt),
            image_png is not None,
        )
        try:
            raw = await asyncio.wait_for(llm.complete(attempt_prompt, image_png), llm_timeout)
        except TimeoutError as exc:
            raise LLMError(f"LLM call timed out after {llm_timeout}s") from exc
        try:
            plan = _validate_plan(raw, observation, max_actions, expected_task_plan)
        except (ValidationError, InvalidActionError) as exc:
            last_problem = _describe(exc)
            logger.warning(
                "llm_attempt_invalid attempt=%d reason=%s", attempt + 1, last_problem
            )
            attempt_prompt = (
                f"{prompt}\n\nYour previous reply was invalid: {last_problem}\n"
                f"{_retry_context(observation)}\n"
                "Return corrected JSON only. Preserve the requested task; correct the invalid field."
            )
            continue
        if cache is not None:
            await cache.set(key, raw, cache_ttl)
        return plan
    raise ActionParseError(f"LLM did not return a valid action: {last_problem}")


async def get_next_action(prompt: str, observation: Observation, llm: LLMClient, **kwargs: Any) -> AgentAction:
    """The single-action form (kept for simple callers and the Day 1 tests)."""
    plan = await get_next_plan(prompt, observation, llm, max_actions=1, **kwargs)
    return plan.actions[0]
