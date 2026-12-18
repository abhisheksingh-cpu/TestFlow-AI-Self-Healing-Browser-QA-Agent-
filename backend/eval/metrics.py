"""Scoring and aggregation for the evaluation suite (pure functions, easy to test)."""
from app.stats import mean, percentile


def evaluate(
    expect: dict, outcome: dict, page_text: str, *, final_url: str = "", page_title: str = ""
) -> dict[str, bool]:
    """Compare agent status and independently observed browser state with case expectations."""
    checks: dict[str, bool] = {}
    if "status" in expect:
        allowed = [expect["status"]] if isinstance(expect["status"], str) else list(expect["status"])
        checks["status"] = outcome["status"] in allowed
    if "page_contains" in expect:
        checks["page_contains"] = expect["page_contains"].casefold() in page_text.casefold()
    if "page_contains_all" in expect:
        checks["page_contains_all"] = all(
            str(term).casefold() in page_text.casefold() for term in expect["page_contains_all"]
        )
    if "url_contains" in expect:
        checks["url_contains"] = expect["url_contains"].casefold() in final_url.casefold()
    if "title_contains" in expect:
        checks["title_contains"] = expect["title_contains"].casefold() in page_title.casefold()
    if "min_heals" in expect:
        checks["min_heals"] = outcome["heals"] >= expect["min_heals"]
    if "bug_reported" in expect:
        checks["bug_reported"] = (outcome.get("bug") is not None) == expect["bug_reported"]
    return checks


def _objective_checks(checks: dict[str, bool]) -> dict[str, bool]:
    return {
        key: value for key, value in checks.items()
        if key not in {"status", "min_heals", "bug_reported"}
    }


def flags(expect: dict, outcome: dict, checks: dict[str, bool]) -> list[str]:
    """Separate agent claims from independently observed objective completion."""
    found: list[str] = []
    objective = _objective_checks(checks)
    task_completed = bool(objective) and all(objective.values())
    if outcome["status"] == "passed" and not task_completed:
        found.append("false_success")
    if outcome["status"] != "passed" and task_completed:
        found.append("false_failure")
    if outcome.get("bug") is not None and expect.get("bug_reported") is False:
        found.append("false_bug")
    if expect.get("bug_reported") is True and outcome.get("bug") is None:
        found.append("missed_bug")
    return found


def _pct(count: int, total: int) -> float:
    return round(100 * count / total, 1) if total else 0.0


def summarize(results: list[dict]) -> dict:
    n = len(results)
    outcomes = [r["outcome"] for r in results]
    judged = [r["judge"]["supported"] for r in results if r.get("judge") and r["judge"].get("supported") is not None]
    costs = [o["est_cost_usd"] for o in outcomes if o.get("est_cost_usd") is not None]
    seconds = [r["seconds"] for r in results]
    action_attempts = sum(r.get("action_attempts", 0) for r in results)
    action_successes = sum(r.get("action_successes", 0) for r in results)
    memory_samples = [r["memory_peak_percent"] for r in results if r.get("memory_peak_percent") is not None]

    def count(flag: str) -> int:
        return sum(1 for r in results if flag in r["flags"])

    task_completions = sum(
        1 for r in results if r.get("task_completed", r.get("passed", False))
    )
    agent_completions = sum(
        1 for r in results
        if r.get("agent_reported_complete", r["outcome"]["status"] == "passed")
    )
    return {
        "cases": n,
        "passed": sum(1 for r in results if r["passed"]),
        "pass_rate": _pct(sum(1 for r in results if r["passed"]), n),
        "task_completion_rate": _pct(task_completions, n),
        "agent_reported_completion_rate": _pct(agent_completions, n),
        "false_success_rate": _pct(count("false_success"), n),
        "false_failure_rate": _pct(count("false_failure"), n),
        "false_bug_rate": _pct(count("false_bug"), n),
        "missed_bug_rate": _pct(count("missed_bug"), n),
        "faithful_rate": _pct(sum(judged), len(judged)) if judged else None,
        "action_success_rate": _pct(action_successes, action_attempts),
        "action_successes": action_successes,
        "action_attempts": action_attempts,
        "avg_steps": mean([o["steps"] for o in outcomes]),
        "avg_heals": mean([o["heals"] for o in outcomes]),
        "avg_seconds": mean(seconds),
        "p50_seconds": percentile(seconds, 50),
        "p95_seconds": percentile(seconds, 95),
        "avg_llm_calls": mean([o.get("llm_calls", 0) for o in outcomes]),
        "avg_llm_seconds": mean([o.get("llm_seconds", 0) for o in outcomes]),
        "input_tokens": sum(o.get("input_tokens", 0) for o in outcomes),
        "output_tokens": sum(o.get("output_tokens", 0) for o in outcomes),
        "memory_peak_percent": round(max(memory_samples), 1) if memory_samples else None,
        "total_est_cost_usd": round(sum(costs), 6) if costs else None,
    }


def to_markdown(engine: str, summary: dict, results: list[dict]) -> str:
    s = summary
    faithful = f"{s['faithful_rate']}%" if s["faithful_rate"] is not None else "not judged"
    memory = f"{s['memory_peak_percent']}% of cgroup limit" if s["memory_peak_percent"] is not None else "unavailable"
    cost = f"${s['total_est_cost_usd']}" if s["total_est_cost_usd"] is not None else "not configured"
    lines = [
        f"### Engine: `{engine}`", "",
        "| Metric | Value |", "|---|---|",
        f"| Independently verified task completion | {s['task_completion_rate']}% |",
        f"| Agent-reported completion | {s['agent_reported_completion_rate']}% |",
        f"| False success rate (claimed done, objective not met) | {s['false_success_rate']}% |",
        f"| False failure rate (objective met, reported incomplete) | {s['false_failure_rate']}% |",
        f"| Browser action success | {s['action_successes']} / {s['action_attempts']} ({s['action_success_rate']}%) |",
        f"| Other benchmark checks passed | {s['passed']} / {s['cases']} ({s['pass_rate']}%) |",
        f"| False bug / missed bug rate | {s['false_bug_rate']}% / {s['missed_bug_rate']}% |",
        f"| Claims supported by page (optional LLM judge) | {faithful} |",
        f"| Avg steps / heals per run | {s['avg_steps']} / {s['avg_heals']} |",
        f"| Latency avg / p50 / p95 | {s['avg_seconds']}s / {s['p50_seconds']}s / {s['p95_seconds']}s |",
        f"| Avg Gemini calls / wait per run | {s['avg_llm_calls']} / {s['avg_llm_seconds']}s |",
        f"| Tokens in / out (total) | {s['input_tokens']} / {s['output_tokens']} |",
        f"| Peak observed cgroup memory | {memory} |",
        f"| Estimated model cost (total) | {cost} |", "",
        "| Case | Checks | Task completed | Agent status | Actions | Seconds | Flags |",
        "|---|---|---|---|---:|---:|---|",
    ]
    for r in results:
        o = r["outcome"]
        lines.append(
            f"| {r['id']} | {'PASS' if r['passed'] else 'FAIL'} | "
            f"{'yes' if r.get('task_completed') else 'no'} | {o['status']} | "
            f"{r.get('action_successes', 0)}/{r.get('action_attempts', 0)} | "
            f"{r['seconds']} | {', '.join(r['flags']) or '-'} |"
        )
    return "\n".join(lines) + "\n"
