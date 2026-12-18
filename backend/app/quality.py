"""Deterministic quality signals derived from existing run history; no extra services or tables."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from urllib.parse import urlsplit, urlunsplit


COMPLETED = {"passed", "failed", "inconclusive", "error", "cancelled"}


def _fingerprint(url: str, goal: str) -> str:
    parts = urlsplit(url)
    normalized_url = urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/") or "/", "", ""))
    normalized_goal = re.sub(r"\s+", " ", goal.strip().lower())
    return hashlib.sha256(f"{normalized_url}\n{normalized_goal}".encode()).hexdigest()[:16]


def build_quality_insights(runs) -> dict:
    """Group equivalent URL+goal runs and flag mixed outcomes in recent history."""
    groups: dict[str, list] = defaultdict(list)
    completed = [run for run in runs if run.status in COMPLETED and run.status != "cancelled"]
    for run in runs:
        groups[_fingerprint(run.url, run.goal)].append(run)

    tests = []
    for key, items in groups.items():
        # Repository returns newest first. Only completed outcomes count toward stability.
        finished = [r for r in items if r.status in COMPLETED][:10]
        if not finished:
            continue
        passed = sum(r.status == "passed" for r in finished)
        failed = sum(r.status == "failed" for r in finished)
        errors = sum(r.status == "error" for r in finished)
        inconclusive = sum(r.status == "inconclusive" for r in finished)
        non_cancelled = [r for r in finished if r.status != "cancelled"]
        outcome_kinds = {r.status for r in finished}
        tests.append({
            "key": key,
            "url": items[0].url,
            "goal": items[0].goal,
            "total_runs": len(items),
            "completed_runs": len(non_cancelled),
            "passed": passed,
            "failed": failed,
            "errors": errors,
            "inconclusive": inconclusive,
            "error_rate": round(errors / len(non_cancelled) * 100, 1) if non_cancelled else None,
            "inconclusive_rate": round(inconclusive / len(non_cancelled) * 100, 1) if non_cancelled else None,
            "pass_rate": round(passed / len(non_cancelled) * 100, 1) if non_cancelled else None,
            "flaky": "passed" in outcome_kinds and "failed" in outcome_kinds,
            "latest_status": items[0].status,
            "latest_at": items[0].created_at.isoformat(),
            "statuses": [r.status for r in finished],
            "reproduction_source_run_id": next((r.id for r in items if r.status in {"failed", "error", "inconclusive"}), None),
        })
    tests.sort(key=lambda item: (item["flaky"], item["completed_runs"], item["latest_at"]), reverse=True)
    failures = [
        {
            "id": run.id, "url": run.url, "goal": run.goal, "status": run.status,
            "summary": run.summary, "created_at": run.created_at.isoformat(),
        }
        for run in runs if run.status in {"failed", "error", "inconclusive"}
    ][:8]
    return {
        "analyzed_runs": len(runs),
        "completed_runs": len(completed),
        "flaky_tests": sum(item["flaky"] for item in tests),
        "repeated_tests": sum(item["completed_runs"] > 1 for item in tests),
        "recent_failures": failures,
        "tests": tests[:12],
        "note": "Flakiness is a signal, not proof of a product defect. Based on the latest stored runs available.",
    }


def classify_reproduction(source_status: str, source_reason: str | None, reproduction_status: str, reproduction_reason: str | None) -> str:
    """Compare terminal outcomes conservatively; matching failure codes are required."""
    if reproduction_status in {"queued", "running", "needs_approval", "needs_credentials"}:
        return "pending"
    if source_status in {"failed", "error"} and reproduction_status in {"failed", "error"}:
        if source_reason and reproduction_reason and source_reason == reproduction_reason:
            return "reproduced"
        return "inconclusive"
    if source_status in {"failed", "error"} and reproduction_status == "passed":
        return "not_reproduced"
    return "inconclusive"
