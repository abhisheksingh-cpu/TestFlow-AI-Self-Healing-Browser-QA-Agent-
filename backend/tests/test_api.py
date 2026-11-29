import time
from contextlib import contextmanager

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.fake import FakeLLM
from app.main import create_app
from tests.fakes import CLICK_1, DONE, FakeBrowser, FakeRuntime

GOAL = {"url": "http://demo.test/", "goal": "Sign up and add a product to the cart"}


@contextmanager
def api(tmp_path, replies, **overrides):
    options = {
        "data_dir": tmp_path,
        "use_vision": False,
        "allow_private_urls": True,
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'api.db'}",
    }
    options.update(overrides)
    settings = Settings(_env_file=None, **options)
    app = create_app(settings=settings, llm=FakeLLM(replies), runtime=FakeRuntime(FakeBrowser()))
    with TestClient(app) as client:  # the with-block runs startup and shutdown
        yield client


def wait_until_finished(client, run_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(0.05)
    raise AssertionError("run did not finish in time")


def test_health(tmp_path):
    with api(tmp_path, []) as client:
        assert client.get("/health").json()["status"] == "ok"


def test_full_run_is_stored_and_streamed(tmp_path):
    with api(tmp_path, [CLICK_1, DONE]) as client:
        response = client.post("/api/runs", json=GOAL)
        assert response.status_code == 202
        run_id = response.json()["run_id"]

        run = wait_until_finished(client, run_id)
        assert run["status"] == "passed" and len(run["steps"]) == 2

        with client.stream("GET", f"/api/runs/{run_id}/events") as stream:
            body = "".join(stream.iter_text())
        assert "event: run_started" in body and "event: step_result" in body
        assert "event: run_finished" in body

        assert client.get(f"/api/runs/{run_id}/steps/1/screenshot").status_code == 200
        assert client.get("/api/runs").json()[0]["id"] == run_id


def test_sse_replays_only_missed_events(tmp_path):
    with api(tmp_path, [CLICK_1, DONE]) as client:
        run_id = client.post("/api/runs", json=GOAL).json()["run_id"]
        wait_until_finished(client, run_id)
        with client.stream("GET", f"/api/runs/{run_id}/events", headers={"Last-Event-ID": "1000000"}) as stream:
            body = "".join(stream.iter_text())
        assert body == ""  # nothing newer than that id


def test_private_url_is_rejected_when_not_allowed(tmp_path):
    with api(tmp_path, [], allow_private_urls=False) as client:
        response = client.post("/api/runs", json={**GOAL, "url": "http://127.0.0.1:8000"})
        assert response.status_code == 422


def test_rate_limit(tmp_path):
    with api(tmp_path, [], rate_limit_per_minute=2) as client:
        codes = [client.post("/api/runs", json=GOAL).status_code for _ in range(3)]
        assert codes == [202, 202, 429]


def test_unknown_run_returns_404(tmp_path):
    with api(tmp_path, []) as client:
        assert client.get("/api/runs/" + "a" * 32).status_code == 404
        assert client.get("/api/runs/not-a-valid-id").status_code == 422
