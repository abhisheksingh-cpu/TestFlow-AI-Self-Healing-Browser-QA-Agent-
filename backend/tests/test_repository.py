import pytest
from sqlalchemy import delete, select

from app.db.repository import RunRepository
from app.db.session import init_db, make_engine, make_session_factory
from app.db.tables import EventRow, RunEvidenceRow, UserRow, WorkspaceRow, MembershipRow, current_workspace_id, current_actor_id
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
    assert run.status == "inconclusive" and run.bug.title == "t"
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
    assert run.status == "inconclusive"
    assert run.summary == "The run did not establish a contract-backed verdict: missing_confirmed_contract."
    assert [event.type for event in events].count("run_finished") == 1


async def test_orphan_recovery_does_not_close_a_finished_run(repo):
    run_id = await repo.create_run("http://x.test", "Sign up and buy")
    await repo.finish_run(run_id, Outcome(status="passed", summary="Already complete"))

    assert await repo.fail_orphaned_runs() == 0
    run = await repo.get_run(run_id)
    events = await repo.get_events_after(run_id, 0)
    assert run.status == "inconclusive"
    assert [event.type for event in events].count("run_finished") == 1



async def test_checkpoint_is_durable_but_recovery_only_uses_run_identity(repo):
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
    recoverable = await repo.list_recoverable_runs(principal="system-recovery")
    assert len(recoverable) == 1
    assert recoverable[0]["id"] == run_id
    assert "checkpoint" not in recoverable[0]
    assert await repo.fail_orphaned_runs() == 0
    assert (await repo.get_run(run_id)).status == "queued"


async def test_persisted_action_intent_blocks_automatic_recovery(repo):
    run_id = await repo.create_run("http://x.test", "Submit a form")
    grant = await repo.claim_execution_lease(run_id, "legacy", None)
    assert grant is not None
    await repo.set_status(run_id, "running", lease_grant=grant)
    await repo.add_event(
        run_id,
        "action_intent",
        {"step_index": 1, "action": "click", "target_label": "Submit"},
        lease_grant=grant,
    )
    assert await repo.list_recoverable_runs(principal="system-recovery") == []
    assert await repo.release_execution_lease(
        run_id, grant["workspace_id"], grant["epoch"], grant["token"]
    ) is True
    assert await repo.fail_orphaned_runs() == 1
    run = await repo.get_run(run_id)
    assert run.status == "error"
    assert "outcome is unknown" in run.summary


async def test_terminal_run_rejects_new_fenced_action_intents(repo):
    run_id = await repo.create_run("http://x.test", "Submit a form")
    grant = await repo.claim_execution_lease(run_id, "legacy", None)
    assert grant is not None
    await repo.set_status(run_id, "running", lease_grant=grant)
    await repo.finish_run(run_id, Outcome(status="cancelled", summary="Cancelled"), lease_grant=grant)
    with pytest.raises(PermissionError, match="lease is no longer valid"):
        await repo.add_event(run_id, "action_intent", {"action": "click"}, lease_grant=grant)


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

    assert await repo.list_recoverable_runs(principal="system-recovery") == []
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

    candidates = await repo.list_recoverable_runs(principal="system-recovery")
    assert len(candidates) == 1
    assert candidates[0]["workspace_id"] == "workspace-a"
    assert candidates[0]["actor_id"] == "actor-a"
    grant = await repo.claim_recovery(run_id, principal="system-recovery")
    assert grant is not None
    assert grant["workspace_id"] == "workspace-a"
    assert grant["actor_id"] == "actor-a"
    assert grant["epoch"] == 1
    assert await repo.claim_recovery(run_id, principal="system-recovery") is None
    assert await repo.release_execution_lease(
        run_id, grant["workspace_id"], grant["epoch"], grant["token"]
    ) is True
    next_grant = await repo.claim_recovery(run_id, principal="system-recovery")
    assert next_grant is not None and next_grant["epoch"] == 2
    assert await repo.release_execution_lease(
        run_id, next_grant["workspace_id"], next_grant["epoch"], next_grant["token"]
    ) is True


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

    assert await repo.list_recoverable_runs(principal="system-recovery") == []
    assert await repo.claim_recovery(run_id, principal="system-recovery") is None


PNG_FIXTURE = bytes((137, 80, 78, 71, 13, 10, 26, 10)) + b"test-png-payload"


async def test_run_screenshots_are_persisted_and_replaceable(repo):
    run_id = await repo.create_run("https://example.test", "Inspect the page")

    await repo.save_screenshot(run_id, 1, PNG_FIXTURE)
    assert await repo.get_screenshot(run_id, 1) == PNG_FIXTURE

    replacement = PNG_FIXTURE + b"-updated"
    await repo.save_screenshot(run_id, 1, replacement)
    assert await repo.get_screenshot(run_id, 1) == replacement
    assert await repo.get_screenshot(run_id, 2) is None


async def test_screenshot_storage_rejects_oversized_payloads(repo):
    run_id = await repo.create_run("https://example.test", "Inspect the page")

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
    async with repo._sessions() as db:
        db.add_all([
            UserRow(id="screenshot-actor", email="screenshot@example.test", password_hash="x"),
            WorkspaceRow(id="screenshot-workspace-a", name="Screenshot workspace"),
        ])
        await db.flush()
        db.add(MembershipRow(
            id="screenshot-membership", user_id="screenshot-actor",
            workspace_id="screenshot-workspace-a", role="owner"
        ))
        await db.commit()

    owner_token = current_workspace_id.set("screenshot-workspace-a")
    actor_token = current_actor_id.set("screenshot-actor")
    try:
        run_id = await repo.create_run("https://example.test", "Inspect the page")
        await repo.save_screenshot(run_id, 1, PNG_FIXTURE)
    finally:
        current_actor_id.reset(actor_token)
        current_workspace_id.reset(owner_token)

    other_token = current_workspace_id.set("screenshot-workspace-b")
    try:
        assert await repo.get_screenshot(run_id, 1) is None
        with pytest.raises(ValueError, match="active workspace"):
            await repo.save_screenshot(run_id, 1, PNG_FIXTURE)
    finally:
        current_workspace_id.reset(other_token)


async def test_recovery_requires_system_principal_and_never_replays_after_a_step(repo):
    run_id = await repo.create_run("https://example.test", "Inspect the page")
    with pytest.raises(PermissionError, match="system-recovery"):
        await repo.claim_recovery(run_id, principal="workspace-user")

    await repo.add_step(run_id, StepRecord(index=1, action="click", status="ok"))
    assert await repo.list_recoverable_runs(principal="system-recovery") == []
    assert await repo.claim_recovery(run_id, principal="system-recovery") is None


async def test_recovery_rejects_runs_that_require_transient_secrets(repo):
    run_id = await repo.create_run(
        "https://example.test", "Inspect the account page", requires_secrets=True
    )
    assert await repo.list_recoverable_runs(principal="system-recovery") == []
    assert await repo.claim_recovery(run_id, principal="system-recovery") is None


async def test_stale_recovery_worker_cannot_release_a_newer_epoch(repo):
    from datetime import timedelta
    from sqlalchemy import update
    from app.db.tables import RunRow, utcnow

    run_id = await repo.create_run("https://example.test", "Inspect the page")
    first = await repo.claim_recovery(run_id, principal="system-recovery")
    assert first is not None

    async with repo._sessions() as db:
        await db.execute(
            update(RunRow)
            .where(RunRow.id == run_id)
            .values(recovery_lease_expires_at=utcnow() - timedelta(seconds=1))
        )
        await db.commit()

    second = await repo.claim_recovery(run_id, principal="system-recovery")
    assert second is not None and second["epoch"] > first["epoch"]
    assert await repo.release_execution_lease(
        run_id, first["workspace_id"], first["epoch"], first["token"]
    ) is False
    assert await repo.release_execution_lease(
        run_id, second["workspace_id"], second["epoch"], second["token"]
    ) is True


async def test_execution_lease_fences_step_writes_after_expiry(repo):
    run_id = await repo.create_run("https://example.test", "Inspect the page")
    grant = await repo.claim_execution_lease(run_id, "legacy", None)
    assert grant is not None
    await repo.add_step(
        run_id, StepRecord(index=1, action="click", status="ok"), lease_grant=grant
    )

    from datetime import timedelta
    from sqlalchemy import update
    from app.db.tables import RunRow, utcnow

    async with repo._sessions() as db:
        await db.execute(
            update(RunRow)
            .where(RunRow.id == run_id)
            .values(recovery_lease_expires_at=utcnow() - timedelta(seconds=1))
        )
        await db.commit()

    with pytest.raises(PermissionError, match="lease"):
        await repo.add_step(
            run_id, StepRecord(index=2, action="click", status="ok"), lease_grant=grant
        )


async def test_execution_lease_is_bound_to_current_workspace_membership(repo):
    async with repo._sessions() as db:
        db.add_all([
            UserRow(id="lease-actor", email="lease@example.test", password_hash="x"),
            WorkspaceRow(id="lease-workspace", name="Lease workspace"),
        ])
        await db.flush()
        db.add(MembershipRow(
            id="lease-membership", user_id="lease-actor",
            workspace_id="lease-workspace", role="member"
        ))
        await db.commit()

    workspace_token = current_workspace_id.set("lease-workspace")
    actor_token = current_actor_id.set("lease-actor")
    try:
        run_id = await repo.create_run("https://example.test", "Inspect the page")
        grant = await repo.claim_execution_lease(run_id, "lease-workspace", "lease-actor")
        assert grant is not None
    finally:
        current_actor_id.reset(actor_token)
        current_workspace_id.reset(workspace_token)

    async with repo._sessions() as db:
        await db.execute(delete(MembershipRow).where(MembershipRow.id == "lease-membership"))
        await db.commit()

    assert await repo.heartbeat_execution_lease(
        run_id, grant["workspace_id"], grant["epoch"], grant["token"]
    ) is False
    with pytest.raises(PermissionError, match="permission"):
        await repo.add_event(run_id, "must_not_write", {}, lease_grant=grant)


async def test_readded_member_does_not_regain_authority_over_an_old_run(repo):
    async with repo._sessions() as db:
        db.add_all([
            UserRow(id="generation-actor", email="generation@example.test", password_hash="x"),
            WorkspaceRow(id="generation-workspace", name="Generation workspace"),
        ])
        await db.flush()
        db.add(MembershipRow(
            id="generation-one", user_id="generation-actor",
            workspace_id="generation-workspace", role="member"
        ))
        await db.commit()

    workspace_token = current_workspace_id.set("generation-workspace")
    actor_token = current_actor_id.set("generation-actor")
    try:
        run_id = await repo.create_run("https://example.test", "Inspect the page")
    finally:
        current_actor_id.reset(actor_token)
        current_workspace_id.reset(workspace_token)

    async with repo._sessions() as db:
        await db.execute(delete(MembershipRow).where(MembershipRow.id == "generation-one"))
        db.add(MembershipRow(
            id="generation-two", user_id="generation-actor",
            workspace_id="generation-workspace", role="member"
        ))
        await db.commit()

    assert await repo.list_recoverable_runs(principal="system-recovery") == []
    assert await repo.claim_recovery(run_id, principal="system-recovery") is None
    assert await repo.fail_orphaned_runs() == 1
    assert (await repo.get_run(run_id)).status == "error"
    async with repo._sessions() as db:
        terminal_event = (await db.execute(
            select(EventRow).where(EventRow.run_id == run_id, EventRow.type == "run_finished")
        )).scalar_one()
        assert terminal_event.workspace_id == "generation-workspace"

    
async def test_only_system_recovery_principal_can_discover_candidates(repo):
    with pytest.raises(PermissionError, match="system-recovery"):
        await repo.list_recoverable_runs(principal="workspace-user")


async def test_orphan_sweeper_preserves_a_run_with_a_live_execution_lease(repo):
    run_id = await repo.create_run("https://example.test", "Inspect the page")
    grant = await repo.claim_execution_lease(run_id, "legacy", None)
    assert grant is not None
    assert await repo.set_status(run_id, "running", lease_grant=grant) is True

    assert await repo.fail_orphaned_runs() == 0
    assert (await repo.get_run(run_id)).status == "running"


async def test_recovery_attempt_limit_closes_a_never_started_run(repo):
    from sqlalchemy import update
    from app.db.tables import RunRow

    run_id = await repo.create_run("https://example.test", "Inspect the page")
    async with repo._sessions() as db:
        await db.execute(
            update(RunRow).where(RunRow.id == run_id).values(recovery_attempts=3)
        )
        await db.commit()

    assert await repo.fail_orphaned_runs() == 1
    assert (await repo.get_run(run_id)).status == "error"



async def test_new_run_cannot_pass_without_a_confirmed_contract(repo):
    run_id = await repo.create_run("https://example.test", "Verify the confirmation message")
    await repo.finish_run(run_id, Outcome(status="passed", summary="The model says it passed"))
    run = await repo.get_run(run_id)
    assert run.status == "inconclusive"
    assert run.reason_code == "missing_confirmed_contract"


async def test_contract_gate_does_not_override_user_cancellation(repo):
    run_id = await repo.create_run("https://example.test", "Verify the confirmation message")
    await repo.finish_run(run_id, Outcome(status="cancelled", summary="User cancelled"))
    run = await repo.get_run(run_id)
    assert run.status == "cancelled"
    assert run.summary == "User cancelled"


async def test_verification_evidence_rows_are_append_only(repo):
    run_id = await repo.create_run("https://example.test", "Verify the confirmation message")
    async with repo._sessions() as db:
        row = RunEvidenceRow(
            evidence_id="evidence-immutable",
            run_id=run_id,
            attempt_id="attempt-1",
            contract_sha256="a" * 64,
            content_sha256="b" * 64,
            complete=True,
            data={},
        )
        db.add(row)
        await db.commit()
        row.complete = False
        with pytest.raises(ValueError, match="append-only"):
            await db.commit()
