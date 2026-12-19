import pytest

from app.agent.contracts import VerifierCheck
from app.agent.verifiers import evaluate_verifier, is_registered_verifier


def check(verifier_id, version, params, expected):
    import json
    return VerifierCheck(
        verifier_id=verifier_id,
        verifier_version=version,
        parameters_json=json.dumps(params),
        expected_json=json.dumps(expected),
    )


def test_registry_is_version_pinned_and_unknown_versions_are_not_registered():
    assert is_registered_verifier("element.text", "2")
    assert not is_registered_verifier("element.text", "999")
    result = evaluate_verifier(check("element.text", "999", {}, "Success"), {})
    assert result.verdict == "undetermined"
    assert result.reason_code == "unsupported_verifier"


def test_page_title_contains_and_exact_modes():
    snapshot = {"title": "Order confirmed - Example"}
    assert evaluate_verifier(
        check("page.title", "1", {"match": "contains"}, "Order confirmed"), snapshot
    ).verdict == "supported"
    assert evaluate_verifier(
        check("page.title", "1", {"match": "exact"}, "Order confirmed"), snapshot
    ).verdict == "contradicted"


def test_page_url_origin_comparison_is_case_insensitive_for_host():
    result = evaluate_verifier(
        check("page.url", "1", {"match": "origin"}, "https://EXAMPLE.test"),
        {"url": "https://example.test/cart"},
    )
    assert result.verdict == "supported"


def test_page_text_missing_snapshot_is_undetermined():
    result = evaluate_verifier(check("page.text", "1", {}, "Payment complete"), {})
    assert result.verdict == "undetermined"
    assert result.reason_code == "missing_observation"


def test_element_state_requires_unique_semantic_target():
    snapshot = {
        "elements": [
            {
                "semantic_role": "checkbox",
                "accessible_name": "Terms",
                "context": "Checkout",
                "state": {"checked": True},
            }
        ]
    }
    result = evaluate_verifier(
        check(
            "element.state", "1",
            {"role": "checkbox", "accessible_name": "Terms", "container": "Checkout", "state_key": "checked"},
            True,
        ),
        snapshot,
    )
    assert result.verdict == "supported"


def test_element_target_missing_or_ambiguous_never_guesses():
    descriptor = {"role": "button", "accessible_name": "Submit", "state_key": "pressed"}
    check_value = check("element.state", "1", descriptor, True)
    assert evaluate_verifier(check_value, {"elements": []}).reason_code == "target_not_found"

    duplicate = {
        "elements": [
            {"semantic_role": "button", "accessible_name": "Submit", "state": {"pressed": True}},
            {"semantic_role": "button", "accessible_name": "Submit", "state": {"pressed": True}},
        ]
    }
    result = evaluate_verifier(check_value, duplicate)
    assert result.verdict == "undetermined"
    assert result.reason_code == "target_ambiguous"


def test_element_state_not_exposed_is_undetermined():
    snapshot = {
        "elements": [
            {"semantic_role": "button", "accessible_name": "Submit", "state": {"pressed": None}}
        ]
    }
    result = evaluate_verifier(
        check("element.state", "1", {"role": "button", "accessible_name": "Submit", "state_key": "pressed"}, True),
        snapshot,
    )
    assert result.verdict == "undetermined"
    assert result.reason_code == "state_not_observed"


def test_invalid_verifier_mode_is_undetermined_not_a_failure():
    result = evaluate_verifier(
        check("page.text", "1", {"match": "fuzzy"}, "success"),
        {"visible_text": "success"},
    )
    assert result.verdict == "undetermined"
    assert result.reason_code == "invalid_verifier_parameters"


def test_assessment_links_the_exact_requirement_evidence_and_verifier_version():
    from app.agent.verifiers import assess_requirement

    verifier = check("page.title", "1", {"match": "contains"}, "Order confirmed")
    assessment = assess_requirement(
        requirement_id="requirement-order-confirmed",
        evidence_id="evidence-123",
        check=verifier,
        snapshot={"title": "Order confirmed - Store"},
        assessed_at="2026-12-16T12:00:00Z",
    )
    assert assessment.requirement_id == "requirement-order-confirmed"
    assert assessment.evidence_id == "evidence-123"
    assert assessment.verdict == "supported"
    assert assessment.verifier_version == "1"
    assert assessment.reason_code == "check_matched"



def test_page_content_requires_substantive_visible_text():
    check_value = check("page.content", "1", {"min_chars": 80, "min_lines": 2}, True)
    good = {"visible_text": "Getting started\n\nInstall Playwright and write your first test.\n\nRun tests across browsers."}
    assert evaluate_verifier(check_value, good).verdict == "supported"

    short = {"visible_text": "Getting started"}
    result = evaluate_verifier(check_value, short)
    assert result.verdict == "contradicted"
    assert result.reason_code == "check_mismatch"


def test_page_content_missing_or_invalid_threshold_is_undetermined():
    assert evaluate_verifier(check("page.content", "1", {}, True), {}).reason_code == "missing_observation"
    result = evaluate_verifier(check("page.content", "1", {"min_chars": 0}, True), {"visible_text": "A" * 100})
    assert result.verdict == "undetermined"
    assert result.reason_code == "invalid_verifier_parameters"



def test_action_execution_requires_exact_successful_harness_record():
    check_value = check(
        "action.executed", "1",
        {"action": "click", "target_label": "Getting started", "target_roles": ["link", "button"]},
        True,
    )
    event = {
        "action": "click", "target_label": "Getting started", "target_role": "link",
        "status": "ok", "source_url": "https://playwright.dev/",
    }
    assert evaluate_verifier(check_value, {"action_events": [event]}).verdict == "supported"
    failed = {**event, "status": "failed"}
    result = evaluate_verifier(check_value, {"action_events": [failed]})
    assert result.verdict == "contradicted"
    assert result.reason_code == "action_not_successful"
    assert evaluate_verifier(check_value, {}).reason_code == "missing_observation"


def test_action_execution_rejects_wrong_target_and_ambiguous_repeated_clicks():
    check_value = check(
        "action.executed", "1",
        {"action": "click", "target_label": "Getting started", "target_roles": ["link"]},
        True,
    )
    wrong = {"action": "click", "target_label": "Install", "target_role": "link", "status": "ok"}
    assert evaluate_verifier(check_value, {"action_events": [wrong]}).reason_code == "action_not_observed"
    matching = {**wrong, "target_label": "Getting started"}
    result = evaluate_verifier(check_value, {"action_events": [matching, matching]})
    assert result.verdict == "undetermined"
    assert result.reason_code == "action_execution_ambiguous"



def test_unknown_action_outcome_is_undetermined_not_a_failure():
    check_value = check(
        "action.executed", "1",
        {"action": "click", "target_label": "Getting started", "target_roles": ["link"]},
        True,
    )
    unknown = {
        "action": "click", "target_label": "Getting started", "target_role": "link",
        "status": "inconclusive",
    }
    result = evaluate_verifier(check_value, {"action_events": [unknown]})
    assert result.verdict == "undetermined"
    assert result.reason_code == "action_outcome_unknown"



def test_action_execution_is_bound_to_the_expected_destination_path():
    check_value = check(
        "action.executed", "1",
        {
            "action": "click",
            "target_label": "Getting started",
            "target_roles": ["link"],
            "result_path": "/docs/intro",
        },
        True,
    )
    event = {
        "action": "click", "target_label": "Getting started", "target_role": "link",
        "status": "ok", "result_url": "https://playwright.dev/docs/intro",
    }
    assert evaluate_verifier(check_value, {"action_events": [event]}).verdict == "supported"
    wrong_destination = {**event, "result_url": "https://playwright.dev/docs/other"}
    result = evaluate_verifier(check_value, {"action_events": [wrong_destination]})
    assert result.verdict == "contradicted"
    assert result.reason_code == "action_destination_mismatch"
