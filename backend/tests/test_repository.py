import pytest

from app.db.repository import RunRepository
from app.db.session import init_db, make_engine, make_session_factory
from app.models.agent import BugInfo, Outcome, StepRecord
from app.db.tables import current_workspace_id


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



async def test_run_status_transitions_are_forward_only(repo):
    run_id = await repo.create_run("http://x.test", "Sign up and buy")

    assert await repo.set_status(run_id, "running") is True
    assert await repo.set_status(run_id, "needs_approval") is True
    assert await repo.set_status(run_id, "running") is True
    assert await repo.set_status(run_id, "needs_approval") is True

    await repo.finish_run(run_id, Outcome(status="cancelled", summary="Cancelled"))
    assert await repo.set_status(run_id, "running") is False
    assert (await repo.get_run(run_id)).status == "cancelled"


async def test_finish_run_is_idempotent_and_preserves_first_outcome(repo):
    run_id = await repo.create_run("http://x.test", "Sign up and buy")

    await repo.finish_run(run_id, Outcome(status="failed", summary="First result"))
    await repo.finish_run(run_id, Outcome(status="passed", summary="Late result"))

    run = await repo.get_run(run_id)
    events = await repo.get_events_after(run_id, 0)
    assert run.status == "failed"
    assert run.summary == "First result"
    assert [event.type for event in events].count("run_finished") == 1


async def test_orphan_recovery_does_not_close_a_finished_run(repo):
    run_id = await repo.create_run("http://x.test", "Sign up and buy")
    await repo.finish_run(run_id, Outcome(status="passed", summary="Already complete"))

    assert await repo.fail_orphaned_runs() == 0
    run = await repo.get_run(run_id)
    events = await repo.get_events_after(run_id, 0)
    assert run.status == "passed"
    assert [event.type for event in events].count("run_finished") == 1



async def test_safe_checkpoint_is_durable_and_preserved_for_recovery(repo):
    run_id = await repo.create_run("http://x.test", "Read product details")
    checkpoint = {
        "version": 1,
        "phase": "ready",
        "url": "http://x.test/products",
        "title": "Products",
        "step_index": 2,
        "max_steps": 10,
        "history": [],
        "has_credentials": False,
    }
    await repo.save_checkpoint(run_id, checkpoint)

    assert await repo.get_checkpoint(run_id) == checkpoint
    recoverable = await repo.list_recoverable_runs()
    assert len(recoverable) == 1
    assert recoverable[0]["id"] == run_id
    assert recoverable[0]["checkpoint"]["url"] == "http://x.test/products"
    assert await repo.fail_orphaned_runs() == 0
    assert (await repo.get_run(run_id)).status == "queued"


async def test_action_in_flight_checkpoint_is_not_eligible_for_auto_recovery(repo):
    run_id = await repo.create_run("http://x.test", "Submit a form")
    await repo.set_status(run_id, "running")
    await repo.save_checkpoint(run_id, {
        "version": 1,
        "phase": "action_started",
        "url": "http://x.test/form",
        "has_credentials": False,
        "action": {"action": "click", "element_ref": 2},
    })

    assert await repo.list_recoverable_runs() == []
    assert await repo.fail_orphaned_runs() == 1
    assert (await repo.get_run(run_id)).status == "error"


async def test_recoverable_runs_preserve_their_workspace_identity(repo):
    token = current_workspace_id.set("workspace-a")
    try:
        run_id = await repo.create_run("http://a.test", "Read the page")
        await repo.save_checkpoint(run_id, {
            "version": 1,
            "phase": "ready",
            "url": "http://a.test/products",
            "step_index": 1,
            "max_steps": 5,
            "history": [],
            "has_credentials": False,
        })
    finally:
        current_workspace_id.reset(token)

    # Startup recovery runs without a request workspace context and must
    # discover each eligible run's persisted owner explicitly.
    recoverable = await repo.list_recoverable_runs()
    assert len(recoverable) == 1
    assert recoverable[0]["id"] == run_id
    assert recoverable[0]["workspace_id"] == "workspace-a"
