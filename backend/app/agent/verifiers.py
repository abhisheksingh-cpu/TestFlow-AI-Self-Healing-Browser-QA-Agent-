"""Deterministic, version-pinned verifiers for confirmed acceptance checks.

Verifiers consume only a bounded harness snapshot. They never receive agent
reasoning, summaries, or free-form completion claims. Target resolution is
strict: zero or multiple matches are undetermined, never guessed.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Literal
from urllib.parse import urlsplit

from app.agent.contracts import RequirementEvidenceLink, VerifierCheck

VerifierVerdict = Literal["supported", "contradicted", "undetermined"]


@dataclass(frozen=True)
class VerifierResult:
    verdict: VerifierVerdict
    reason_code: str
    explanation: str


@dataclass(frozen=True)
class VerifierDefinition:
    verifier_id: str
    version: str
    evaluate: Callable[[dict[str, Any], dict[str, Any], Any], VerifierResult]


def _undetermined(reason: str, explanation: str) -> VerifierResult:
    return VerifierResult("undetermined", reason, explanation)


def _compare(actual: Any, expected: Any) -> VerifierResult:
    if actual == expected:
        return VerifierResult("supported", "check_matched", "The observed value matched the confirmed expectation.")
    return VerifierResult("contradicted", "check_mismatch", "The observed value did not match the confirmed expectation.")


def _page_url(params: dict[str, Any], snapshot: dict[str, Any], expected: Any) -> VerifierResult:
    if not isinstance(expected, str) or not expected:
        return _undetermined("invalid_expected_value", "The URL verifier requires a non-empty expected string.")
    actual = snapshot.get("url")
    if not isinstance(actual, str):
        return _undetermined("missing_observation", "The browser snapshot has no URL.")
    mode = params.get("match", "exact")
    if mode == "exact":
        return _compare(actual, expected)
    if mode == "origin":
        left, right = urlsplit(actual), urlsplit(expected)
        if not left.scheme or not left.netloc or not right.scheme or not right.netloc:
            return _undetermined("invalid_url", "Both observed and expected URLs must be absolute.")
        return _compare((left.scheme.lower(), left.netloc.lower()), (right.scheme.lower(), right.netloc.lower()))
    if mode == "path":
        left, right = urlsplit(actual), urlsplit(expected)
        return _compare(left.path.rstrip("/") or "/", right.path.rstrip("/") or "/")
    return _undetermined("invalid_verifier_parameters", "URL match mode must be exact, origin, or path.")


def _page_title(params: dict[str, Any], snapshot: dict[str, Any], expected: Any) -> VerifierResult:
    if not isinstance(expected, str) or not expected:
        return _undetermined("invalid_expected_value", "The title verifier requires a non-empty expected string.")
    actual = snapshot.get("title")
    if not isinstance(actual, str):
        return _undetermined("missing_observation", "The browser snapshot has no document title.")
    mode = params.get("match", "contains")
    if mode == "exact":
        matched = actual == expected
    elif mode == "contains":
        matched = expected.casefold() in actual.casefold()
    else:
        return _undetermined("invalid_verifier_parameters", "Title match mode must be exact or contains.")
    return _compare(matched, True)


def _page_text(params: dict[str, Any], snapshot: dict[str, Any], expected: Any) -> VerifierResult:
    if not isinstance(expected, str) or not expected.strip():
        return _undetermined("invalid_expected_value", "The text verifier requires a non-empty expected string.")
    actual = snapshot.get("visible_text")
    if not isinstance(actual, str):
        return _undetermined("missing_observation", "The browser snapshot has no visible text.")
    mode = params.get("match", "contains")
    if mode == "exact":
        matched = actual.strip() == expected.strip()
    elif mode == "contains":
        matched = expected.casefold() in actual.casefold()
    else:
        return _undetermined("invalid_verifier_parameters", "Text match mode must be exact or contains.")
    return _compare(matched, True)


def _page_content(params: dict[str, Any], snapshot: dict[str, Any], expected: Any) -> VerifierResult:
    """Verify that the final page contains a substantive visible content body."""
    if expected is not True:
        return _undetermined("invalid_expected_value", "The page-content verifier expects true.")
    actual = snapshot.get("visible_text")
    if not isinstance(actual, str):
        return _undetermined("missing_observation", "The browser snapshot has no visible text.")
    normalized = [line.strip() for line in actual.splitlines() if line.strip()]
    min_chars = params.get("min_chars", 80)
    min_lines = params.get("min_lines", 2)
    if (
        not isinstance(min_chars, int) or isinstance(min_chars, bool) or min_chars < 1
        or not isinstance(min_lines, int) or isinstance(min_lines, bool) or min_lines < 1
    ):
        return _undetermined("invalid_verifier_parameters", "Content thresholds must be positive integers.")
    matched = len(" ".join(normalized)) >= min_chars and len(normalized) >= min_lines
    return _compare(matched, True)


def _action_executed(params: dict[str, Any], snapshot: dict[str, Any], expected: Any) -> VerifierResult:
    """Verify an action from harness-recorded successful browser execution, never from an LLM plan."""
    if expected is not True:
        return _undetermined("invalid_expected_value", "The action verifier expects true.")
    action = params.get("action")
    target_label = params.get("target_label")
    target_roles = params.get("target_roles", [])
    if action != "click" or not isinstance(target_label, str) or not target_label.strip():
        return _undetermined("invalid_verifier_parameters", "Action checks require a click and an exact target label.")
    if not isinstance(target_roles, list) or any(role not in {"link", "button"} for role in target_roles):
        return _undetermined("invalid_verifier_parameters", "Target roles must be link or button.")
    events = snapshot.get("action_events")
    if not isinstance(events, list):
        return _undetermined("missing_observation", "The harness has no recorded action execution history.")
    candidates = [
        item for item in events
        if isinstance(item, dict)
        and item.get("action") == action
        and item.get("target_label") == target_label
        and (not target_roles or item.get("target_role") in target_roles)
    ]
    successful = [item for item in candidates if item.get("status") == "ok"]
    if len(successful) == 1:
        expected_path = params.get("result_path")
        if expected_path is not None:
            if not isinstance(expected_path, str) or not expected_path.startswith("/"):
                return _undetermined("invalid_verifier_parameters", "The expected click destination must be an absolute path.")
            result_url = successful[0].get("result_url")
            if not isinstance(result_url, str) or not result_url:
                return _undetermined("action_destination_unobserved", "The browser did not record the URL after the click.")
            actual_path = urlsplit(result_url).path.rstrip("/") or "/"
            wanted_path = expected_path.rstrip("/") or "/"
            if actual_path != wanted_path:
                return VerifierResult("contradicted", "action_destination_mismatch", "The successful click did not land on the confirmed destination path.")
        return VerifierResult("supported", "action_execution_recorded", "The harness recorded exactly one successful click on the confirmed target and destination.")
    if len(successful) > 1:
        return _undetermined("action_execution_ambiguous", "Multiple successful executions matched the same action target.")
    if any(item.get("status") == "inconclusive" for item in candidates):
        return _undetermined("action_outcome_unknown", "The browser could not establish whether the matching action completed.")
    if candidates:
        return VerifierResult("contradicted", "action_not_successful", "The matching action was recorded but did not complete successfully.")
    return _undetermined("action_not_observed", "No matching action execution record is available in this run.")


def _resolve_element(params: dict[str, Any], snapshot: dict[str, Any]) -> tuple[dict[str, Any] | None, VerifierResult | None]:
    role = params.get("role")
    name = params.get("accessible_name")
    container = params.get("container")
    if not isinstance(role, str) or not role.strip() or not isinstance(name, str) or not name.strip():
        return None, _undetermined(
            "invalid_target_descriptor",
            "Element checks require an exact semantic role and accessible name.",
        )
    elements = snapshot.get("elements")
    if not isinstance(elements, list):
        return None, _undetermined("missing_observation", "The browser snapshot has no element inventory.")
    matches = []
    for item in elements:
        if not isinstance(item, dict):
            continue
        item_role = item.get("semantic_role") or item.get("role")
        item_name = item.get("accessible_name") or item.get("text")
        if item_role != role or item_name != name:
            continue
        if container is not None and item.get("context") != container:
            continue
        matches.append(item)
    if not matches:
        return None, _undetermined("target_not_found", "No element matched the confirmed role, name, and container.")
    if len(matches) != 1:
        return None, _undetermined("target_ambiguous", "More than one element matched the confirmed target descriptor.")
    return matches[0], None


def _element_text(params: dict[str, Any], snapshot: dict[str, Any], expected: Any) -> VerifierResult:
    if not isinstance(expected, str) or not expected:
        return _undetermined("invalid_expected_value", "The element text verifier requires a non-empty expected string.")
    element, error = _resolve_element(params, snapshot)
    if error:
        return error
    actual = element.get("text_content")
    if not isinstance(actual, str):
        actual = element.get("text")
    if not isinstance(actual, str):
        return _undetermined("missing_observation", "The matched element has no captured text.")
    mode = params.get("match", "contains")
    if mode == "exact":
        matched = actual.strip() == expected.strip()
    elif mode == "contains":
        matched = expected.casefold() in actual.casefold()
    else:
        return _undetermined("invalid_verifier_parameters", "Element text match mode must be exact or contains.")
    return _compare(matched, True)


def _element_state(params: dict[str, Any], snapshot: dict[str, Any], expected: Any) -> VerifierResult:
    state_key = params.get("state_key")
    allowed = {"checked", "selected", "expanded", "pressed", "required", "readonly", "value"}
    if state_key not in allowed:
        return _undetermined("invalid_verifier_parameters", "Element state key is not supported.")
    element, error = _resolve_element(params, snapshot)
    if error:
        return error
    state = element.get("state")
    if not isinstance(state, dict) or state_key not in state or state[state_key] is None:
        return _undetermined("state_not_observed", "The browser did not expose the requested element state.")
    return _compare(state[state_key], expected)


_DEFINITIONS = (
    VerifierDefinition("page.url", "1", _page_url),
    VerifierDefinition("page.title", "1", _page_title),
    VerifierDefinition("page.text", "1", _page_text),
    VerifierDefinition("page.content", "1", _page_content),
    VerifierDefinition("action.executed", "1", _action_executed),
    VerifierDefinition("element.text", "2", _element_text),
    VerifierDefinition("element.state", "1", _element_state),
)
_REGISTRY = {(item.verifier_id, item.version): item for item in _DEFINITIONS}
REGISTRY_VERSION = "3"


def is_registered_verifier(verifier_id: str, version: str) -> bool:
    """Return whether this exact verifier implementation is available."""
    return (verifier_id, version) in _REGISTRY


def evaluate_verifier(check: VerifierCheck, snapshot: dict[str, Any]) -> VerifierResult:
    """Evaluate a typed check against one immutable harness snapshot."""
    definition = _REGISTRY.get((check.verifier_id, check.verifier_version))
    if definition is None:
        return _undetermined("unsupported_verifier", "The requested verifier ID/version is not registered.")
    try:
        params = json.loads(check.parameters_json)
        expected = json.loads(check.expected_json) if check.expected_json is not None else None
    except (TypeError, json.JSONDecodeError):
        return _undetermined("invalid_verifier_parameters", "Verifier parameters or expected value are invalid JSON.")
    if not isinstance(params, dict):
        return _undetermined("invalid_verifier_parameters", "Verifier parameters must be a JSON object.")
    try:
        return definition.evaluate(params, snapshot, expected)
    except (KeyError, TypeError, ValueError):
        return _undetermined("invalid_observation", "The browser snapshot did not contain valid data for this check.")


def assess_requirement(
    *,
    requirement_id: str,
    evidence_id: str,
    check: VerifierCheck,
    snapshot: dict[str, Any],
    assessed_at: str,
) -> RequirementEvidenceLink:
    """Create an append-only requirement assessment from a registered verifier result."""
    result = evaluate_verifier(check, snapshot)
    return RequirementEvidenceLink(
        requirement_id=requirement_id,
        evidence_id=evidence_id,
        verifier_id=check.verifier_id,
        verifier_version=check.verifier_version,
        verdict=result.verdict,
        reason_code=result.reason_code,
        assessed_at=assessed_at,
    )
