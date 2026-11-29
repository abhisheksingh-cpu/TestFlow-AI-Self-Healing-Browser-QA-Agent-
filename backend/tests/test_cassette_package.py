import json
from pathlib import Path

CASSETTE = Path(__file__).resolve().parents[2] / "deploy" / "cassette.json"
REQUIRED = {
    "click": ["element_ref"],
    "type": ["element_ref", "value"],
    "press_key": ["value"],
    "navigate": ["value"],
    "done": ["summary", "evidence"],
    "report_bug": ["bug_title", "expected", "actual"],
}


def _load() -> dict:
    return json.loads(CASSETTE.read_text(encoding="utf-8"))


def test_packaged_cassette_is_not_empty():
    assert len(_load()) >= 20


def test_every_recorded_reply_is_a_complete_action():
    for key, reply in _load().items():
        assert len(key) == 64, key
        data = json.loads(reply)
        assert data["action"] in REQUIRED, key[:12]
        for field in REQUIRED[data["action"]]:
            assert data.get(field) not in (None, ""), f"{key[:12]} lacks {field}"


def test_demo_scenarios_can_end():
    actions = [json.loads(r)["action"] for r in _load().values()]
    assert actions.count("done") >= 2
    assert actions.count("report_bug") >= 1