from contextlib import contextmanager
import time

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from tests.fakes import DONE, FakeBrowser, FakeRuntime


@contextmanager
def studio_api(tmp_path):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        use_vision=False,
        allow_private_urls=True,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'studio.db'}",
        api_key="studio-test-key",
    )
    app = create_app(settings=settings, llm=FakeLLM([DONE]), runtime=FakeRuntime(FakeBrowser()))
    with TestClient(app, headers={"X-API-Key": "studio-test-key"}) as client:
        yield client


def test_test_case_metadata_create_update_list_delete(tmp_path):
    with studio_api(tmp_path) as client:
        created = client.post("/api/saved-tests", json={
            "name": "Cart total",
            "url": "https://shop.example/",
            "goal": "Add one item and verify the cart total is updated",
            "folder": "Checkout",
            "tags": ["Smoke", "critical", "smoke"],
            "description": "Core checkout regression.",
        })
        assert created.status_code == 201
        item = created.json()
        assert item["folder"] == "Checkout"
        assert item["tags"] == ["smoke", "critical"]
        assert item["description"] == "Core checkout regression."

        updated = client.put(f"/api/saved-tests/{item['id']}", json={
            "name": "Cart total and count",
            "url": "https://shop.example/cart",
            "goal": "Add one item and verify both cart count and total",
            "folder": "Regression",
            "tags": ["cart", "regression"],
            "description": "Updated case.",
        })
        assert updated.status_code == 200
        assert updated.json()["name"] == "Cart total and count"
        assert updated.json()["folder"] == "Regression"
        assert updated.json()["tags"] == ["cart", "regression"]

        listed = client.get("/api/saved-tests")
        assert listed.status_code == 200
        assert listed.json()[0]["id"] == item["id"]
        assert listed.json()[0]["description"] == "Updated case."

        assert client.delete(f"/api/saved-tests/{item['id']}").status_code == 204
        assert client.get("/api/saved-tests").json() == []


def test_test_case_folder_and_name_must_not_be_blank(tmp_path):
    with studio_api(tmp_path) as client:
        response = client.post("/api/saved-tests", json={
            "name": "   ",
            "url": "https://shop.example/",
            "goal": "Open the homepage and verify the page title",
            "folder": "   ",
        })
        assert response.status_code == 422


def test_exploration_is_persisted_and_returns_source_run(tmp_path):
    with studio_api(tmp_path) as client:
        started = client.post("/api/explorations", json={
            "url": "https://shop.example/",
            "focus": "Product discovery and search",
            "max_steps": 8,
        })
        assert started.status_code == 202
        item = started.json()
        assert item["id"]
        assert item["run_id"]
        assert item["status"] == "queued"

        history = client.get("/api/explorations")
        assert history.status_code == 200
        assert history.json()[0]["id"] == item["id"]

        for _ in range(100):
            run = client.get(f"/api/runs/{item['run_id']}").json()
            if run["status"] in {"passed", "failed", "inconclusive", "error", "cancelled"}:
                break
            time.sleep(0.05)
        assert run["status"] in {"passed", "failed", "inconclusive", "error", "cancelled"}

        detail = client.get(f"/api/explorations/{item['id']}")
        assert detail.status_code == 200
        assert detail.json()["run_id"] == item["run_id"]
        assert detail.json()["url"] == "https://shop.example/"
        assert isinstance(detail.json()["steps"], list)


def test_exploration_rejects_invalid_step_budget(tmp_path):
    with studio_api(tmp_path) as client:
        response = client.post("/api/explorations", json={
            "url": "https://shop.example/",
            "max_steps": 100,
        })
        assert response.status_code == 422
