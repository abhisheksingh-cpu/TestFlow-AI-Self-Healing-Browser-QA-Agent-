"""Turn raw LLM text into a validated plan of actions.

Flow: cache lookup -> call LLM -> validate against the current observation -> retry with
page-specific feedback -> cache ONLY replies that passed validation.
"""
import asyncio
import hashlib
import json
from typing import Any

from pydantic import ValidationError

from app.cache import Cache
from app.llm.base import LLMClient, LLMError
from app.models.agent import AgentAction, AgentPlan, Observation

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


def _validate_plan(raw: str, observation: Observation, max_actions: int) -> AgentPlan:
    try:
        data = json.loads(_strip_fences(raw))
    except json.JSONDecodeError as exc:
        raise InvalidActionError(f"reply is not valid JSON ({exc.msg})") from exc
    if isinstance(data, dict) and "actions" in data:
        plan = AgentPlan.model_validate(data)
    else:
        plan = AgentPlan(actions=[AgentAction.model_validate(data)])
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
    return AgentPlan(actions=resolved_actions)


def _resolve_element_by_label(action: AgentAction, observation: Observation) -> AgentAction | None:
    """Recover a stale/guessed numeric ref only when the model's own text uniquely names an element.

    Never map an invalid ID by position. A unique visible label must appear as a whole phrase
    in the model's reasoning or value; ambiguous and weak matches remain invalid and trigger
    the normal re-observation/retry path.
    """
    if action.action not in ("click", "type"):
        return None
    import re

    # Prefer the model's dedicated target field. It must exactly identify one current
    # visible label; never infer a target from the stale numeric reference itself.
    target = " ".join((action.target_label or "").split()).strip().casefold()
    if target:
        matches = [
            element for element in observation.elements
            if " ".join(element.text.split()).strip().casefold() == target
        ]
        if len(matches) == 1:
            return action.model_copy(update={"element_ref": matches[0].ref})
        return None

    # Backward-compatible recovery for providers that have not emitted target_label yet:
    # only accept an exact visible label explicitly named in reasoning/value.
    context = " ".join(part for part in (action.reasoning, action.value or "") if part).casefold()
    matches = []
    for element in observation.elements:
        label = " ".join(element.text.split()).strip()
        if len(label) < 2:
            continue
        pattern = rf"(?<![\w]){re.escape(label.casefold())}(?![\w])"
        if re.search(pattern, context):
            matches.append(element)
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
    """Give the model the exact element IDs valid for this observation."""
    if not observation.elements:
        available = "(none)"
    else:
        available = "\n".join(
            f"- {element.ref}: {element.role} — {element.text[:100]}"
            for element in observation.elements
        )
    return (
        "CURRENT PAGE ELEMENT REFERENCES (authoritative for this retry):\n"
        f"{available}\n"
        "Use only an exact integer reference from this list for click/type actions. "
        "Never reuse a reference from an earlier page or guess a number. "
        "For actions that do not target an element (navigate, press_key, done, report_bug), "
        "set element_ref to null. If the required target is not listed, re-observe by choosing "
        "a safe non-element action or explain that no suitable element is available; do not invent a reference."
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
) -> AgentPlan:
    key = _cache_key(cache_namespace, prompt, image_png)
    if cache is not None:
        cached = await cache.get(key)
        if cached:
            try:
                return _validate_plan(cached, observation, max_actions)
            except (ValidationError, InvalidActionError):
                pass  # stale or invalid cache entry: ask the LLM again

    attempt_prompt = prompt
    last_problem = ""
    for _ in range(max_retries + 1):
        try:
            raw = await asyncio.wait_for(llm.complete(attempt_prompt, image_png), llm_timeout)
        except TimeoutError as exc:
            raise LLMError(f"LLM call timed out after {llm_timeout}s") from exc
        try:
            plan = _validate_plan(raw, observation, max_actions)
        except (ValidationError, InvalidActionError) as exc:
            last_problem = _describe(exc)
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
