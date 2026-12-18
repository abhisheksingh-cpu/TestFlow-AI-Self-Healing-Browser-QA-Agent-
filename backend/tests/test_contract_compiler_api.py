from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from tests.fakes import FakeBrowser, FakeRuntime


GOAL = 'Verify that the page title contains "Order confirmed"'


def client_for(
    tmp_path, replies=None, *, demo_mode=False,
    llm_timeout_seconds=150, llm_call_timeout_seconds=25,
):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'contract-api.db'}",
        api_key="test-api-key",
        allow_private_urls=True,
        use_vision=False,
        demo_mode=demo_mode,
        llm_timeout_seconds=llm_timeout_seconds,
        llm_call_timeout_seconds=llm_call_timeout_seconds,
    )
    app = create_app(
        settings=settings,
        llm=FakeLLM(replies or []),
        runtime=FakeRuntime(FakeBrowser()),
    )
    return TestClient(
        app,
        base_url="https://testserver",
        headers={"X-API-Key": "test-api-key"},
    )


def register(client):
    response = client.post("/api/auth/register", json={
        "email": "compiler-reviewer@example.com",
        "password": "correct-horse-battery",
        "workspace_name": "Compiler tests",
    })
    assert response.status_code == 201, response.text


def test_contract_draft_endpoint_has_no_gemini_or_timeout_dependency(tmp_path, monkeypatch):
    import app.api.routes as routes

    original = routes.compile_goal_draft
    observed = {}

    async def capture_arguments(**kwargs):
        observed.update(kwargs)
        return await original(**kwargs)

    monkeypatch.setattr(routes, "compile_goal_draft", capture_arguments)
    with client_for(tmp_path, [], llm_timeout_seconds=150, llm_call_timeout_seconds=25) as client:
        register(client)
        response = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/checkout",
            "goal": GOAL,
        })
        assert response.status_code == 200, response.text
        assert client.app.state.llm.prompts == []

    assert set(observed) == {"goal", "scope"}
    assert observed["goal"] == GOAL


def test_contract_draft_endpoint_returns_unconfirmed_review_only_draft(tmp_path):
    with client_for(tmp_path, []) as client:
        register(client)
        response = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/checkout",
            "goal": GOAL,
        })

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "draft"
        draft = payload["draft"]
        assert draft["verbatim_goal"] == GOAL
        assert draft["scope"]["target_origin"] == "https://shop.example"
        assert draft["confirmed_by"] is None
        assert draft["confirmed_at"] is None
        assert draft["contract_sha256"]
        assert any(item["support"] == "supported" for item in draft["requirements"])

        # Draft generation is a preview only: it must not enqueue a browser run.
        assert client.get("/api/runs").json() == []


def test_contract_draft_endpoint_succeeds_when_provider_has_no_replies(tmp_path):
    with client_for(tmp_path, []) as client:
        register(client)
        response = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/",
            "goal": GOAL,
        })
        assert response.status_code == 200
        assert response.json()["status"] == "draft"
        assert client.app.state.llm.prompts == []


def test_contract_draft_endpoint_is_disabled_in_replay_demo(tmp_path):
    with client_for(tmp_path, [], demo_mode=True) as client:
        response = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/",
            "goal": GOAL,
        })

    assert response.status_code == 403


def test_contract_draft_endpoint_enforces_compiler_goal_limit(tmp_path):
    with client_for(tmp_path, []) as client:
        response = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/",
            "goal": "x" * 5001,
        })

    assert response.status_code == 422


def test_contract_draft_endpoint_accepts_5000_character_goal(tmp_path):
    goal = "x" * 5000
    with client_for(tmp_path, []) as client:
        register(client)
        response = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/",
            "goal": goal,
        })
    assert response.status_code == 200, response.text
    assert response.json()["draft"]["verbatim_goal"] == goal
    assert response.json()["draft"]["requirements"][0]["source_text"] == goal
