import logging

import app.runner as runner
import app.memory_probe as probe


def test_log_memory_reports_percent(monkeypatch, caplog):
    monkeypatch.setattr(runner, "_container_memory_usage_percent", lambda: 42.5)
    with caplog.at_level(logging.INFO, logger="app.memory"):
        value = probe.log_memory("observe.dom", step=1)
    assert value == 42.5
    assert "phase=observe.dom" in caplog.text
    assert "used=42.5%" in caplog.text
    assert "step=1" in caplog.text


def test_log_memory_unknown_limit(monkeypatch, caplog):
    monkeypatch.setattr(runner, "_container_memory_usage_percent", lambda: None)
    with caplog.at_level(logging.INFO, logger="app.memory"):
        assert probe.log_memory("decide.before_llm") is None
    assert "used=unknown" in caplog.text


def test_log_memory_never_raises(monkeypatch):
    def boom():
        raise OSError("cgroup unreadable")

    monkeypatch.setattr(runner, "_container_memory_usage_percent", boom)
    assert probe.log_memory("act.after") is None
