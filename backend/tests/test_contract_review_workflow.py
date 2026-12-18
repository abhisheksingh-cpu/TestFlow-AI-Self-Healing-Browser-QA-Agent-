import json

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from tests.fakes import FakeBrowser, FakeRuntime


GOAL = 'Verify that the page title contains "Order confirmed"'
REVISED_GOAL = 'Verify that the page title contains "Checkout confirmed"'


def compiler_reply(goal):
    return json.dumps({
        "requirements": [{
            "start": 0,
            "end": len(goal),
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


def make_client(tmp_path, replies, *, api_key="test-api-key", database_path=None, queued_dispatch_enabled=False):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{database_path or (tmp_path / 'contract-review.db')}",
        api_key=api_key,
        allow_private_urls=True,
        use_vision=False,
        queued_v1_dispatch_enabled=queued_dispatch_enabled,
        queued_v1_poll_interval_seconds=60 if queued_dispatch_enabled else 1,
    )
    app = create_app(
        settings=settings,
        llm=FakeLLM(replies),
        runtime=FakeRuntime(FakeBrowser()),
    )
    return TestClient(
        app,
        base_url="https://testserver",
        headers={"X-API-Key": api_key},
    )


def register(client, email):
    response = client.post("/api/auth/register", json={
        "email": email,
        "password": "correct-horse-battery",
        "workspace_name": "QA workspace",
    })
    assert response.status_code == 201, response.text


def test_contract_draft_persists_lists_and_confirms_exact_hash(tmp_path):
    with make_client(
        tmp_path,
        [compiler_reply(GOAL), compiler_reply(REVISED_GOAL)],
    ) as client:
        register(client, "reviewer@example.com")
        created = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/checkout?cart=42&coupon=SAVE",
            "goal": GOAL,
        })
        assert created.status_code == 200, created.text
        first = created.json()
        assert first["status"] == "draft"
        assert first["draft_id"]
        assert first["draft"]["confirmed_by"] is None
        assert first["draft"]["schema_version"] == 2
        assert first["draft"]["scope"]["start_url"] == "https://shop.example/checkout?cart=42&coupon=SAVE"
        original_hash = first["draft"]["contract_sha256"]

        listed = client.get("/api/verification/contract-drafts")
        assert listed.status_code == 200
        assert [item["draft_id"] for item in listed.json()] == [first["draft_id"]]

        fetched = client.get(f"/api/verification/contract-drafts/{first['draft_id']}")
        assert fetched.status_code == 200
        assert fetched.json()["draft"]["contract_sha256"] == original_hash

        revised = client.post(
            f"/api/verification/contract-drafts/{first['draft_id']}/revisions",
            json={"goal": REVISED_GOAL},
        )
        assert revised.status_code == 201, revised.text
        second = revised.json()
        assert second["draft_id"] != first["draft_id"]
        assert second["supersedes_draft_id"] == first["draft_id"]
        assert second["draft"]["verbatim_goal"] == REVISED_GOAL
        assert second["draft"]["scope"]["start_url"] == "https://shop.example/checkout?cart=42&coupon=SAVE"
        assert client.get(f"/api/verification/contract-drafts/{first['draft_id']}").json()["status"] == "superseded"

        # Superseded drafts cannot be confirmed; the prior immutable row remains readable.
        rejected = client.post(
            f"/api/verification/contract-drafts/{first['draft_id']}/confirm"
        )
        assert rejected.status_code == 409
        prior = client.get(f"/api/verification/contract-drafts/{first['draft_id']}")
        assert prior.status_code == 200
        assert prior.json()["draft"]["contract_sha256"] == original_hash

        confirmed = client.post(
            f"/api/verification/contract-drafts/{second['draft_id']}/confirm"
        )
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["status"] == "confirmed"
        assert confirmed.json()["draft"]["confirmed_by"]
        assert confirmed.json()["draft"]["confirmed_at"]
        assert confirmed.json()["draft"]["contract_sha256"] == second["draft"]["contract_sha256"]

        # Confirmation is idempotent and never starts browser execution.
        repeated = client.post(
            f"/api/verification/contract-drafts/{second['draft_id']}/confirm"
        )
        assert repeated.status_code == 200
        assert repeated.json()["status"] == "confirmed"
        locked = client.post(
            f"/api/verification/contract-drafts/{second['draft_id']}/revisions",
            json={"goal": GOAL},
        )
        assert locked.status_code == 409
        assert client.get("/api/runs").json() == []


def test_contract_review_requires_workspace_identity_not_shared_api_key(tmp_path):
    with make_client(tmp_path, []) as client:
        response = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/",
            "goal": GOAL,
        })
    assert response.status_code == 403


def test_contract_drafts_are_isolated_between_workspaces(tmp_path):
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    shared_db = first_dir / "shared-contract-review.db"
    with make_client(first_dir, [compiler_reply(GOAL)], database_path=shared_db) as first, make_client(second_dir, [], database_path=shared_db) as second:
        register(first, "first@example.com")
        created = first.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/",
            "goal": GOAL,
        })
        assert created.status_code == 200, created.text
        draft_id = created.json()["draft_id"]

        register(second, "second@example.com")
        denied = second.get(f"/api/verification/contract-drafts/{draft_id}")
        assert denied.status_code == 404


def test_contract_draft_rejects_invalid_or_missing_ids(tmp_path):
    with make_client(tmp_path, []) as client:
        register(client, "ids@example.com")
        response = client.get("/api/verification/contract-drafts/not-an-id")
    assert response.status_code == 404



def test_contract_target_url_rejects_embedded_credentials(tmp_path):
    with make_client(tmp_path, []) as client:
        register(client, "credentials@example.com")
        response = client.post("/api/verification/contract-draft", json={
            "url": "https://qa-user:secret@shop.example/",
            "goal": GOAL,
        })
    assert response.status_code == 422



def test_queued_run_persists_confirmed_spec_without_execution_or_credentials(tmp_path):
    with make_client(tmp_path, [compiler_reply(GOAL)], queued_dispatch_enabled=True) as client:
        register(client, "queued@example.com")
        drafted = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/checkout?cart=42",
            "goal": GOAL,
        })
        assert drafted.status_code == 200, drafted.text
        draft = drafted.json()
        confirmed = client.post(
            f"/api/verification/contract-drafts/{draft['draft_id']}/confirm"
        )
        assert confirmed.status_code == 200, confirmed.text

        headers = {"Idempotency-Key": "checkout-attempt-001"}
        payload = {
            "draft_id": draft["draft_id"],
            "contract_sha256": draft["draft"]["contract_sha256"],
            "max_steps": 7,
        }
        first = client.post("/api/runs/queued", json=payload, headers=headers)
        assert first.status_code == 202, first.text
        run_id = first.json()["run_id"]
        # The dispatcher requires the exact canonical bytes, not only the JSON projection.
        stored_spec = client.portal.call(client.app.state.repo.get_queued_run_spec, run_id)
        assert stored_spec["run_id"] == run_id
        assert stored_spec["contract_sha256"] == payload["contract_sha256"]

        repeated = client.post("/api/runs/queued", json=payload, headers=headers)
        assert repeated.status_code == 202
        assert repeated.json()["run_id"] == run_id

        conflicting = client.post(
            "/api/runs/queued",
            json={**payload, "max_steps": 8},
            headers=headers,
        )
        assert conflicting.status_code == 409

        runs = client.get("/api/runs")
        assert runs.status_code == 200
        run = next(item for item in runs.json() if item["id"] == run_id)
        assert run["status"] == "queued"
        assert run["url"] == "https://shop.example/checkout?cart=42"
        assert run["goal"] == GOAL



def test_contract_revision_uses_same_5000_character_goal_limit(tmp_path):
    long_goal = "x" * 5000
    long_reply = json.dumps({
        "requirements": [{
            "start": 0,
            "end": len(long_goal),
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
    with make_client(tmp_path, [compiler_reply(GOAL), long_reply]) as client:
        register(client, "goal-limit@example.com")
        created = client.post("/api/verification/contract-draft", json={
            "url": "https://shop.example/",
            "goal": GOAL,
        })
        assert created.status_code == 200, created.text
        draft_id = created.json()["draft_id"]

        revised = client.post(
            f"/api/verification/contract-drafts/{draft_id}/revisions",
            json={"goal": long_goal},
        )
        assert revised.status_code == 201, revised.text
        assert revised.json()["draft"]["verbatim_goal"] == long_goal

        too_long = client.post(
            f"/api/verification/contract-drafts/{revised.json()['draft_id']}/revisions",
            json={"goal": "x" * 5001},
        )
        assert too_long.status_code == 422
