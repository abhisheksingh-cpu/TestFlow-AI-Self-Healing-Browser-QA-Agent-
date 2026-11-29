"""Turn raw LLM text into a validated plan of actions (Day 1 logic, hardened).

Flow: cache lookup -> call LLM (with timeout) -> validate -> on error, retry with the error
message -> cache ONLY replies that passed validation.

A reply may be {"actions": [...]} (several actions) or a single action object (older format).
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
    """The reply is not usable: bad JSON, too many actions, or an element that is not on the page."""


def _strip_fences(raw: str) -> str:
    """Some models wrap JSON in ```json fences even when told not to."""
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
    else:  # a single action object is still accepted
        plan = AgentPlan(actions=[AgentAction.model_validate(data)])
    if len(plan.actions) > max_actions:
        raise InvalidActionError(f"too many actions ({len(plan.actions)}); return at most {max_actions}")
    for action in plan.actions:
        if action.element_ref is not None and observation.element(action.element_ref) is None:
            raise InvalidActionError(f"element_ref {action.element_ref} does not exist on this page")
    return plan


def _describe(exc: Exception) -> str:
    """Short, LLM-readable description of what was wrong."""
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'reply'}: {e['msg']}" for e in exc.errors())[:400]
    return str(exc)[:400]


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
                pass  # stale entry (page changed?) -> ask the LLM again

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
            # Tell the model exactly what was wrong; do not grow the prompt on every retry.
            attempt_prompt = (
                f"{prompt}\n\nYour previous reply was invalid: {last_problem}\nReply again with corrected JSON only."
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
