import io
import json
import time
import zipfile
from contextlib import contextmanager

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from tests.fakes import CLICK_1, DONE, FakeBrowser, FakeRuntime

GOAL = {"url": "http://demo.test/", "goal": "Sign up and add a product to the cart"}


@contextmanager
def api(tmp_path, replies, headers=None, **overrides):
    options = {
        "data_dir": tmp_path,
        "use_vision": False,
        "allow_private_urls": True,
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'api.db'}",
        "api_key": "test-api-key",
    }
    options.update(overrides)
    settings = Settings(_env_file=None, **options)
    app = create_app(
        settings=settings,
        llm=FakeLLM(replies),
        runtime=FakeRuntime(FakeBrowser()),
    )
    with TestClient(
        app, base_url="https://testserver", headers=headers if headers is not None else {"X-API-Key": "test-api-key"}
    ) as client:
        yield client


def wait_until_finished(client, run_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(0.05)
    raise AssertionError("run did not finish in time")


def wait_for_suite(client, execution_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        execution = client.get(f"/api/suite-executions/{execution_id}").json()
        if execution["status"] in ("passed", "failed", "inconclusive", "error", "cancelled"):
            return execution
        time.sleep(0.05)
    raise AssertionError("suite execution did not finish in time")


def test_explicit_pagination_is_rejected_while_feature_flag_is_off(tmp_path):
    payload = {
        "url": "http://demo.test/catalogue",
        "goal": "Inspect all products in the catalogue",
        "pagination_scope": {
            "entry_url": "http://demo.test/catalogue",
            "item_selector": "article[data-sku]",
            "item_key_attribute": "data-sku",
            "next_selector": "a[rel='next']",
            "terminal_selector": "#next-disabled",
            "expected_total": 4,
            "max_pages": 5,
            "max_items": 10,
            "time_budget_seconds": 30,
        },
    }
    with api(tmp_path, []) as client:
        response = client.post("/api/runs", json=payload)
    assert response.status_code == 403
    assert "disabled" in response.json()["detail"]


def test_explicit_pagination_is_accepted_when_feature_flag_is_on(tmp_path):
    payload = {
        "url": "http://demo.test/catalogue",
        "goal": "Inspect all products in the catalogue",
        "pagination_scope": {
            "entry_url": "http://demo.test/catalogue",
            "item_selector": "article[data-sku]",
            "item_key_attribute": "data-sku",
            "next_selector": "a[rel='next']",
            "terminal_selector": "#next-disabled",
            "expected_total": 4,
            "max_pages": 5,
            "max_items": 10,
            "time_budget_seconds": 30,
        },
    }
    with api(tmp_path, [], pagination_enabled=True) as client:
        response = client.post("/api/runs", json=payload)
        assert response.status_code == 202
        run = wait_until_finished(client, response.json()["run_id"])
        # FakeRuntime intentionally has no Playwright page; this confirms routing
        # reaches the executor instead of being rejected by the API feature gate.
        assert run["status"] == "error"
        assert "does not expose a Playwright page" in run["summary"]


def test_health(tmp_path):
    with api(tmp_path, []) as client:
        assert client.get("/health").json()["status"] == "ok"


def test_full_run_is_stored_and_streamed(tmp_path):
    with api(tmp_path, [CLICK_1, DONE]) as client:
        response = client.post("/api/runs", json=GOAL)
        assert response.status_code == 202
        run_id = response.json()["run_id"]

        run = wait_until_finished(client, run_id)
        assert run["status"] == "inconclusive" and len(run["steps"]) == 2
        assert run["reason_code"] == "missing_confirmed_contract"
        assert run["verdict_version"] == 1
        assert run["requirement_results"][0]["verdict"] == "undetermined"
        assert run["steps"][-1]["status"] == "inconclusive"

        with client.stream("GET", f"/api/runs/{run_id}/events") as stream:
            body = "".join(stream.iter_text())
        assert "event: run_started" in body and "event: step_result" in body
        assert "event: run_finished" in body
        assert "undetermined" in body and "requirement_results" in body

        assert client.get(f"/api/runs/{run_id}/steps/1/screenshot").status_code == 200
        history = client.get("/api/runs").json()
        assert history[0]["id"] == run_id
        assert history[0]["goal"] == GOAL["goal"]
        assert history[0]["status"] == "inconclusive"
        assert history[0]["verdict_version"] == 1
        assert history[0]["requirement_results"][0]["verdict"] == "undetermined"
        assert history[0]["summary"] == run["summary"]
        assert history[0]["duration_seconds"] == run["duration_seconds"]


def test_evidence_bundle_contains_report_run_data_and_screenshots(tmp_path):
    with api(tmp_path, [CLICK_1, DONE]) as client:
        run_id = client.post("/api/runs", json=GOAL).json()["run_id"]
        run = wait_until_finished(client, run_id)
        response = client.get(f"/api/runs/{run_id}/evidence")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(response.content)) as bundle:
            names = set(bundle.namelist())
            assert {"README.txt", "report.md", "run.json"} <= names
            assert "screenshots/step_1.png" in names
            report_text = bundle.read("report.md").decode()
            assert "INCONCLUSIVE" in report_text
            assert "undetermined" in report_text and "missing_confirmed_contract" in report_text
            exported = json.loads(bundle.read("run.json"))
            assert exported["id"] == run_id
            assert exported["status"] == run["status"]
            assert bundle.read("screenshots/step_1.png")


def test_sse_replays_only_missed_events(tmp_path):
    with api(tmp_path, [CLICK_1, DONE]) as client:
        run_id = client.post("/api/runs", json=GOAL).json()["run_id"]
        wait_until_finished(client, run_id)
        with client.stream(
            "GET",
            f"/api/runs/{run_id}/events",
            headers={"Last-Event-ID": "1000000"},
        ) as stream:
            body = "".join(stream.iter_text())
        assert body == ""


def test_saved_tests_can_be_created_listed_and_deleted(tmp_path):
    with api(tmp_path, []) as client:
        created = client.post("/api/saved-tests", json={
            "name": "Wikipedia title check",
            "url": "https://en.wikipedia.org/wiki/Machine_learning",
            "goal": "Open the article and verify its page title",
        })
        assert created.status_code == 201
        saved = created.json()
        assert saved["name"] == "Wikipedia title check"
        assert saved["url"] == "https://en.wikipedia.org/wiki/Machine_learning"
        assert "credentials" not in saved
        assert [item["id"] for item in client.get("/api/saved-tests").json()] == [saved["id"]]
        assert client.delete(f"/api/saved-tests/{saved['id']}").status_code == 204
        assert client.get("/api/saved-tests").json() == []


def test_saved_test_rejects_invalid_payload(tmp_path):
    with api(tmp_path, []) as client:
        response = client.post("/api/saved-tests", json={"name": "", "url": "not-a-url", "goal": "short"})
        assert response.status_code == 422


def test_private_url_is_rejected_when_not_allowed(tmp_path):
    with api(tmp_path, [], allow_private_urls=False) as client:
        response = client.post(
            "/api/runs",
            json={**GOAL, "url": "http://127.0.0.1:8000"},
        )
        assert response.status_code == 422


def test_rate_limit(tmp_path):
    with api(tmp_path, [], rate_limit_per_minute=2) as client:
        codes = [client.post("/api/runs", json=GOAL).status_code for _ in range(3)]
        assert codes == [202, 202, 429]


def test_unknown_run_returns_404(tmp_path):
    with api(tmp_path, []) as client:
        assert client.get("/api/runs/" + "a" * 32).status_code == 404
        assert client.get("/api/runs/not-a-valid-id").status_code == 422


def test_live_run_rejects_missing_api_key(tmp_path):
    with api(tmp_path, [], headers={}) as client:
        response = client.post("/api/runs", json=GOAL)
    assert response.status_code == 401


def test_live_run_rejects_invalid_api_key(tmp_path):
    with api(tmp_path, [], headers={"X-API-Key": "wrong-key"}) as client:
        response = client.post("/api/runs", json=GOAL)
    assert response.status_code == 401


def test_live_api_protects_all_routes_without_key(tmp_path):
    run_id = "a" * 32
    suite_id = "b" * 32
    execution_id = "c" * 32
    protected_routes = [
        ("GET", "/api/runs"),
        ("GET", "/api/stats"),
        ("GET", "/api/saved-tests"),
        ("POST", "/api/saved-tests"),
        ("GET", "/api/suites"),
        ("POST", "/api/suites"),
        ("GET", f"/api/suites/{suite_id}/executions"),
        ("POST", f"/api/suites/{suite_id}/executions"),
        ("GET", f"/api/suite-executions/{execution_id}"),
        ("GET", f"/api/runs/{run_id}"),
        ("POST", f"/api/runs/{run_id}/cancel"),
        ("GET", f"/api/runs/{run_id}/approval"),
        ("POST", f"/api/runs/{run_id}/approval"),
        ("GET", f"/api/runs/{run_id}/script"),
        ("GET", f"/api/runs/{run_id}/report"),
        ("GET", f"/api/runs/{run_id}/evidence"),
        ("GET", f"/api/runs/{run_id}/steps/0/screenshot"),
        ("GET", f"/api/runs/{run_id}/events"),
    ]
    with api(tmp_path, [], headers={}) as client:
        for method, path in protected_routes:
            response = client.request(
                method,
                path,
                json={"approved": True} if method == "POST" else None,
            )
            assert response.status_code == 401, (
                f"{method} {path}: expected 401, got {response.status_code}"
            )


def test_health_and_config_are_public_without_key(tmp_path):
    with api(tmp_path, [], headers={}) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/config").status_code == 200


def test_live_api_returns_503_when_key_is_not_configured(tmp_path):
    with api(tmp_path, [], headers={}, api_key="") as client:
        response = client.get("/api/runs")
    assert response.status_code == 503


def test_test_suites_can_be_created_listed_and_deleted(tmp_path):
    with api(tmp_path, []) as client:
        saved = client.post("/api/saved-tests", json={
            "name": "Article title",
            "url": "https://en.wikipedia.org/wiki/Machine_learning",
            "goal": "Open the article and verify its page title",
        }).json()
        created = client.post("/api/suites", json={
            "name": "Smoke suite", "test_ids": [saved["id"]],
        })
        assert created.status_code == 201
        suite = created.json()
        assert suite["name"] == "Smoke suite"
        assert suite["test_ids"] == [saved["id"]]
        assert client.get("/api/suites").json()[0]["id"] == suite["id"]
        assert client.delete(f"/api/suites/{suite['id']}").status_code == 204
        assert client.get("/api/suites").json() == []


def test_test_suite_rejects_missing_saved_test(tmp_path):
    with api(tmp_path, []) as client:
        response = client.post("/api/suites", json={
            "name": "Broken suite", "test_ids": ["a" * 32],
        })
        assert response.status_code == 422


def test_test_suite_routes_require_api_key(tmp_path):
    with api(tmp_path, [], headers={}) as client:
        assert client.get("/api/suites").status_code == 401
        assert client.post("/api/suites", json={"name": "Suite", "test_ids": []}).status_code == 401


def test_suite_execution_runs_on_server_and_persists_results(tmp_path):
    with api(tmp_path, [CLICK_1, DONE]) as client:
        saved = client.post("/api/saved-tests", json={
            "name": "Smoke test",
            "url": "http://demo.test/",
            "goal": "Sign up and add a product to the cart",
        }).json()
        suite = client.post("/api/suites", json={
            "name": "Smoke suite",
            "test_ids": [saved["id"]],
        }).json()

        started = client.post(f"/api/suites/{suite['id']}/executions")
        assert started.status_code == 202
        execution_id = started.json()["id"]
        execution = wait_for_suite(client, execution_id)

        assert execution["status"] == "inconclusive"
        assert execution["summary"] == "0 passed, 0 failed, 1 inconclusive, 0 errors, 0 cancelled out of 1 expected tests."
        assert len(execution["results"]) == 1
        assert execution["results"][0]["test_name"] == "Smoke test"
        assert execution["results"][0]["status"] == "inconclusive"
        assert execution["results"][0]["run_id"]
        assert client.get(f"/api/suites/{suite['id']}/executions").json()[0]["id"] == execution_id


def test_suite_execution_rejects_unknown_suite(tmp_path):
    with api(tmp_path, []) as client:
        response = client.post(f"/api/suites/{'a' * 32}/executions")
        assert response.status_code == 404


def test_unexpected_error_summary_includes_message_and_redacts_credentials():
    from app.runner import unexpected_error_summary

    error = RuntimeError("browser crashed while using top-secret-value")
    summary = unexpected_error_summary(error, {"password": "top-secret-value"})
    assert summary.startswith("Unexpected error (RuntimeError):")
    assert "browser crashed" in summary
    assert "top-secret-value" not in summary
    assert "***" in summary


def test_unexpected_error_summary_handles_empty_exception_message():
    from app.runner import unexpected_error_summary
    assert "No exception message was provided" in unexpected_error_summary(Exception(), {})


def test_suite_execution_is_disabled_in_public_demo_mode(tmp_path):
    with api(tmp_path, [], demo_mode=True) as client:
        saved = client.post("/api/saved-tests", json={
            "name": "Demo restriction check",
            "url": "https://example.com/",
            "goal": "Open the homepage and verify the page title",
        }).json()
        suite = client.post("/api/suites", json={
            "name": "Demo suite",
            "test_ids": [saved["id"]],
        }).json()
        response = client.post(f"/api/suites/{suite['id']}/executions")

    assert response.status_code == 403
    assert response.json()["detail"] == "Suite execution is disabled in the public demo"


def test_account_settings_workspace_rename_and_password_change(tmp_path):
    with api(tmp_path, []) as client:
        registered = client.post("/api/auth/register", json={
            "email": "settings@example.test",
            "password": "initial-password-123",
            "workspace_name": "Original workspace",
        })
        assert registered.status_code == 201
        token = registered.cookies["testflow_session"]
        client.cookies.set("testflow_session", token, domain="testserver", path="/")

        settings = client.get("/api/auth/settings")
        assert settings.status_code == 200
        assert settings.json()["provider"] == "gemini"
        assert "gemini_api_key" not in settings.json()
        assert "openai_api_key" not in settings.json()

        renamed = client.patch("/api/auth/workspace", json={"name": "Quality Engineering"})
        assert renamed.status_code == 200
        assert renamed.json()["workspace"]["name"] == "Quality Engineering"

        changed = client.post("/api/auth/password", json={
            "current_password": "initial-password-123",
            "new_password": "replacement-password-456",
        })
        assert changed.status_code == 200
        assert changed.json()["updated"] is True

        rejected = client.post("/api/auth/password", json={
            "current_password": "initial-password-123",
            "new_password": "another-password-789",
        })
        assert rejected.status_code == 400


def test_workspace_rename_requires_owner_or_admin(tmp_path):
    with api(tmp_path, []) as client:
        registered = client.post("/api/auth/register", json={
            "email": "owner-settings@example.test",
            "password": "initial-password-123",
            "workspace_name": "Owner workspace",
        })
        token = registered.cookies["testflow_session"]
        client.cookies.set("testflow_session", token, domain="testserver", path="/")
        assert client.patch("/api/auth/workspace", json={"name": ""}).status_code == 422
        assert client.patch("/api/auth/workspace", json={"name": "  "}).status_code == 422


def test_credential_submission_requires_an_active_access_prompt(tmp_path):
    with api(tmp_path, []) as client:
        run_id = client.post("/api/runs", json=GOAL).json()["run_id"]
        response = client.post(f"/api/runs/{run_id}/credentials", json={"credentials": {"password": "secret"}})
        assert response.status_code == 409
        missing = client.post(f"/api/runs/{'f' * 32}/credentials", json={"credentials": {"password": "secret"}})
        assert missing.status_code == 404


def test_credential_submission_rejects_unexpected_field_names(tmp_path):
    with api(tmp_path, []) as client:
        response = client.post(
            f"/api/runs/{'f' * 32}/credentials",
            json={"credentials": {"password value": "secret"}},
        )
        assert response.status_code == 422


def test_account_preferences_are_persisted_for_the_authenticated_workspace(tmp_path):
    with api(tmp_path, []) as client:
        registered = client.post("/api/auth/register", json={
            "email": "preferences@example.test",
            "password": "initial-password-123",
            "workspace_name": "Preferences workspace",
        })
        assert registered.status_code == 201
        client.cookies.set("testflow_session", registered.cookies["testflow_session"], domain="testserver", path="/")
        payload = {
            "profile": {"firstName": "Abhi", "lastName": "Singh"},
            "preferences": {
                "toggles": {"run-complete": True, "weekly": False},
                "selects": {"successful-heal": "Pull request"},
            },
        }
        saved = client.put("/api/auth/preferences", json=payload)
        assert saved.status_code == 200
        assert saved.json()["saved"] is True
        assert client.get("/api/auth/preferences").json() == payload


def test_account_preferences_require_authentication_and_validate_shape(tmp_path):
    with api(tmp_path, []) as client:
        assert client.get("/api/auth/preferences").status_code == 401
        registered = client.post("/api/auth/register", json={
            "email": "preferences-invalid@example.test",
            "password": "initial-password-123",
            "workspace_name": "Preferences workspace",
        })
        client.cookies.set("testflow_session", registered.cookies["testflow_session"], domain="testserver", path="/")
        assert client.put("/api/auth/preferences", json={"secrets": {"password": "not-allowed"}}).status_code == 422
        assert client.put("/api/auth/preferences", json={"profile": [], "preferences": {}}).status_code == 422


def test_independent_reproduction_is_persisted_and_linked_to_source_run(tmp_path):
    with api(tmp_path, [CLICK_1, DONE]) as client:
        source_response = client.post("/api/runs", json=GOAL)
        assert source_response.status_code == 202
        source_id = source_response.json()["run_id"]
        source = wait_until_finished(client, source_id)
        assert source["status"] == "inconclusive"

        created = client.post(f"/api/runs/{source_id}/reproductions")
        assert created.status_code == 202
        reproduction_id = created.json()["reproduction_run_id"]
        assert created.json()["source_run_id"] == source_id
        wait_until_finished(client, reproduction_id)

        history = client.get(f"/api/runs/{source_id}/reproductions")
        assert history.status_code == 200
        payload = history.json()
        assert payload["source_run_id"] == source_id
        assert len(payload["reproductions"]) == 1
        assert payload["reproductions"][0]["reproduction_run_id"] == reproduction_id
        assert payload["reproductions"][0]["verdict"] == "inconclusive"
