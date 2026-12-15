from pathlib import Path

import pytest

from app.runner import _container_memory_usage_percent as memory_percent

MB = 1024 * 1024


def write_v2(root: Path, usage: object, limit: object, stat: str | None = None) -> None:
    (root / "memory.current").write_text(f"{usage}\n")
    (root / "memory.max").write_text(f"{limit}\n")
    if stat is not None:
        (root / "memory.stat").write_text(stat)


def write_v1(root: Path, usage: object, limit: object, stat: str | None = None) -> None:
    memory = root / "memory"
    memory.mkdir(parents=True, exist_ok=True)
    (memory / "memory.usage_in_bytes").write_text(f"{usage}\n")
    (memory / "memory.limit_in_bytes").write_text(f"{limit}\n")
    if stat is not None:
        (memory / "memory.stat").write_text(stat)


def test_v2_excludes_inactive_file_cache(tmp_path):
    write_v2(tmp_path, 950 * MB, 1000 * MB, f"anon 1\ninactive_file {200 * MB}\n")
    assert memory_percent(tmp_path) == pytest.approx(75.0)


def test_v1_excludes_total_inactive_file_cache(tmp_path):
    write_v1(tmp_path, 950 * MB, 1000 * MB, f"cache 1\ntotal_inactive_file {200 * MB}\n")
    assert memory_percent(tmp_path) == pytest.approx(75.0)


def test_genuine_pressure_is_not_hidden(tmp_path):
    write_v2(tmp_path, 950 * MB, 1000 * MB, "anon 100\ninactive_file 0\n")
    assert memory_percent(tmp_path) == pytest.approx(95.0)


@pytest.mark.parametrize("builder", [write_v2, write_v1])
def test_missing_stat_falls_back_to_raw_usage(tmp_path, builder):
    builder(tmp_path, 900 * MB, 1000 * MB)
    assert memory_percent(tmp_path) == pytest.approx(90.0)


@pytest.mark.parametrize(
    ("builder", "key"),
    [(write_v2, "inactive_file"), (write_v1, "total_inactive_file")],
)
def test_invalid_stat_value_falls_back_to_raw_usage(tmp_path, builder, key):
    builder(tmp_path, 900 * MB, 1000 * MB, f"{key} not-a-number\n")
    assert memory_percent(tmp_path) == pytest.approx(90.0)


def test_missing_stat_key_falls_back_to_raw_usage(tmp_path):
    write_v2(tmp_path, 500 * MB, 1000 * MB, "anon 5\n")
    assert memory_percent(tmp_path) == pytest.approx(50.0)


def test_negative_reclaimable_value_is_ignored(tmp_path):
    write_v2(tmp_path, 500 * MB, 1000 * MB, "inactive_file -10\n")
    assert memory_percent(tmp_path) == pytest.approx(50.0)


def test_reclaimable_cache_is_clamped_to_usage(tmp_path):
    write_v2(tmp_path, 100 * MB, 1000 * MB, f"inactive_file {500 * MB}\n")
    assert memory_percent(tmp_path) == 0.0


def test_usage_over_limit_is_capped_at_100_percent(tmp_path):
    write_v2(tmp_path, 1200 * MB, 1000 * MB, "inactive_file 0\n")
    assert memory_percent(tmp_path) == 100.0


@pytest.mark.parametrize("limit", ["max", "0", "-1", "not-a-number", ""])
def test_invalid_or_unlimited_v2_limit_returns_none(tmp_path, limit):
    write_v2(tmp_path, 10 * MB, limit, "inactive_file 0\n")
    assert memory_percent(tmp_path) is None


def test_v1_unlimited_sentinel_returns_none(tmp_path):
    write_v1(tmp_path, 10 * MB, 9223372036854771712, "total_inactive_file 0\n")
    assert memory_percent(tmp_path) is None


def test_negative_usage_returns_none(tmp_path):
    write_v2(tmp_path, -1, 1000 * MB, "inactive_file 0\n")
    assert memory_percent(tmp_path) is None


def test_invalid_usage_returns_none(tmp_path):
    write_v2(tmp_path, "not-a-number", 1000 * MB, "inactive_file 0\n")
    assert memory_percent(tmp_path) is None


def test_no_cgroup_files_returns_none(tmp_path):
    assert memory_percent(tmp_path) is None


def test_v2_is_preferred_when_both_layouts_exist(tmp_path):
    write_v2(tmp_path, 300 * MB, 1000 * MB, "inactive_file 0\n")
    write_v1(tmp_path, 900 * MB, 1000 * MB, "total_inactive_file 0\n")
    assert memory_percent(tmp_path) == pytest.approx(30.0)


def test_unlimited_v2_falls_through_to_v1(tmp_path):
    write_v2(tmp_path, 300 * MB, "max", "inactive_file 0\n")
    write_v1(tmp_path, 900 * MB, 1000 * MB, "total_inactive_file 0\n")
    assert memory_percent(tmp_path) == pytest.approx(90.0)


def test_multiple_spaces_in_stat_line_are_supported(tmp_path):
    write_v2(tmp_path, 800 * MB, 1000 * MB, f"inactive_file    {100 * MB}\n")
    assert memory_percent(tmp_path) == pytest.approx(70.0)


async def test_background_execution_restores_and_resets_workspace_context(monkeypatch):
    from app.config import Settings
    from app.db.tables import current_actor_id, current_workspace_id
    from app.runner import RunManager

    manager = RunManager(
        repo=None, runtime=None, llm=None, cache=None, settings=Settings()
    )
    observed = {}

    async def capture_context(*args, **kwargs):
        observed["workspace_id"] = current_workspace_id.get()
        observed["actor_id"] = current_actor_id.get()

    monkeypatch.setattr(manager, "_execute_scoped", capture_context)

    inherited_workspace = current_workspace_id.set("unrelated-request-workspace")
    try:
        await manager._execute(
            "run-id", "https://example.com", "Inspect page", {}, 5,
            workspace_id="persisted-run-workspace",
            actor_id="persisted-run-actor",
        )
        assert observed == {
            "workspace_id": "persisted-run-workspace",
            "actor_id": "persisted-run-actor",
        }
        # The caller's context must not be mutated by the background wrapper.
        assert current_workspace_id.get() == "unrelated-request-workspace"
    finally:
        current_workspace_id.reset(inherited_workspace)

    assert current_workspace_id.get() is None
    assert current_actor_id.get() is None
