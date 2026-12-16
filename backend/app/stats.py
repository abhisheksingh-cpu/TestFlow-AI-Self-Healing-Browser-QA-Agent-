"""Small statistics helpers shared by the monitoring endpoint and the evaluation suite."""

import math
from collections import Counter


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile. percentile([1,2,3,4], 50) == 2."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return float(ordered[rank - 1])


def mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 2) if values else 0.0


def summarize_runs(rows: list[tuple[str, dict]]) -> dict:
    """rows = [(status, metrics_dict), ...] -> monitoring numbers."""
    finished = [m for status, m in rows if status in ("passed", "failed", "inconclusive", "error") and m]
    durations = [m.get("duration_seconds", 0.0) for m in finished]
    costs = [m["est_cost_usd"] for m in finished if m.get("est_cost_usd") is not None]
    by_status = Counter(status for status, _ in rows)
    for status in ("queued", "running", "needs_approval", "passed", "failed", "inconclusive", "error", "cancelled"):
        by_status.setdefault(status, 0)
    return {
        "runs": len(rows),
        "by_status": dict(by_status),
        "avg_steps": mean([m.get("steps", 0) for m in finished]),
        "avg_heals": mean([m.get("heals", 0) for m in finished]),
        "avg_llm_calls": mean([m.get("llm_calls", 0) for m in finished]),
        "avg_duration_seconds": mean(durations),
        "p50_duration_seconds": percentile(durations, 50),
        "p95_duration_seconds": percentile(durations, 95),
        "total_input_tokens": sum(m.get("input_tokens", 0) for m in finished),
        "total_output_tokens": sum(m.get("output_tokens", 0) for m in finished),
        "total_est_cost_usd": round(sum(costs), 6) if costs else None,
    }
