from contextlib import contextmanager

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from tests.fakes import FakeBrowser, FakeRuntime


@contextmanager
def workflow_api(tmp_path, **overrides):
    options = {
        "data_dir": tmp_path,
        "use_vision": False,
        "allow_private_urls": True,
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'workflows.db'}",
        "api_key": "workflow-test-key",
    }
    options.update(overrides)
    app = create_app(
        settings=Settings(_env_file=None, **options),
        llm=FakeLLM([]),
        runtime=FakeRuntime(FakeBrowser()),
    )
    with TestClient(app, headers={"X-API-Key": "workflow-test-key"}) as client:
        yield client


def test_create_list_and_delete_learned_workflow(tmp_path):
    with workflow_api(tmp_path) as client:
        created = client.post("/api/workflows", json={
            "name": "Product search",
            "origin": "https://shop.example/",
            "events": [
                {"kind": "navigate", "url": "https://shop.example/products?session=secret"},
                {"kind": "click", "url": "https://shop.example/products", "label": "Contact test@example.com 1234567890", "role": "button"},
            ],
        })
        assert created.status_code == 201
        body = created.json()
        assert body["name"] == "Product search"
        assert body["events"][0]["url"] == "https://shop.example/products"
        assert "session=secret" not in created.text\n        assert "test@example.com" not in created.text\n        assert "1234567890" not in created.text\n        assert "[redacted]" in created.text
        listed = client.get("/api/workflows")
        assert listed.status_code == 200
        assert len(listed.json()) == 1
        deleted = client.delete(f"/api/workflows/{body['id']}")
        assert deleted.status_code == 204
        assert client.get("/api/workflows").json() == []


def test_workflow_rejects_steps_from_another_origin(tmp_path):
    with workflow_api(tmp_path) as client:
        response = client.post("/api/workflows", json={
            "name": "Mixed origins",
            "origin": "https://shop.example/",
            "events": [
                {"kind": "navigate", "url": "https://shop.example/"},
                {"kind": "click", "url": "https://other.example/"},
            ],
        })
        assert response.status_code == 422


def test_workflow_learning_disabled_in_demo(tmp_path):
    with workflow_api(tmp_path, demo_mode=True) as client:
        assert client.get("/api/workflows").status_code == 403
        assert client.post("/api/workflows", json={
            "name": "A workflow", "origin": "https://shop.example/",
            "events": [{"kind": "navigate", "url": "https://shop.example/"}],
        }).status_code == 403


def test_workflow_rejects_query_or_fragment_in_origin(tmp_path):
    with workflow_api(tmp_path) as client:
        response = client.post("/api/workflows", json={
            "name": "Unsafe origin",
            "origin": "https://shop.example/?token=private",
            "events": [{"kind": "navigate", "url": "https://shop.example/"}],
        })
        assert response.status_code == 422
