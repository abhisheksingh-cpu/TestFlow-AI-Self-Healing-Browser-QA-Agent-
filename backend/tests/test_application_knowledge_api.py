from contextlib import contextmanager

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from tests.fakes import FakeBrowser, FakeRuntime


@contextmanager
def knowledge_api(tmp_path, **overrides):
    options = {
        "data_dir": tmp_path,
        "use_vision": False,
        "allow_private_urls": True,
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'knowledge.db'}",
        "api_key": "knowledge-test-key",
    }
    options.update(overrides)
    app = create_app(
        settings=Settings(_env_file=None, **options),
        llm=FakeLLM([]),
        runtime=FakeRuntime(FakeBrowser()),
    )
    with TestClient(app, headers={"X-API-Key": "knowledge-test-key"}) as client:
        yield client


def test_application_observation_builds_reusable_page_and_navigation_context(tmp_path):
    with knowledge_api(tmp_path) as client:
        created = client.post("/api/knowledge/applications", json={
            "name": "Playwright", "origin": "https://playwright.dev/"
        })
        assert created.status_code == 201
        app_id = created.json()["id"]

        observed = client.post(f"/api/knowledge/applications/{app_id}/observations", json={
            "page_url": "https://playwright.dev/",
            "title": "Playwright",
            "headings": ["Fast and reliable end-to-end testing"],
            "summary": "Documentation homepage",
            "source": "manual",
            "elements": [
                {"role": "link", "name": "Getting started", "tag": "a",
                 "selector_hint": "a[href='/docs/intro']", "href": "/docs/intro"}
            ],
            "links": [{"label": "Getting started", "url": "https://playwright.dev/docs/intro"}],
        })
        assert observed.status_code == 201
        assert observed.json()["confidence"] == 0.5
        assert observed.json()["changed_since_previous_observation"] is False

        context = client.get(f"/api/knowledge/applications/{app_id}/context?page_url=https://playwright.dev/")
        assert context.status_code == 200
        page = context.json()["pages"][0]
        assert page["title"] == "Playwright"
        assert page["elements"][0]["name"] == "Getting started"

        graph = client.get(f"/api/knowledge/applications/{app_id}/graph").json()
        assert len(graph["nodes"]) == 1
        assert graph["edges"][0]["target"] == "https://playwright.dev/docs/intro"


def test_changed_observation_updates_fingerprint_and_deactivates_disappeared_controls(tmp_path):
    with knowledge_api(tmp_path) as client:
        app_id = client.post("/api/knowledge/applications", json={
            "name": "Example", "origin": "https://example.com"
        }).json()["id"]
        endpoint = f"/api/knowledge/applications/{app_id}/observations"
        first = client.post(endpoint, json={
            "page_url": "https://example.com/", "title": "Home", "source": "manual",
            "elements": [{"role": "button", "name": "Continue", "tag": "button"}],
        })
        assert first.status_code == 201
        second = client.post(endpoint, json={
            "page_url": "https://example.com/", "title": "Home updated", "source": "manual",
            "elements": [{"role": "link", "name": "Documentation", "tag": "a"}],
        })
        assert second.status_code == 201
        assert second.json()["changed_since_previous_observation"] is True
        context = client.get(f"/api/knowledge/applications/{app_id}/context?page_url=https://example.com/").json()
        assert [item["name"] for item in context["pages"][0]["elements"]] == ["Documentation"]


def test_observation_rejects_cross_origin_page_and_cross_origin_links(tmp_path):
    with knowledge_api(tmp_path) as client:
        app_id = client.post("/api/knowledge/applications", json={
            "name": "Example", "origin": "https://example.com"
        }).json()["id"]
        endpoint = f"/api/knowledge/applications/{app_id}/observations"
        wrong_page = client.post(endpoint, json={"page_url": "https://evil.example/"})
        assert wrong_page.status_code == 422
        accepted_page = client.post(endpoint, json={
            "page_url": "https://example.com/", "source": "manual",
            "links": [{"label": "External", "url": "https://evil.example/path?token=secret"}],
        })
        assert accepted_page.status_code == 201
        graph = client.get(f"/api/knowledge/applications/{app_id}/graph").json()
        assert graph["edges"] == []


def test_learned_workflow_can_only_be_bound_to_matching_application_origin(tmp_path):
    with knowledge_api(tmp_path) as client:
        app_id = client.post("/api/knowledge/applications", json={
            "name": "Shop", "origin": "https://shop.example/"
        }).json()["id"]
        workflow = client.post("/api/workflows", json={
            "name": "Browse products", "origin": "https://shop.example/",
            "events": [{"kind": "navigate", "url": "https://shop.example/products"}],
        })
        assert workflow.status_code == 201
        binding = client.post(
            f"/api/knowledge/applications/{app_id}/workflows/{workflow.json()['id']}"
        )
        assert binding.status_code == 201
        assert client.get(f"/api/knowledge/applications/{app_id}/context").json()["workflow_ids"] == [workflow.json()["id"]]


def test_knowledge_json_endpoints_return_client_errors_for_empty_or_malformed_bodies(tmp_path):
    with knowledge_api(tmp_path) as client:
        app_empty = client.post(
            "/api/knowledge/applications",
            content=b"",
            headers={"Content-Type": "application/json"},
        )
        app_malformed = client.post(
            "/api/knowledge/applications",
            content=b'{"name":',
            headers={"Content-Type": "application/json"},
        )
        assert app_empty.status_code == 400
        assert app_malformed.status_code == 400

        app_id = client.post("/api/knowledge/applications", json={
            "name": "Example", "origin": "https://example.com"
        }).json()["id"]
        endpoint = f"/api/knowledge/applications/{app_id}/observations"
        observation_empty = client.post(
            endpoint, content=b"", headers={"Content-Type": "application/json"}
        )
        observation_malformed = client.post(
            endpoint, content=b'{"page_url":',
            headers={"Content-Type": "application/json"},
        )
        assert observation_empty.status_code == 400
        assert observation_malformed.status_code == 400
