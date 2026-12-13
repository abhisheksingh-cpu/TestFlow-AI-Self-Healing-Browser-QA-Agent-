from contextlib import contextmanager

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from tests.fakes import FakeBrowser, FakeRuntime


@contextmanager
def assistant_api(tmp_path, replies, **overrides):
    options = {
        "data_dir": tmp_path,
        "use_vision": False,
        "allow_private_urls": True,
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'assistant.db'}",
        "api_key": "assistant-test-key",
    }
    options.update(overrides)
    llm = FakeLLM(replies)
    app = create_app(settings=Settings(_env_file=None, **options), llm=llm, runtime=FakeRuntime(FakeBrowser()))
    with TestClient(app, headers={"X-API-Key": "assistant-test-key"}) as client:
        yield client, llm


def test_assistant_chat_uses_current_editor_and_recent_saved_context(tmp_path):
    with assistant_api(tmp_path, ["Use an assertion that checks the cart count and total."]) as (client, llm):
        saved = client.post("/api/saved-tests", json={
            "name": "Cart smoke",
            "url": "https://shop.example/",
            "goal": "Add one item and verify cart count",
        })
        assert saved.status_code == 201
        response = client.post("/api/assistant/chat", json={
            "message": "How should I verify the cart?",
            "url": "https://shop.example/",
            "goal": "Add a product and verify the cart total",
            "history": [{"role": "user", "content": "I need reliable assertions"}],
        })
        assert response.status_code == 200
        assert response.json()["reply"] == "Use an assertion that checks the cart count and total."
        assert "saved tests" in response.json()["context"]
        prompt = llm.prompts[0]
        assert "https://shop.example/" in prompt
        assert "Cart smoke" in prompt
        assert "I need reliable assertions" in prompt


def test_assistant_chat_can_explain_a_selected_run(tmp_path):
    with assistant_api(tmp_path, ["The run has not started yet."]) as (client, _):
        run_id = client.post("/api/runs", json={
            "url": "https://example.com/",
            "goal": "Open the homepage and verify the page title",
        }).json()["run_id"]
        response = client.post("/api/assistant/chat", json={
            "message": "Explain this run",
            "run_id": run_id,
        })
        assert response.status_code == 200
        assert "selected run" in response.json()["context"]


def test_assistant_chat_rejects_unknown_run(tmp_path):
    with assistant_api(tmp_path, ["unused"]) as (client, _):
        response = client.post("/api/assistant/chat", json={
            "message": "Explain this run",
            "run_id": "a" * 32,
        })
        assert response.status_code == 404


def test_assistant_plan_returns_validated_structured_plan(tmp_path):
    plan = {
        "title": "Cart total verification",
        "objective": "Verify adding a product updates the cart count and total.",
        "steps": ["Open the shop", "Open a product", "Add it to the cart", "Inspect cart count and total"],
        "acceptance_criteria": ["Cart count increases by one", "Cart total matches the product price"],
        "risks": ["The shop may require sign-in"],
    }
    import json
    with assistant_api(tmp_path, [json.dumps(plan)]) as (client, llm):
        response = client.post("/api/assistant/plan", json={
            "url": "https://shop.example/",
            "goal": "Add a product to the cart and verify the total",
        })
        assert response.status_code == 200
        assert response.json()["steps"] == plan["steps"]
        assert "valid JSON only" in llm.prompts[0]


def test_assistant_routes_are_protected_and_disabled_in_demo(tmp_path):
    with assistant_api(tmp_path, ["unused"], demo_mode=True) as (client, _):
        assert client.post("/api/assistant/chat", json={"message": "Hello"}).status_code == 403
        assert client.post("/api/assistant/plan", json={
            "url": "https://example.com/", "goal": "Open the homepage and verify its title",
        }).status_code == 403
