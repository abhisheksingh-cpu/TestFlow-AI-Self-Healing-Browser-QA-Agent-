"""Regression tests for public benchmark destination expectations."""

import json
from pathlib import Path

from eval.metrics import evaluate, flags


CASES_PATH = Path(__file__).parents[1] / "eval" / "cases_public.json"


def test_react_and_mdn_public_expectations_match_observed_destinations():
    cases = {case["id"]: case for case in json.loads(CASES_PATH.read_text(encoding="utf-8"))}
    fixtures = {
        "react_learn": {
            "url": "https://react.dev/learn",
            "title": "Quick Start – React",
            "text": "Learn React. Quick Start. Tutorial: Tic-Tac-Toe.",
        },
        "mdn_javascript_grammar": {
            "url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide/Grammar_and_types",
            "title": "Grammar and types - JavaScript | MDN",
            "text": "JavaScript Guide. Grammar and types. Declarations.",
        },
    }

    for case_id, observed in fixtures.items():
        case = cases[case_id]
        outcome = {"status": "passed", "heals": 0, "bug": None}
        checks = evaluate(
            case["expect"],
            outcome,
            observed["text"],
            final_url=observed["url"],
            page_title=observed["title"],
        )

        assert checks and all(checks.values()), (case_id, checks)
        assert flags(case["expect"], outcome, checks) == [], case_id
