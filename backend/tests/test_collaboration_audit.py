import time

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from tests.fakes import DONE, FakeBrowser, FakeRuntime


def _client(tmp_path, filename, llm_replies=()):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{tmp_path / filename}",
        api_key="test-api-key",
        use_vision=False,
        allow_private_urls=True,
    )
    app = create_app(settings=settings, llm=FakeLLM(list(llm_replies)), runtime=FakeRuntime(FakeBrowser()))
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



def test_run_controls_screenshots_and_visual_baselines_are_workspace_scoped(tmp_path):
    import io
    from PIL import Image

    with _client(tmp_path, "shared.db", [DONE]) as client:
        owner = client.post("/api/auth/register", json={
            "email": "owner-isolation@example.com",
            "password": "correct-horse-battery-staple",
            "workspace_name": "Owner workspace",
        })
        assert owner.status_code == 201
        owner_cookie = owner.cookies["testflow_session"]

        started = client.post("/api/runs", json={
            "url": "http://demo.test/",
            "goal": "Inspect the home page",
        })
        assert started.status_code == 202
        run_id = started.json()["run_id"]
        assert client.get(f"/api/runs/{run_id}").status_code == 200
        # Run creation is asynchronous. Wait for execution and evidence persistence
        # before testing cross-workspace isolation; otherwise this assertion races
        # the background worker and can mistake "not captured yet" for "forbidden".
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            run = client.get(f"/api/runs/{run_id}").json()
            if run["status"] not in ("queued", "running"):
                break
            time.sleep(0.05)
        else:
            raise AssertionError("run did not finish before screenshot isolation checks")
        assert run["steps"]
        assert client.get(f"/api/runs/{run_id}/steps/1/screenshot").status_code == 200
        # Create an unrelated workspace in the same application/database.
        image_bytes = io.BytesIO()
        Image.new("RGB", (2, 2), "white").save(image_bytes, format="PNG")
        image_payload = image_bytes.getvalue()

        client.cookies.clear()
        client.cookies.set("testflow_session", owner_cookie)
        saved = client.put(
            "/api/visual/baselines/homepage",
            content=image_payload,
            headers={"Content-Type": "image/png"},
        )
        assert saved.status_code == 200
        assert client.get("/api/visual/baselines").json()["baselines"] == ["homepage"]

        other = client.post("/api/auth/register", json={
            "email": "other-isolation@example.com",
            "password": "another-correct-horse-battery",
            "workspace_name": "Other workspace",
        })
        assert other.status_code == 201
        other_cookie = other.cookies["testflow_session"]

        # The second workspace cannot fetch the first workspace's screenshot,
        # cancel its run, or inspect/resolve its pending approval.
        assert client.get(
            f"/api/runs/{run_id}/steps/1/screenshot"
        ).status_code == 404
        assert client.post(f"/api/runs/{run_id}/cancel").status_code == 404

        client.app.state.gate._pending[run_id] = (
            {"action": "click", "element_label": "Place order"},
            None,
        )
        client.app.state.gate.resolve = lambda _run_id, _approved: True
        assert client.get(f"/api/runs/{run_id}/approval").status_code == 404
        assert client.post(
            f"/api/runs/{run_id}/approval", json={"approved": True}
        ).status_code == 404

        # A different workspace gets an independent baseline namespace, even
        # when it uses the same baseline key.
        client.cookies.clear()
        client.cookies.set("testflow_session", other_cookie)
        assert client.get("/api/auth/me").json()["workspace"]["id"] == other.json()["workspace"]["id"]
        assert client.get("/api/visual/baselines").json()["baselines"] == []
        other_image = io.BytesIO()
        Image.new("RGB", (2, 2), "black").save(other_image, format="PNG")
        other_saved = client.put(
            "/api/visual/baselines/homepage",
            content=other_image.getvalue(),
            headers={"Content-Type": "image/png"},
        )
        assert other_saved.status_code == 200
        assert client.get("/api/visual/baselines").json()["baselines"] == ["homepage"]

        # Restore the owner's session and confirm its baseline and screenshot
        # remain available and are not replaced by the other workspace.
        client.cookies.clear()
        client.cookies.set("testflow_session", owner_cookie)
        assert client.get("/api/auth/me").json()["workspace"]["id"] == owner.json()["workspace"]["id"]
        assert client.get("/api/visual/baselines").json()["baselines"] == ["homepage"]
        assert client.get(
            f"/api/runs/{run_id}/steps/1/screenshot"
        ).status_code == 200
