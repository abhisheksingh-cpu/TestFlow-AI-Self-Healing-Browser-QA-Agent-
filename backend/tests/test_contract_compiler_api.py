import json

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from tests.fakes import FakeBrowser, FakeRuntime


GOAL = "Verify that the page title contains Order confirmed"


def compiler_reply():
    return json.dumps({
        "requirements": [{
            "start": 0,
            "end": len(GOAL),
            "kind": "outcome",
            "origin": "explicit",
            "support": "supported",
            "verifier_id": "page.title",
            "verifier_version": "1",
            "parameters": {"match": "contains"},
            "expected": "Order confirmed",
            "unsupported_reason": None,
        }],
        "unmapped_spans": [],
    })


def client_for(
    tmp_path, replies, *, demo_mode=False,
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
        llm=FakeLLM(replies),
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


def test_contract_draft_endpoint_uses_overall_llm_budget_not_single_call_timeout(tmp_path, monkeypatch):
    import app.api.routes as routes

    original = routes.compile_goal_draft
    observed = {}

    async def capture_timeout(**kwargs):
        observed["timeout_seconds"] = kwargs["timeout_seconds"]
        return await original(**kwargs)

    monkeypatch.setattr(routes, "compile_goal_draft", capture_timeout)
    with client_for(
        tmp_path, [compiler_reply()],
        llm_timeout_seconds=150, llm_call_timeout_seconds=25,
    ) as client:
        register(client)
        response = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/checkout",
            "goal": GOAL,
        })

    assert response.status_code == 200, response.text
    assert observed["timeout_seconds"] == 150


def test_contract_draft_endpoint_returns_unconfirmed_review_only_draft(tmp_path):
    with client_for(tmp_path, [compiler_reply()]) as client:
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
        assert draft["requirements"][0]["support"] == "supported"

        # Draft generation is a preview only: it must not enqueue a browser run.
        assert client.get("/api/runs").json() == []


def test_contract_draft_endpoint_degrades_provider_failure_to_unavailable(tmp_path):
    with client_for(tmp_path, []) as client:
        register(client)
        response = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/",
            "goal": GOAL,
        })

    assert response.status_code == 200
    assert response.json() == {
        "status": "unavailable",
        "draft_id": None,
        "supersedes_draft_id": None,
        "superseded_by_draft_id": None,
        "draft": None,
        "error_code": "compiler_unavailable",
    }


def test_contract_draft_endpoint_is_disabled_in_replay_demo(tmp_path):
    with client_for(tmp_path, [compiler_reply()], demo_mode=True) as client:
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
    reply = json.dumps({
        "requirements": [{
            "start": 0,
            "end": len(goal),
            "kind": "outcome",
            "origin": "explicit",
            "support": "unsupported",
            "verifier_id": None,
            "verifier_version": None,
            "parameters": {},
            "expected": None,
            "unsupported_reason": "No deterministic verifier is available for this clause.",
        }],
        "unmapped_spans": [],
    })
    with client_for(tmp_path, [reply]) as client:
        register(client)
        response = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/",
            "goal": goal,
        })
    assert response.status_code == 200, response.text
    assert response.json()["draft"]["verbatim_goal"] == goal
    assert response.json()["draft"]["requirements"][0]["source_text"] == goal
