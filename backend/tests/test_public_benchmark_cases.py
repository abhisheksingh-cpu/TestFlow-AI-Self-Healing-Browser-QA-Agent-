import json
from pathlib import Path


def test_public_benchmark_has_ten_unique_https_read_only_cases():
    cases = json.loads((Path(__file__).parents[1] / "eval" / "cases_public.json").read_text(encoding="utf-8"))
    assert len(cases) == 10
    assert len({case["id"] for case in cases}) == len(cases)
    for case in cases:
        assert case["start_url"].startswith("https://")
        assert case.get("credentials", {}) == {}
        assert 1 <= case["max_steps"] <= 15
        assert case["expect"]["status"] == "passed"
        assert any(key in case["expect"] for key in ("url_contains", "title_contains", "page_contains", "page_contains_all"))
