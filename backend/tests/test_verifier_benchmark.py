"""Offline benchmark for TestFlow's deterministic completion verifiers.

These cases intentionally avoid Playwright, live websites, and LLM calls. They
measure whether the current evidence verifiers accept valid reports and reject
known-invalid reports. Browser/agent end-to-end evaluation is a separate layer.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from app.agent.evidence import (
    verified_evidence,
    verify_catalogue_inventory_report,
    verify_product_report,
    verify_read_only_report,
    is_table_inventory_goal,
    verify_table_inventory_report,
)
from app.models.agent import Observation, PageElement


@dataclass(frozen=True)
class EvaluationCase:
    name: str
    expected_pass: bool
    evaluate: Callable[[], str | None]


CATALOGUE_CARDS = [
    {
        "kind": "card",
        "label": "A Light in the Attic",
        "text": "A Light in the Attic £51.77 In stock (22 available)",
        "title_candidates": ["A Light in the Attic"],
        "links": [{"text": "A Light in the Attic", "title": "A Light in the Attic"}],
    },
    {
        "kind": "card",
        "label": "Tipping the Velvet",
        "text": "Tipping the Velvet £53.74 In stock (20 available)",
        "title_candidates": ["Tipping the Velvet"],
        "links": [{"text": "Tipping the Velvet", "title": "Tipping the Velvet"}],
    },
]

CATALOGUE_REPORT = (
    "1. A Light in the Attic — £51.77 — In stock (22 available)\n"
    "2. Tipping the Velvet — £53.74 — In stock (20 available)"
)

CLIPPED_TITLE_CARDS = [
    {
        **CATALOGUE_CARDS[0],
        "label": "A Light in the ...",
        "text": "A Light in the ... £51.77 In stock (22 available)",
        "title_candidates": ["A Light in the Attic"],
        "links": [{"text": "A Light in the ...", "title": "A Light in the Attic"}],
    },
    CATALOGUE_CARDS[1],
]

CLIPPED_WITHOUT_METADATA_CARDS = [
    {
        **CATALOGUE_CARDS[0],
        "label": "A Light in the ...",
        "text": "A Light in the ... £51.77 In stock (22 available)",
        "title_candidates": [],
        "links": [{"text": "A Light in the ...", "title": ""}],
    },
    CATALOGUE_CARDS[1],
]


def _catalogue_result(summary: str, cards: list[dict] | None = None) -> str | None:
    observation = Observation(
        url="https://shop.test/catalogue/",
        title="Catalogue",
        elements=[],
        structures=CATALOGUE_CARDS if cards is None else cards,
    )
    return verify_catalogue_inventory_report(summary, observation)


FORM_ELEMENTS = [
    PageElement(
        ref=1, role="input", text="Email", input_type="email",
        component_type="text-input", semantic_role="textbox", accessible_name="Email",
    ),
    PageElement(
        ref=2, role="input", text="Password", input_type="password",
        component_type="text-input", semantic_role="textbox", accessible_name="Password",
    ),
    PageElement(
        ref=3, role="button", text="Sign in", component_type="button",
        semantic_role="button", accessible_name="Sign in",
    ),
    PageElement(
        ref=4, role="button", text="Cancel", component_type="button",
        semantic_role="button", accessible_name="Cancel",
    ),
]
FORM_GOAL = "Inspect the login form. Identify every visible input and button, and report each label and type."


def _form_result(summary: str) -> str | None:
    observation = Observation(
        url="https://shop.test/login",
        title="Login",
        elements=FORM_ELEMENTS,
    )
    return verify_read_only_report(summary, observation, FORM_GOAL)


PRODUCT_URL = "https://shop.test/catalogue/silent-patient_1/index.html"
PRODUCT_PAGE = "The Silent Patient £12.99 In stock"


def _product_result(summary: str, page: str = PRODUCT_PAGE, url: str = PRODUCT_URL) -> str | None:
    return verify_product_report(
        summary,
        page,
        url,
        goal="Inspect the product and report its title, price, availability, and product URL.",
    )


def _product_report(
    *,
    title: str = "The Silent Patient",
    price: str = "£12.99",
    availability: str = "In stock",
    url: str = PRODUCT_URL,
) -> str:
    return (
        f"Title: {title}\n"
        f"Price: {price}\n"
        f"Availability: {availability}\n"
        f"Product URL: {url}"
    )




TABLE_ROWS = [
    ["Region", "Orders", "Revenue"],
    ["North", "12", "$1,200"],
    ["South", "9", "$875"],
    ["West", "15", "$1,640"],
]
TABLE_REPORT = (
    "| Region | Orders | Revenue |\n"
    "| --- | ---: | ---: |\n"
    "| North | 12 | $1,200 |\n"
    "| South | 9 | $875 |\n"
    "| West | 15 | $1,640 |"
)
TABLE_GOAL = "Inspect the table and report every row and every cell exactly as displayed."


def _table_result(summary: str, rows: list[list[str]] | None = None, table_count: int = 1) -> str | None:
    observation = Observation(
        url="https://shop.test/reports/",
        title="Regional report",
        elements=[],
        structures=[
            {"kind": "table", "label": "Regional sales", "rows": TABLE_ROWS if rows is None else rows, "has_header": True}
            for _ in range(table_count)
        ],
    )
    return verify_table_inventory_report(summary, observation)


def test_table_inventory_goal_requires_explicit_complete_scope():
    assert is_table_inventory_goal(TABLE_GOAL)
    assert not is_table_inventory_goal("Read the first row of the table.")
    assert not is_table_inventory_goal("Inspect the page and report every button.")
    assert not is_table_inventory_goal("Inspect the table and delete every row.")


def test_table_inventory_verifier_rejects_ambiguous_or_unstructured_tables():
    assert "No visible table" in verify_table_inventory_report(
        TABLE_REPORT, Observation(url="https://shop.test", title="x", elements=[], structures=[])
    )
    assert "exactly one visible table" in _table_result(TABLE_REPORT, table_count=2)
    no_header = Observation(
        url="https://shop.test", title="x", elements=[],
        structures=[{"kind": "table", "rows": TABLE_ROWS, "has_header": False}],
    )
    assert "no explicit header row" in verify_table_inventory_report(TABLE_REPORT, no_header)
    assert "inconsistent column counts" in _table_result(
        TABLE_REPORT, rows=[["A", "B"], ["1"]]
    )

    truncated = Observation(
        url="https://shop.test",
        title="x",
        elements=[],
        structures=[{"kind": "table", "rows": TABLE_ROWS, "row_count": 31, "has_header": True, "truncated": True}],
    )
    assert "exceeds the supported row or column limit" in verify_table_inventory_report(
        TABLE_REPORT, truncated
    )


def build_cases() -> list[EvaluationCase]:
    """Return named positive and negative cases with known expected verdicts."""
    cases = [
        EvaluationCase("catalogue.complete_inventory", True, lambda: _catalogue_result(CATALOGUE_REPORT)),
        EvaluationCase(
            "catalogue.clipped_visible_title_full_dom_metadata",
            True,
            lambda: _catalogue_result(CATALOGUE_REPORT, CLIPPED_TITLE_CARDS),
        ),
        EvaluationCase(
            "catalogue.omitted_visible_card",
            False,
            lambda: _catalogue_result("1. A Light in the Attic — £51.77 — In stock"),
        ),
        EvaluationCase(
            "catalogue.invented_title",
            False,
            lambda: _catalogue_result(CATALOGUE_REPORT.replace("Tipping the Velvet", "Invented Book")),
        ),
        EvaluationCase(
            "catalogue.truncated_report_title",
            False,
            lambda: _catalogue_result(CATALOGUE_REPORT.replace("A Light in the Attic", "A Light in the ...")),
        ),
        EvaluationCase(
            "catalogue.wrong_price",
            False,
            lambda: _catalogue_result(CATALOGUE_REPORT.replace("£53.74", "£99.99")),
        ),
        EvaluationCase(
            "catalogue.wrong_availability",
            False,
            lambda: _catalogue_result(CATALOGUE_REPORT.replace("In stock (20 available)", "Out of stock")),
        ),
        EvaluationCase(
            "catalogue.clipped_title_without_full_dom_metadata",
            False,
            lambda: _catalogue_result(CATALOGUE_REPORT, CLIPPED_WITHOUT_METADATA_CARDS),
        ),
        EvaluationCase(
            "catalogue.dom_card_missing_availability",
            False,
            lambda: _catalogue_result(
                CATALOGUE_REPORT,
                [CATALOGUE_CARDS[0], {**CATALOGUE_CARDS[1], "text": "Tipping the Velvet £53.74"}],
            ),
        ),
        EvaluationCase(
            "form.complete_control_inventory",
            True,
            lambda: _form_result(
                "Email — email input\nPassword — password input\n"
                "Sign in — button\nCancel — button"
            ),
        ),
        EvaluationCase(
            "form.omitted_password_input",
            False,
            lambda: _form_result("Email — email input\nSign in — button\nCancel — button"),
        ),
        EvaluationCase(
            "form.wrong_password_input_type",
            False,
            lambda: _form_result(
                "Email — email input\nPassword — text input\n"
                "Sign in — button\nCancel — button"
            ),
        ),
        EvaluationCase(
            "form.omitted_button",
            False,
            lambda: _form_result("Email — email input\nPassword — password input\nSign in — button"),
        ),
        EvaluationCase("product.complete_report", True, lambda: _product_result(_product_report())),
        EvaluationCase(
            "product.invented_title",
            False,
            lambda: _product_result(_product_report(title="Invented Book")),
        ),
        EvaluationCase(
            "product.wrong_price",
            False,
            lambda: _product_result(_product_report(price="£99.99")),
        ),
        EvaluationCase(
            "product.wrong_availability",
            False,
            lambda: _product_result(_product_report(availability="Out of stock")),
        ),
        EvaluationCase(
            "product.wrong_url",
            False,
            lambda: _product_result(
                _product_report(url="https://shop.test/catalogue/another-book_2/index.html")
            ),
        ),
        EvaluationCase(
            "evidence.new_final_page_signal",
            True,
            lambda: None
            if verified_evidence("Order confirmed", "Order confirmed", "Checkout") == "Order confirmed"
            else "Expected final-page evidence was not accepted.",
        ),
        EvaluationCase(
            "evidence.hallucinated_signal",
            False,
            lambda: "Evidence was rejected as expected."
            if verified_evidence("Payment received", "Order confirmed", "Checkout") is None
            else None,
        ),
        EvaluationCase(
            "evidence.preexisting_signal_does_not_prove_mutation",
            False,
            lambda: "Evidence was rejected as expected."
            if verified_evidence("Order confirmed", "Order confirmed", "Order confirmed") is None
            else None,
        ),
    ]
    cases.extend([
        EvaluationCase("table.complete_exact_inventory", True, lambda: _table_result(TABLE_REPORT)),
        EvaluationCase("table.omitted_row", False, lambda: _table_result(TABLE_REPORT.replace("| West | 15 | $1,640 |", ""))),
        EvaluationCase("table.incorrect_cell_value", False, lambda: _table_result(TABLE_REPORT.replace("| South | 9 | $875 |", "| South | 99 | $875 |"))),
        EvaluationCase("table.invented_row", False, lambda: _table_result(TABLE_REPORT + "\n| East | 4 | $300 |")),
        EvaluationCase("table.incorrect_column_header", False, lambda: _table_result(TABLE_REPORT.replace("Revenue", "Profit"))),
        EvaluationCase("table.incorrect_cell_case", False, lambda: _table_result(TABLE_REPORT.replace("North", "north"))),
        EvaluationCase("table.missing_cell", False, lambda: _table_result(TABLE_REPORT.replace("| West | 15 | $1,640 |", "| West | 15 |"))),
    ])
    return cases


def evaluate_cases(cases: list[EvaluationCase] | None = None) -> dict[str, int | list[str]]:
    """Run the benchmark and return a compact confusion-matrix summary."""
    selected = build_cases() if cases is None else cases
    true_pass = true_fail = false_pass = false_fail = 0
    false_pass_cases: list[str] = []
    false_fail_cases: list[str] = []

    for case in selected:
        actual_pass = case.evaluate() is None
        if case.expected_pass and actual_pass:
            true_pass += 1
        elif not case.expected_pass and not actual_pass:
            true_fail += 1
        elif not case.expected_pass and actual_pass:
            false_pass += 1
            false_pass_cases.append(case.name)
        else:
            false_fail += 1
            false_fail_cases.append(case.name)

    return {
        "total": len(selected),
        "true_pass": true_pass,
        "true_fail": true_fail,
        "false_pass": false_pass,
        "false_fail": false_fail,
        "false_pass_cases": false_pass_cases,
        "false_fail_cases": false_fail_cases,
    }


def test_verifier_benchmark_has_no_false_passes_or_false_fails(capsys):
    """Guard known positive/negative evidence cases and print their measured baseline."""
    results = evaluate_cases()
    print(
        "Verifier benchmark: "
        f"{results['total']} cases | "
        f"TP={results['true_pass']} TN={results['true_fail']} "
        f"FP={results['false_pass']} FN={results['false_fail']}"
    )
    assert results["total"] >= 20
    assert results["false_pass"] == 0, f"False PASS cases: {results['false_pass_cases']}"
    assert results["false_fail"] == 0, f"False FAIL cases: {results['false_fail_cases']}"
