import json

from eval.judge import claim_of, parse_verdict
from eval.metrics import evaluate, flags, summarize


def outcome(status="passed", bug=None, heals=0, steps=4):
    return {"status": status, "summary": "done", "bug": bug, "heals": heals, "steps": steps}


def test_evaluate_checks_each_expectation():
    expect = {"status": "passed", "page_contains": "Order confirmed", "min_heals": 1}
    checks = evaluate(expect, outcome(heals=1), "Thanks! ORDER CONFIRMED")
    assert checks == {"status": True, "page_contains": True, "min_heals": True}
    assert evaluate(expect, outcome(heals=0), "nothing")["min_heals"] is False


def test_false_success_is_flagged_when_the_page_does_not_back_the_claim():
    expect = {"status": "passed", "page_contains": "Order confirmed"}
    checks = evaluate(expect, outcome(), "Checkout page, error 500")
    assert flags(expect, outcome(), checks) == ["false_success"]


def test_false_failure_is_flagged_when_objective_is_met_but_agent_reports_failure():
    expect = {"status": "passed", "url_contains": "/target", "title_contains": "Target"}
    checks = evaluate(expect, outcome("failed"), "", final_url="https://example.test/target", page_title="Target page")
    assert flags(expect, outcome("failed"), checks) == ["false_failure"]


def test_objective_completion_is_independent_of_agent_status():
    expect = {"status": "passed", "url_contains": "/target", "page_contains_all": ["ready", "saved"]}
    checks = evaluate(expect, outcome("failed"), "Ready and saved", final_url="https://example.test/target")
    objective = {key: value for key, value in checks.items() if key != "status"}
    assert all(objective.values())
    assert checks["status"] is False


def test_evaluate_public_site_url_title_and_all_text():
    expect = {
        "status": "passed",
        "url_contains": "/tutorial/",
        "title_contains": "First Steps",
        "page_contains_all": ["FastAPI", "Parameters"],
    }
    checks = evaluate(
        expect, outcome(), "FastAPI Parameters",
        final_url="https://fastapi.tiangolo.com/tutorial/first-steps/",
        page_title="First Steps - FastAPI",
    )
    assert all(checks.values())


def test_bug_flags():
    bug = {"title": "t", "expected": "e", "actual": "a"}
    fake = {"status": ["failed"], "bug_reported": False}
    assert "false_bug" in flags(fake, outcome("failed", bug), evaluate(fake, outcome("failed", bug), ""))
    real = {"status": "failed", "bug_reported": True}
    assert "missed_bug" in flags(real, outcome("failed"), evaluate(real, outcome("failed"), ""))


def test_summarize_reports_task_action_and_false_claim_rates():
    good = {
        "id": "a", "outcome": outcome(), "seconds": 10.0, "flags": [],
        "passed": True, "task_completed": True, "agent_reported_complete": True,
        "action_attempts": 4, "action_successes": 4,
        "judge": {"supported": True}, "memory_peak_percent": 31.5,
    }
    bad = {
        "id": "b", "outcome": outcome(), "seconds": 30.0,
        "flags": ["false_success"], "passed": False, "task_completed": False,
        "agent_reported_complete": True, "action_attempts": 2, "action_successes": 1,
        "judge": {"supported": False}, "memory_peak_percent": 48.0,
    }
    summary = summarize([good, bad])
    assert summary["pass_rate"] == 50.0
    assert summary["task_completion_rate"] == 50.0
    assert summary["agent_reported_completion_rate"] == 100.0
    assert summary["false_success_rate"] == 50.0
    assert summary["action_success_rate"] == 83.3
    assert summary["faithful_rate"] == 50.0
    assert summary["p95_seconds"] == 30.0
    assert summary["memory_peak_percent"] == 48.0


def test_judge_helpers():
    assert claim_of({"status": "failed", "summary": "x", "bug": None}) is None
    assert parse_verdict('{"supported": true, "reason": "ok"}')["supported"] is True
    assert parse_verdict("```json\n" + json.dumps({"supported": False}) + "\n```")["supported"] is False
    assert parse_verdict("not json")["supported"] is None


def test_objective_public_checks_do_not_require_agent_status_claim():
    expect = {"url_contains": "/tutorial/controlflow.html", "title_contains": "More Control Flow Tools"}
    checks = evaluate(
        expect,
        outcome("inconclusive"),
        "",
        final_url="https://docs.python.org/3/tutorial/controlflow.html",
        page_title="4. More Control Flow Tools — Python documentation",
    )
    assert checks == {"url_contains": True, "title_contains": True}
    assert flags(expect, outcome("inconclusive"), checks) == ["false_failure"]
