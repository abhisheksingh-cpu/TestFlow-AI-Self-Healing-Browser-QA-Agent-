from tests.fakes import CLICK_1, DONE
from tests.test_api import GOAL, api, wait_until_finished

DEMO = {"demo_mode": True, "demo_base_url": "http://demo.test/"}


def test_config_describes_the_demo(tmp_path):
    with api(tmp_path, [], **DEMO) as client:
        config = client.get("/api/config").json()
        assert config["demo_mode"] is True and config["replay"] is False
        assert [s["id"] for s in config["scenarios"]] == ["checkout", "healing", "broken"]


def test_a_normal_install_reports_no_scenarios(tmp_path):
    with api(tmp_path, []) as client:
        assert client.get("/api/config").json() == {"demo_mode": False, "replay": False, "scenarios": []}


def test_demo_mode_runs_a_built_in_scenario(tmp_path):
    with api(tmp_path, [CLICK_1, DONE], **DEMO) as client:
        response = client.post("/api/runs", json={"scenario": "checkout"})
        assert response.status_code == 202
        run = wait_until_finished(client, response.json()["run_id"])
        assert run["status"] == "inconclusive" and run["url"] == "http://demo.test/"


def test_demo_mode_refuses_free_form_runs(tmp_path):
    with api(tmp_path, [], **DEMO) as client:
        assert client.post("/api/runs", json=GOAL).status_code == 403
        assert client.post("/api/runs", json={"scenario": "nope"}).status_code == 422


def test_scenarios_are_not_available_on_a_normal_install(tmp_path):
    with api(tmp_path, []) as client:
        assert client.post("/api/runs", json={"scenario": "checkout"}).status_code == 422


def test_demo_api_is_public_without_key(tmp_path):
    with api(tmp_path, [], headers={}, **DEMO) as client:
        assert client.get("/api/config").status_code == 200
        assert client.get("/api/runs").status_code == 200
