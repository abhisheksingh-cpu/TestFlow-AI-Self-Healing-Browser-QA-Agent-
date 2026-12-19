"""Capture a final browser snapshot and assess the confirmed contract with pinned verifiers."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

from app.agent.contracts import EvidenceRecord, RequirementEvidenceLink, VerificationContract
from app.agent.verifiers import assess_requirement


async def capture_contract_evidence(browser, contract_data: dict, run_id: str, attempt_id: str, step_sequence: int, max_elements: int, *, steps=()):
    """Build one immutable DOM snapshot and requirement-level verifier links."""
    contract = VerificationContract.model_validate(contract_data)
    observation = await browser.observe(max_elements)
    parsed = urlsplit(observation.url)
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
    if not origin:
        raise ValueError("Final browser observation has no valid origin")

    snapshot = {
        "url": observation.url,
        "title": observation.title,
        "visible_text": observation.visible_text,
        "action_events": [
            {
                "step_sequence": item.index,
                "action": item.action,
                "target_label": item.target_accessible_name or item.element_label,
                "target_role": item.element_role,
                "source_url": item.source_url,
                "result_url": item.url,
                "status": item.status,
            }
            for item in steps
        ],
        "elements": [
            {
                "role": item.role,
                "semantic_role": item.semantic_role,
                "accessible_name": item.accessible_name or item.text,
                "text": item.text,
                "text_content": item.text,
                "context": item.context,
                "state": item.state,
            }
            for item in observation.elements
        ] + [
            {
                "role": "heading",
                "semantic_role": "heading",
                "accessible_name": item.get("label") or item.get("text", ""),
                "text": item.get("text", ""),
                "text_content": item.get("text", ""),
                "context": item.get("context", ""),
            }
            for item in observation.structures
            if item.get("kind") == "heading" and (item.get("text") or item.get("label"))
        ],
    }
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    evidence_id = uuid.uuid4().hex
    captured_at = datetime.now(UTC).isoformat()
    evidence = EvidenceRecord(
        evidence_id=evidence_id,
        run_id=run_id,
        attempt_id=attempt_id,
        contract_sha256=contract.contract_sha256,
        step_sequence=max(0, step_sequence),
        browser_context_id=uuid.uuid4().hex,
        origin=origin,
        captured_at=captured_at,
        capture_method="dom_snapshot",
        complete=True,
        content_sha256=hashlib.sha256(canonical).hexdigest(),
    )
    assessments = [
        assess_requirement(
            requirement_id=requirement.requirement_id,
            evidence_id=evidence_id,
            check=requirement.check,
            snapshot=snapshot,
            assessed_at=captured_at,
        )
        for requirement in contract.requirements
        if requirement.support == "supported" and requirement.check is not None
    ]
    return evidence, assessments
