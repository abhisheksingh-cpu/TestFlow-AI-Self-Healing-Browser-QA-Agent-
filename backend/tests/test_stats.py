from app.stats import percentile, summarize_runs


def test_percentile_uses_nearest_rank():
    assert percentile([1, 2, 3, 4], 50) == 2
    assert percentile([1, 2, 3, 4], 95) == 4
    assert percentile([], 50) == 0.0


def test_summarize_runs_ignores_unfinished_runs_and_missing_costs():
    rows = [
        (
            "passed",
            {
                "steps": 4,
                "heals": 0,
                "duration_seconds": 10.0,
                "llm_calls": 4,
                "input_tokens": 100,
                "output_tokens": 10,
            },
        ),
        (
            "failed",
            {
                "steps": 6,
                "heals": 1,
                "duration_seconds": 30.0,
                "llm_calls": 6,
                "input_tokens": 200,
                "output_tokens": 20,
                "est_cost_usd": 0.5,
            },
        ),
        ("running", {}),
    ]
    summary = summarize_runs(rows)
    assert summary["runs"] == 3 and summary["by_status"]["running"] == 1
    assert summary["avg_steps"] == 5.0 and summary["avg_duration_seconds"] == 20.0
    assert summary["p95_duration_seconds"] == 30.0
    assert summary["total_input_tokens"] == 300 and summary["total_est_cost_usd"] == 0.5
