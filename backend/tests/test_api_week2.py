from tests.fakes import CLICK_1, DONE
from tests.test_api import GOAL, api, wait_until_finished


def test_script_and_report_are_available_after_a_run(tmp_path):
    with api(tmp_path, [CLICK_1, DONE]) as client:
        run_id = client.post("/api/runs", json=GOAL).json()["run_id"]
        wait_until_finished(client, run_id)

        script = client.get(f"/api/runs/{run_id}/script")
        assert script.status_code == 200 and "def test_" in script.text
        assert "page.locator('#fake').first.click()" in script.text
        assert "attachment" in script.headers["content-disposition"]

        report = client.get(f"/api/runs/{run_id}/report")
        assert report.status_code == 200 and report.text.startswith("# TestFlow report: INCONCLUSIVE")
        assert client.get(f"/api/runs/{run_id}/report?format=json").json()["status"] == "inconclusive"


def test_stats_endpoint_summarizes_runs(tmp_path):
    with api(tmp_path, [CLICK_1, DONE]) as client:
        run_id = client.post("/api/runs", json=GOAL).json()["run_id"]
        wait_until_finished(client, run_id)
        stats = client.get("/api/stats").json()
        assert stats["runs"] == 1 and stats["by_status"]["inconclusive"] == 1


def test_approval_endpoints_when_nothing_is_pending(tmp_path):
    with api(tmp_path, []) as client:
        run_id = "a" * 32
        assert client.get(f"/api/runs/{run_id}/approval").status_code == 404
        assert client.post(f"/api/runs/{run_id}/approval", json={"approved": True}).status_code == 404
