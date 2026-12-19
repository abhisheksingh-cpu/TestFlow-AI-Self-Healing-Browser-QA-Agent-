"""Deterministic final-destination checks for explicit navigation goals."""
from __future__ import annotations

import json
from dataclasses import dataclass

from app.agent.contracts import VerifierCheck
from app.agent.requirement_extractor import extract_requirements
from app.agent.verifiers import evaluate_verifier


@dataclass(frozen=True)
class NavigationVerification:
    applicable: bool
    passed: bool
    evidence: str | None = None
    error: str | None = None


def verify_navigation_goal(
    goal: str,
    *,
    url: str,
    title: str,
    visible_text: str,
    structures: list[dict] | None = None,
    action_events: list[dict] | None = None,
) -> NavigationVerification:
    """Verify every explicitly named final page/section target against one final snapshot.

    This verifies the destination, not the sequence of intermediate clicks. The graph
    therefore marks only the final objective supported by this evidence.
    """
    requirements = extract_requirements(goal)
    if not requirements:
        return NavigationVerification(applicable=False, passed=False)

    snapshot = {
        "url": url,
        "title": title,
        "visible_text": visible_text,
        "action_events": [
            {
                "action": item.get("action"),
                "target_label": item.get("target_accessible_name") or item.get("element_label", ""),
                "target_role": item.get("element_role", ""),
                "source_url": item.get("source_url", ""),
                "result_url": item.get("url", ""),
                "status": item.get("status"),
            }
            for item in (action_events or [])
            if isinstance(item, dict)
        ],
        "elements": [
            {
                "semantic_role": "heading",
                "role": "heading",
                "accessible_name": item.get("label") or item.get("text", ""),
                "text_content": item.get("text", ""),
            }
            for item in (structures or [])
            if isinstance(item, dict) and item.get("kind") == "heading"
        ],
    }
    matched: list[str] = []
    for requirement in requirements:
        check = VerifierCheck(
            verifier_id=requirement.verifier_id,
            verifier_version=requirement.verifier_version,
            parameters_json=json.dumps(requirement.parameters, sort_keys=True),
            expected_json=json.dumps(requirement.expected, ensure_ascii=False),
        )
        result = evaluate_verifier(check, snapshot)
        if result.verdict != "supported":
            return NavigationVerification(
                applicable=True,
                passed=False,
                error=(
                    f"Final navigation target {requirement.expected!r} was not verified "
                    f"({result.reason_code}: {result.explanation})"
                ),
            )
        # Keep the established user-facing evidence format while safely supporting
        # boolean action requirements as well as string page/heading requirements.
        matched.append(str(requirement.expected))

    return NavigationVerification(
        applicable=True,
        passed=True,
        evidence="; ".join(matched),
    )
