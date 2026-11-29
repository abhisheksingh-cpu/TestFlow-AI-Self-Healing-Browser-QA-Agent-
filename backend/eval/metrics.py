"""Scoring and aggregation for the evaluation suite (pure functions, easy to test)."""
from app.stats import mean, percentile


def evaluate(expect: dict, outcome: dict, page_text: str) -> dict[str, bool]:
    """Compare what happened with what the case expected. Each key is one check."""
    checks: dict[str, bool] = {}
    if "status" in expect:
        allowed = [expect["status"]] if isinstance(expect["status"], str) else list(expect["status"])
        checks["status"] = outcome["status"] in allowed
    if "page_contains" in expect:
        checks["page_contains"] = expect["page_contains"].lower() in page_text.lower()
    if "min_heals" in expect:
        checks["min_heals"] = outcome["heals"] >= expect["min_heals"]
    if "bug_reported" in expect:
        checks["bug_reported"] = (outcome.get("bug") is not None) == expect["bug_reported"]
    return checks


def flags(expect: dict, outcome: dict, checks: dict[str, bool]) -> list[str]:
    """Name the kinds of mistake an agent can make (the 'hallucination' metrics)."""
    found: list[str] = []
    if outcome["status"] == "passed" and not all(checks.values()):
        found.append("false_success")  # claimed the goal was achieved, but it was not
    if outcome.get("bug") is not None and expect.get("bug_reported") is False:
        found.append("false_bug")  # reported a bug that is not there
    if expect.get("bug_reported") is True and outcome.get("bug") is None:
        found.append("missed_bug")  # the site was broken and the agent did not say so
    return found


def _pct(count: int, total: int) -> float:
    return round(100 * count / total, 1) if total else 0.0


def summarize(results: list[dict]) -> dict:
    n = len(results)
    outcomes = [r["outcome"] for r in results]
    judged = [r["judge"]["supported"] for r in results if r.get("judge") and r["judge"].get("supported") is not None]
    costs = [o["est_cost_usd"] for o in outcomes if o.get("est_cost_usd") is not None]
    seconds = [r["seconds"] for r in results]

    def count(flag: str) -> int:
        return sum(1 for r in results if flag in r["flags"])

    return {
        "cases": n,
        "passed": sum(1 for r in results if r["passed"]),
        "pass_rate": _pct(sum(1 for r in results if r["passed"]), n),
        "false_success_rate": _pct(count("false_success"), n),
        "false_bug_rate": _pct(count("false_bug"), n),
        "missed_bug_rate": _pct(count("missed_bug"), n),
        "faithful_rate": _pct(sum(judged), len(judged)) if judged else None,
        "avg_steps": mean([o["steps"] for o in outcomes]),
        "avg_heals": mean([o["heals"] for o in outcomes]),
        "avg_seconds": mean(seconds),
        "p50_seconds": percentile(seconds, 50),
        "p95_seconds": percentile(seconds, 95),
        "avg_llm_calls": mean([o.get("llm_calls", 0) for o in outcomes]),
        "avg_llm_seconds": mean([o.get("llm_seconds", 0) for o in outcomes]),
        "input_tokens": sum(o.get("input_tokens", 0) for o in outcomes),
        "output_tokens": sum(o.get("output_tokens", 0) for o in outcomes),
        "total_est_cost_usd": round(sum(costs), 6) if costs else None,
    }


def to_markdown(engine: str, summary: dict, results: list[dict]) -> str:
    s = summary
    faithful = f"{s['faithful_rate']}%" if s["faithful_rate"] is not None else "not judged"
    cost = f"${s['total_est_cost_usd']}" if s["total_est_cost_usd"] is not None else "not configured"
    lines = [
        f"### Engine: `{engine}`", "",
        "| Metric | Value |", "|---|---|",
        f"| Cases passed | {s['passed']} / {s['cases']} ({s['pass_rate']}%) |",
        f"| False success rate (claimed done, was not) | {s['false_success_rate']}% |",
        f"| False bug rate (reported a bug that is not there) | {s['false_bug_rate']}% |",
        f"| Missed bug rate (site broken, not reported) | {s['missed_bug_rate']}% |",
        f"| Claims supported by the page (LLM judge) | {faithful} |",
        f"| Avg steps / heals per run | {s['avg_steps']} / {s['avg_heals']} |",
        f"| Latency avg / p50 / p95 | {s['avg_seconds']}s / {s['p50_seconds']}s / {s['p95_seconds']}s |",
        f"| Avg LLM calls / LLM wait per run | {s['avg_llm_calls']} / {s['avg_llm_seconds']}s |",
        f"| Tokens in / out (total) | {s['input_tokens']} / {s['output_tokens']} |",
        f"| Estimated cost (total) | {cost} |", "",
        "| Case | Result | Status | Steps | Heals | Seconds | Flags |", "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        o = r["outcome"]
        lines.append(
            f"| {r['id']} | {'PASS' if r['passed'] else 'FAIL'} | {o['status']} | {o['steps']} | "
            f"{o['heals']} | {r['seconds']} | {', '.join(r['flags']) or '-'} |"
        )
    return "\n".join(lines) + "\n"
