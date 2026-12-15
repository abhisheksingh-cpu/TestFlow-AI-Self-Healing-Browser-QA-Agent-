import pytest
from sqlalchemy import delete

from app.db.repository import RunRepository
from app.db.session import init_db, make_engine, make_session_factory
from app.db.tables import UserRow, WorkspaceRow, MembershipRow, current_workspace_id, current_actor_id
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



async def test_recovery_persists_workspace_actor_and_requires_current_membership(repo):
    async with repo._sessions() as db:
        db.add_all([
            UserRow(id="actor-a", email="a@example.test", password_hash="x"),
            WorkspaceRow(id="workspace-a", name="A"),
        ])
        await db.flush()
        db.add(MembershipRow(id="membership-a", user_id="actor-a", workspace_id="workspace-a", role="owner"))
        await db.commit()

    workspace_token = current_workspace_id.set("workspace-a")
    actor_token = current_actor_id.set("actor-a")
    try:
        run_id = await repo.create_run("https://example.test", "Inspect the page")
        await repo.save_checkpoint(run_id, {
            "version": 1, "phase": "ready", "url": "https://example.test",
            "step_index": 1, "max_steps": 5, "history": [], "has_credentials": False,
        })
    finally:
        current_actor_id.reset(actor_token)
        current_workspace_id.reset(workspace_token)

    candidates = await repo.list_recoverable_runs()
    assert len(candidates) == 1
    assert candidates[0]["workspace_id"] == "workspace-a"
    assert candidates[0]["actor_id"] == "actor-a"
    assert await repo.claim_recovery(run_id) is True
    assert await repo.claim_recovery(run_id) is False
    await repo.release_recovery_claim(run_id)
    assert await repo.claim_recovery(run_id) is True


async def test_recovery_refuses_runs_when_initiator_membership_was_revoked(repo):
    async with repo._sessions() as db:
        db.add_all([
            UserRow(id="actor-b", email="b@example.test", password_hash="x"),
            WorkspaceRow(id="workspace-b", name="B"),
        ])
        await db.flush()
        db.add(MembershipRow(id="membership-b", user_id="actor-b", workspace_id="workspace-b", role="owner"))
        await db.commit()

    workspace_token = current_workspace_id.set("workspace-b")
    actor_token = current_actor_id.set("actor-b")
    try:
        run_id = await repo.create_run("https://example.test", "Inspect the page")
        await repo.save_checkpoint(run_id, {
            "version": 1, "phase": "ready", "url": "https://example.test",
            "step_index": 1, "max_steps": 5, "history": [], "has_credentials": False,
        })
    finally:
        current_actor_id.reset(actor_token)
        current_workspace_id.reset(workspace_token)

    async with repo._sessions() as db:
        await db.execute(delete(MembershipRow).where(MembershipRow.id == "membership-b"))
        await db.commit()

    assert await repo.list_recoverable_runs() == []
    assert await repo.claim_recovery(run_id) is False


PNG_FIXTURE = bytes((137, 80, 78, 71, 13, 10, 26, 10)) + b"test-png-payload"


async def test_run_screenshots_are_persisted_and_replaceable(repo):
    run_id = await repo.create_run("https://example.test", "Inspect the page")

    await repo.save_screenshot(run_id, 1, PNG_FIXTURE)
    assert await repo.get_screenshot(run_id, 1) == PNG_FIXTURE

    replacement = PNG_FIXTURE + b"-updated"
    await repo.save_screenshot(run_id, 1, replacement)
    assert await repo.get_screenshot(run_id, 1) == replacement
    assert await repo.get_screenshot(run_id, 2) is None


async def test_screenshot_storage_rejects_invalid_and_oversized_payloads(repo):
    run_id = await repo.create_run("https://example.test", "Inspect the page")

    with pytest.raises(ValueError, match="PNG"):
        await repo.save_screenshot(run_id, 1, b"not-a-png")
    with pytest.raises(ValueError, match="8 MB"):
        await repo.save_screenshot(run_id, 1, PNG_FIXTURE + (b"x" * (8 * 1024 * 1024)))


async def test_visual_baselines_are_persisted_and_listed_per_workspace(repo):
    workspace_token = current_workspace_id.set("visual-workspace-a")
    try:
        await repo.save_visual_baseline("homepage", PNG_FIXTURE)
        await repo.save_visual_baseline("homepage", PNG_FIXTURE + b"-v2")
        await repo.save_visual_baseline("checkout", PNG_FIXTURE)
        assert await repo.get_visual_baseline("homepage") == PNG_FIXTURE + b"-v2"
        assert await repo.list_visual_baselines() == ["checkout", "homepage"]
    finally:
        current_workspace_id.reset(workspace_token)

    other_workspace_token = current_workspace_id.set("visual-workspace-b")
    try:
        assert await repo.get_visual_baseline("homepage") is None
        assert await repo.list_visual_baselines() == []
    finally:
        current_workspace_id.reset(other_workspace_token)


async def test_screenshots_cannot_be_read_or_written_across_workspaces(repo):
    owner_token = current_workspace_id.set("screenshot-workspace-a")
    try:
        run_id = await repo.create_run("https://example.test", "Inspect the page")
        await repo.save_screenshot(run_id, 1, PNG_FIXTURE)
    finally:
        current_workspace_id.reset(owner_token)

    other_token = current_workspace_id.set("screenshot-workspace-b")
    try:
        assert await repo.get_screenshot(run_id, 1) is None
        with pytest.raises(ValueError, match="active workspace"):
            await repo.save_screenshot(run_id, 1, PNG_FIXTURE)
    finally:
        current_workspace_id.reset(other_token)
