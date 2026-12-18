from contextlib import contextmanager

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from tests.fakes import FakeBrowser, FakeRuntime


@contextmanager
def client_for(tmp_path, *, dispatcher_enabled=False):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'readiness.db'}",
        api_key="test-api-key",
        use_vision=False,
        queued_v1_dispatch_enabled=dispatcher_enabled,
    )
    app = create_app(
        settings=settings,
        llm=FakeLLM([]),
        runtime=FakeRuntime(FakeBrowser()),
    )
    with TestClient(app, base_url="https://testserver", headers={"X-API-Key": "test-api-key"}) as client:
        yield client


def test_readiness_is_false_when_queued_dispatcher_is_disabled(tmp_path):
    with client_for(tmp_path) as client:
        response = client.get("/api/execution/readiness")

    assert response.status_code == 200
    assert response.json() == {
        "ready": False,
        "browser_ready": True,
        "dispatcher_enabled": False,
        "dispatcher_healthy": False,
        "reason": "dispatcher_disabled_or_stopped",
    }


def test_readiness_is_true_when_browser_and_dispatcher_are_started(tmp_path):
    with client_for(tmp_path, dispatcher_enabled=True) as client:
        response = client.get("/api/execution/readiness")

    assert response.status_code == 200
    assert response.json() == {
        "ready": True,
        "browser_ready": True,
        "dispatcher_enabled": True,
        "dispatcher_healthy": True,
        "reason": None,
    }


def test_readiness_fails_when_dispatcher_task_has_stopped(tmp_path):
    class StoppedTask:
        @staticmethod
        def done():
            return True

    with client_for(tmp_path, dispatcher_enabled=True) as client:
        client.app.state.queued_dispatcher_task = StoppedTask()
        response = client.get("/api/execution/readiness")

    assert response.status_code == 200
    assert response.json() == {
        "ready": False,
        "browser_ready": True,
        "dispatcher_enabled": False,
        "dispatcher_healthy": False,
        "reason": "dispatcher_disabled_or_stopped",
    }


def test_readiness_endpoint_requires_api_key(tmp_path):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'readiness-auth.db'}",
        api_key="test-api-key",
        use_vision=False,
    )
    app = create_app(settings=settings, llm=FakeLLM([]), runtime=FakeRuntime(FakeBrowser()))
    with TestClient(app, base_url="https://testserver", headers={}) as client:
        response = client.get("/api/execution/readiness")

    assert response.status_code == 401


def test_queue_endpoint_rejects_work_when_no_dispatcher_is_ready(tmp_path):
    with client_for(tmp_path, dispatcher_enabled=False) as client:
        response = client.post(
            "/api/runs/queued",
            headers={"Idempotency-Key": "readiness-gate-test"},
            json={"draft_id": "a" * 32, "contract_sha256": "b" * 64},
        )

    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["code"] == "execution_worker_not_ready"
    assert detail["reason"] == "dispatcher_disabled_or_stopped"



def test_readiness_fails_when_dispatcher_heartbeat_is_stale(tmp_path):
    import time

    class RunningTask:
        @staticmethod
        def done():
            return False

    with client_for(tmp_path, dispatcher_enabled=True) as client:
        client.app.state.queued_dispatcher_task = RunningTask()
        client.app.state.queued_dispatcher_health = {"last_success": time.monotonic() - 60}
        response = client.get("/api/execution/readiness")

    assert response.status_code == 200
    assert response.json() == {
        "ready": False,
        "browser_ready": True,
        "dispatcher_enabled": True,
        "dispatcher_healthy": False,
        "reason": "dispatcher_heartbeat_stale",
    }


def test_readiness_accepts_a_fresh_dispatcher_heartbeat(tmp_path):
    import time

    class RunningTask:
        @staticmethod
        def done():
            return False

    with client_for(tmp_path, dispatcher_enabled=True) as client:
        client.app.state.queued_dispatcher_task = RunningTask()
        client.app.state.queued_dispatcher_health = {"last_success": time.monotonic()}
        response = client.get("/api/execution/readiness")

    assert response.status_code == 200
    assert response.json()["ready"] is True
    assert response.json()["dispatcher_healthy"] is True
