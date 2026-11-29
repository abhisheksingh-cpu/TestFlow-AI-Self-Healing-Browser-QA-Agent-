import pytest

from app.db.repository import RunRepository
from app.db.session import init_db, make_engine, make_session_factory
from app.models.agent import BugInfo, Outcome, StepRecord


@pytest.fixture
async def repo(tmp_path):
    engine = make_engine(f"sqlite+aiosqlite:///{tmp_path / 't.db'}")
    await init_db(engine)
    yield RunRepository(make_session_factory(engine))
    await engine.dispose()


async def test_run_lifecycle_is_persisted(repo):
    run_id = await repo.create_run("http://x.test", "Sign up and buy")
    await repo.add_step(run_id, StepRecord(index=1, action="click", status="ok", healed=True))
    await repo.finish_run(
        run_id,
        Outcome(status="failed", summary="bug", bug=BugInfo(title="t", expected="e", actual="a"), steps=1, heals=1),
    )

    run = await repo.get_run(run_id)
    assert run.status == "failed" and run.bug.title == "t"
    assert run.steps[0].healed is True and run.metrics["heals"] == 1
    assert (await repo.list_runs())[0].id == run_id


async def test_events_replay_after_last_id(repo):
    run_id = await repo.create_run("http://x.test", "Sign up and buy")
    first = await repo.add_event(run_id, "a", {})
    await repo.add_event(run_id, "b", {})
    later = await repo.get_events_after(run_id, first)
    assert [e.type for e in later] == ["b"]


async def test_finish_run_appends_closing_event_atomically(repo):
    run_id = await repo.create_run("http://x.test", "Sign up and buy")
    await repo.finish_run(run_id, Outcome(status="passed", summary="ok"))
    events = await repo.get_events_after(run_id, 0)
    assert events[-1].type == "run_finished"


async def test_orphaned_runs_are_closed(repo):
    run_id = await repo.create_run("http://x.test", "Sign up and buy")
    await repo.set_status(run_id, "running")
    assert await repo.fail_orphaned_runs() == 1
    assert (await repo.get_run(run_id)).status == "error"
