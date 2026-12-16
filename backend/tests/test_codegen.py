from datetime import UTC, datetime

from app.codegen.report import markdown_report
from app.codegen.script import generate_script, script_filename
from app.models.agent import BugInfo, StepRecord
from app.models.api import RunDetail


def make_run(**overrides) -> RunDetail:
    steps = [
        StepRecord(
            index=1,
            action="type",
            element_label="Email",
            element_role="input",
            value_display="a@b.com",
            status="ok",
            locator_used='[id="email"]',
        ),
        StepRecord(
            index=2,
            action="type",
            element_label="Password",
            element_role="input",
            value_display="{{password}}",
            status="ok",
            locator_used='[id="password"]',
        ),
        StepRecord(
            index=3,
            action="click",
            element_label="Sign up",
            element_role="button",
            status="ok",
            locator_used='role=button[name="Sign up"]',
            healed=True,
        ),
        StepRecord(index=4, action="click", element_label="Ghost", status="failed", error="not found"),
        StepRecord(index=5, action="done", status="ok", screenshot_url="/shot/5"),
    ]
    data = {
        "id": "a" * 32,
        "url": "http://localhost:8080/",
        "goal": "Sign up with email a@b.com",
        "status": "passed",
        "created_at": datetime.now(UTC),
        "summary": "Signed up",
        "steps": steps,
        "metrics": {
            "steps": 5,
            "heals": 1,
            "duration_seconds": 12.5,
            "llm_calls": 5,
            "llm_seconds": 9.0,
            "input_tokens": 100,
            "output_tokens": 10,
        },
    }
    data.update(overrides)
    return RunDetail(**data)


def test_script_replays_successful_steps_with_secrets_from_the_environment():
    script = generate_script(make_run())
    compile(script, "generated_test.py", "exec")  # must be valid Python
    assert "page.goto('http://localhost:8080/')" in script
    assert "page.locator('[id=\"email\"]').fill('a@b.com')" in script
    assert 'fill(os.environ["TF_PASSWORD"])' in script and "import os" in script
    assert "# healed during the AI run" in script
    # ids are unique; every other selector acts on the first match, exactly as the agent did
    assert "page.locator('role=button[name=\"Sign up\"]').first.click()" in script
    assert "Ghost" not in script  # failed steps are not replayed
    assert "Secret123" not in script


def test_script_without_secrets_does_not_import_os():
    run = make_run(steps=[StepRecord(index=1, action="click", status="ok", locator_used="#go")])
    assert "import os" not in generate_script(run)
    assert script_filename(run).startswith("test_sign_up")


def test_report_for_a_passing_run():
    report = markdown_report(make_run())
    assert report.startswith("# TestFlow report: PASSED")
    assert "## Steps to reproduce" in report and "Click 'Sign up'" in report
    assert "{{password}}" in report  # the placeholder, never the secret


def test_report_distinguishes_a_site_bug_from_an_agent_that_gave_up():
    bug = BugInfo(title="Checkout fails", expected="Order confirmed", actual="Error 500")
    with_bug = markdown_report(make_run(status="failed", bug=bug))
    assert "BUG FOUND" in with_bug and "Checkout fails" in with_bug and "/shot/5" in with_bug
    gave_up = markdown_report(make_run(status="failed", bug=None))
    assert "NOT COMPLETED" in gave_up and "does NOT prove the site is broken" in gave_up


def test_script_ends_with_an_assertion_when_the_evidence_was_verified():
    run = make_run()
    run.steps[-1].evidence = "Order confirmed"
    script = generate_script(run)
    compile(script, "generated_test.py", "exec")
    assert "from playwright.sync_api import expect" in script
    assert "expect(page.locator(\"body\")).to_contain_text('Order confirmed', use_inner_text=True)" in script
    assert "Order confirmed" in markdown_report(run)


def test_script_says_so_when_there_is_no_verified_evidence():
    script = generate_script(make_run())
    assert "to_contain_text" not in script and "No assertion" in script


def test_pagination_report_exposes_verdict_scope_and_page_evidence():
    run = make_run(
        status="passed",
        pagination={
            "verdict": "PASS",
            "scope_hash": "abc123",
            "page_count": 2,
            "item_count": 4,
            "reasons": [],
            "pages": [
                {
                    "ordinal": 1,
                    "final_url": "https://shop.example/catalogue?page=1",
                    "item_count": 2,
                    "settled": True,
                    "fingerprint": "fingerprint-one",
                },
                {
                    "ordinal": 2,
                    "final_url": "https://shop.example/catalogue?page=2",
                    "item_count": 2,
                    "settled": True,
                    "fingerprint": "fingerprint-two",
                },
            ],
        },
    )
    report = markdown_report(run)
    assert "## Pagination verification" in report
    assert "deterministic pagination verifier established completeness" in report
    assert "abc123" in report
    assert "https://shop.example/catalogue?page=2" in report
    assert "pagination-inventory.json" in report


def test_report_explains_inconclusive_requirements_and_resolution():
    report = markdown_report(make_run(
        status="inconclusive",
        reason_code="missing_evidence",
        verdict_version=2,
        requirement_results=[{
            "requirement": "Order confirmation is visible",
            "verdict": "undetermined",
            "reason_code": "missing_evidence",
            "evidence_refs": ["event:42"],
            "explanation": "Capture a settled confirmation state",
        }],
    ))
    assert report.startswith("# TestFlow report: INCONCLUSIVE")
    assert "Could not verify the requested outcome" in report
    assert "missing evidence" in report
    assert "## Requirement verification" in report
    assert "undetermined" in report and "event:42" in report
    assert "Capture a settled confirmation state" in report
