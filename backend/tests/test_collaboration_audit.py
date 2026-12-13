from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from tests.fakes import FakeBrowser, FakeRuntime


def _client(tmp_path, filename):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{tmp_path / filename}",
        api_key="test-api-key",
        use_vision=False,
        allow_private_urls=True,
    )
    app = create_app(settings=settings, llm=FakeLLM([]), runtime=FakeRuntime(FakeBrowser()))
    return TestClient(app, base_url="https://testserver")


def test_invitation_fallback_acceptance_and_workspace_audit(tmp_path):
    with _client(tmp_path, "owner.db") as owner:
        registered = owner.post("/api/auth/register", json={
            "email": "owner@example.com",
            "password": "correct-horse-battery-staple",
            "workspace_name": "Quality Engineering",
        })
        assert registered.status_code in (200, 201)
        workspace_id = registered.json()["workspace"]["id"]

        invited = owner.post("/api/auth/invitations", json={
            "email": "teammate@example.com",
            "role": "member",
        })
        assert invited.status_code == 201
        invite_data = invited.json()
        assert invite_data["delivery"] == "not_configured"
        assert invite_data["invite_token"]
        assert "invite_token" not in str(owner.get("/api/auth/activity").json())

        with _client(tmp_path, "owner.db") as teammate:
            created = teammate.post("/api/auth/register", json={
                "email": "teammate@example.com",
                "password": "another-correct-horse-battery",
                "workspace_name": "Personal",
            })
            assert created.status_code in (200, 201)
            accepted = teammate.post("/api/auth/invitations/accept", json={
                "token": invite_data["invite_token"],
            })
            assert accepted.status_code == 200
            assert accepted.json()["workspace_id"] == workspace_id
            assert teammate.get("/api/auth/me").json()["workspace"]["id"] == workspace_id
            teammate.post("/api/auth/logout")
            teammate.post("/api/auth/login", json={"email": "teammate@example.com", "password": "another-correct-horse-battery"})
            assert teammate.get("/api/auth/me").json()["workspace"]["id"] == workspace_id

        activity = owner.get("/api/auth/activity").json()
        actions = {event["action"] for event in activity["events"]}
        assert {"account_registered", "member_invited"} <= actions
        assert all("invite_token" not in str(event["details"]) for event in activity["events"])


def test_audit_metadata_redacts_secret_fields():
    from app.audit import _safe

    result = _safe({
        "run_id": "abc123",
        "api_key": "do-not-store",
        "nested": {"password": "also-secret", "status": "passed"},
    })
    assert result["run_id"] == "abc123"
    assert result["api_key"] == "[redacted]"
    assert result["nested"]["password"] == "[redacted]"
    assert result["nested"]["status"] == "passed"
