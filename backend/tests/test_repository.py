import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.db.repository import RunRepository
from app.db.session import init_db, make_engine, make_session_factory
from app.db.tables import (EventRow, RunEvidenceRow, RequirementAssessmentRow, VerificationContractRow, RunSpecRow, RunRow, UserRow, WorkspaceRow, MembershipRow, ContractReviewDraftRow, ContractConfirmationRow, current_workspace_id, current_actor_id)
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
    assert run.status == "inconclusive"
    assert "outcome may be unknown" in run.summary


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


def _confirmed_contract_fixture():
    import hashlib
    from app.agent.contracts import (
        ContractRequirement, ContractScope, EvidenceRecord,
        RequirementEvidenceLink, VerificationContract, VerifierCheck,
        calculate_contract_sha256,
    )

    goal = "Verify the dashboard title."
    check = VerifierCheck(
        verifier_id="page.title", verifier_version="1",
        expected_json='"Dashboard"',
    )
    contract = VerificationContract(
        contract_id="shared-contract", version=1, schema_version=1,
        verbatim_goal=goal,
        goal_sha256=hashlib.sha256(goal.encode("utf-8")).hexdigest(),
        scope=ContractScope(target_origin="https://example.test"),
        requirements=(ContractRequirement(
            requirement_id="title-visible", source_text="Verify the dashboard title.",
            kind="outcome", origin="explicit", check=check, support="supported",
            display_text='The page title is "Dashboard".',
        ),),
        verifier_registry_version="1", confirmed_by="reviewer",
        confirmed_at="2026-12-16T10:00:00Z",
    )
    digest = calculate_contract_sha256(contract)
    return contract.model_copy(update={"contract_sha256": digest}), digest


async def _attach_contract(repo, run_id, contract, digest):
    async with repo._sessions() as db:
        attempt_id = (await db.execute(
            select(RunRow.verification_attempt_id).where(RunRow.id == run_id)
        )).scalar_one()
        db.add(VerificationContractRow(
            id=f"contract-row-{run_id}", run_id=run_id, workspace_id="legacy",
            contract_id=contract.contract_id, version=contract.version,
            contract_sha256=digest, data=contract.model_dump(mode="json"),
        ))
        await db.commit()
    return attempt_id


async def test_identical_contract_hash_can_be_snapshotted_for_two_runs(repo):
    contract, digest = _confirmed_contract_fixture()
    run_a = await repo.create_run("https://example.test", contract.verbatim_goal)
    run_b = await repo.create_run("https://example.test", contract.verbatim_goal)

    await _attach_contract(repo, run_a, contract, digest)
    await _attach_contract(repo, run_b, contract, digest)

    async with repo._sessions() as db:
        rows = (await db.execute(
            select(VerificationContractRow).where(
                VerificationContractRow.contract_sha256 == digest
            )
        )).scalars().all()
    assert {row.run_id for row in rows} == {run_a, run_b}


async def test_database_rejects_a_second_contract_snapshot_for_one_run(repo):
    contract, digest = _confirmed_contract_fixture()
    run_id = await repo.create_run("https://example.test", contract.verbatim_goal)
    await _attach_contract(repo, run_id, contract, digest)

    async with repo._sessions() as db:
        db.add(VerificationContractRow(
            id="duplicate-contract-row", run_id=run_id, workspace_id="legacy",
            contract_id="different-contract", version=2,
            contract_sha256="f" * 64, data=contract.model_dump(mode="json"),
        ))
        with pytest.raises(IntegrityError):
            await db.commit()


async def test_run_b_cannot_reuse_run_a_evidence_or_change_run_a_verdict(repo):
    import hashlib
    from app.agent.contracts import EvidenceRecord, RequirementEvidenceLink

    contract, digest = _confirmed_contract_fixture()
    run_a = await repo.create_run("https://example.test", contract.verbatim_goal)
    run_b = await repo.create_run("https://example.test", contract.verbatim_goal)
    attempt_a = await _attach_contract(repo, run_a, contract, digest)
    await _attach_contract(repo, run_b, contract, digest)

    evidence_id = "evidence-for-run-a"
    content_hash = hashlib.sha256(b"snapshot").hexdigest()
    evidence = EvidenceRecord(
        evidence_id=evidence_id, run_id=run_a, attempt_id=attempt_a,
        contract_sha256=digest, step_sequence=1, browser_context_id="ctx-a",
        origin="https://example.test", captured_at="2026-12-16T10:00:01Z",
        capture_method="dom_snapshot", complete=True, content_sha256=content_hash,
    )
    assessment = RequirementEvidenceLink(
        requirement_id="title-visible", evidence_id=evidence_id,
        verifier_id="page.title", verifier_version="1", verdict="supported",
        assessed_at="2026-12-16T10:00:02Z",
    )
    async with repo._sessions() as db:
        db.add(RunEvidenceRow(
            evidence_id=evidence_id, run_id=run_a, attempt_id=attempt_a,
            contract_sha256=digest, content_sha256=content_hash, complete=True,
            data=evidence.model_dump(mode="json"), workspace_id="legacy",
        ))
        db.add(RequirementAssessmentRow(
            id="assessment-for-run-a", run_id=run_a, attempt_id=attempt_a,
            contract_sha256=digest, requirement_id="title-visible",
            verdict="supported", data=assessment.model_dump(mode="json"),
            workspace_id="legacy",
        ))
        await db.commit()

    await repo.finish_run(run_a, Outcome(status="passed", summary="Verified"))
    assert (await repo.get_run(run_a)).status == "passed"

    await repo.finish_run(run_b, Outcome(status="passed", summary="Should not borrow evidence"))
    assert (await repo.get_run(run_b)).status == "inconclusive"
    assert (await repo.get_run(run_a)).status == "passed"


async def test_evidence_payload_must_match_its_persisted_row_metadata(repo):
    contract, digest = _confirmed_contract_fixture()
    run_id = await repo.create_run("https://example.test", contract.verbatim_goal)
    attempt_id = await _attach_contract(repo, run_id, contract, digest)
    async with repo._sessions() as db:
        db.add(RunEvidenceRow(
            evidence_id="mismatched-evidence", run_id=run_id, attempt_id=attempt_id,
            contract_sha256=digest, content_sha256="b" * 64, complete=True,
            data={
                "evidence_id": "mismatched-evidence", "run_id": "another-run",
                "attempt_id": attempt_id, "contract_sha256": digest,
                "content_sha256": "b" * 64, "step_sequence": 1,
                "browser_context_id": "ctx", "origin": "https://example.test",
                "captured_at": "2026-12-16T10:00:01Z",
                "capture_method": "dom_snapshot", "complete": True,
            },
            workspace_id="legacy",
        ))
        await db.commit()

    await repo.finish_run(run_id, Outcome(status="passed", summary="Must remain inconclusive"))
    assert (await repo.get_run(run_id)).status == "inconclusive"


async def test_queued_v1_attempts_are_excluded_from_legacy_recovery_and_sweep(repo):
    from sqlalchemy import update
    run_id = await repo.create_run("https://example.test", "Inspect the page")
    async with repo._sessions() as db:
        await db.execute(
            update(RunRow).where(RunRow.id == run_id).values(
                dispatch_mode="queued_v1",
                status="running",
            )
        )
        await db.commit()

    assert await repo.list_recoverable_runs(principal="system-recovery") == []
    assert await repo.fail_orphaned_runs() == 0
    assert (await repo.get_run(run_id)).status == "running"


async def test_new_runs_keep_legacy_dispatch_mode_until_queued_dispatch_is_enabled(repo):
    run_id = await repo.create_run("https://example.test", "Inspect the page")
    async with repo._sessions() as db:
        row = await db.get(RunRow, run_id)
        assert row.dispatch_mode == "legacy"
        assert row.execution_started_at is None
        assert row.cancel_requested is False


async def test_queued_v1_claim_can_start_only_once(repo):
    from sqlalchemy import update

    run_id = await repo.create_run("https://example.test", "Inspect the page")
    async with repo._sessions() as db:
        await db.execute(
            update(RunRow).where(RunRow.id == run_id).values(dispatch_mode="queued_v1")
        )
        db.add(RunSpecRow(
            run_id=run_id, workspace_id="legacy", actor_id="legacy-worker",
            spec_version=1, contract_id="contract", contract_revision=1,
            contract_sha256="a" * 64, spec_sha256="b" * 64, data={"spec_version": 1},
        ))
        await db.commit()

    grant = await repo.claim_queued_attempt(run_id)
    assert grant is not None
    # A row-exists check is not sufficient: no canonical bytes or confirmation
    # provenance means this attempt must fail closed before execution.
    assert await repo.start_queued_attempt(grant) is False
    assert await repo.start_queued_attempt(grant) is False
    assert await repo.claim_queued_attempt(run_id) is None

    async with repo._sessions() as db:
        row = await db.get(RunRow, run_id)
        assert row.status == "error"
        assert row.execution_started_at is None


async def test_queued_v1_claim_is_not_available_to_legacy_runs(repo):
    run_id = await repo.create_run("https://example.test", "Inspect the page")
    assert await repo.claim_queued_attempt(run_id) is None



async def test_queued_v1_without_persisted_spec_cannot_be_claimed(repo):
    from sqlalchemy import update

    run_id = await repo.create_run("https://example.test", "Inspect the page")
    async with repo._sessions() as db:
        await db.execute(
            update(RunRow).where(RunRow.id == run_id).values(dispatch_mode="queued_v1")
        )
        await db.commit()

    assert await repo.claim_queued_attempt(run_id) is None


async def test_queued_v1_start_revalidates_spec_contract_confirmation_and_identity(repo):
    import hashlib
    import json
    from app.agent.contracts import (
        ContractRequirement, ContractScope, VerificationContract, VerifierCheck,
        calculate_contract_sha256,
    )

    actor_id = "queued-start-actor"
    workspace_id = "queued-start-workspace"
    membership_id = "queued-start-membership"
    draft_id = "queued-start-draft"
    run_url = "https://example.test/checkout?cart=7"
    goal = "Verify the dashboard title."
    async with repo._sessions() as db:
        db.add(UserRow(id=actor_id, email="queued-start@example.test", password_hash="x"))
        db.add(WorkspaceRow(id=workspace_id, name="Queued start"))
        await db.flush()
        db.add(MembershipRow(
            id=membership_id, workspace_id=workspace_id, user_id=actor_id, role="owner"
        ))
        await db.commit()

    workspace_token = current_workspace_id.set(workspace_id)
    actor_token = current_actor_id.set(actor_id)
    try:
        run_id = await repo.create_run(run_url, goal)
    finally:
        current_actor_id.reset(actor_token)
        current_workspace_id.reset(workspace_token)

    start_url = run_url
    draft_contract = VerificationContract(
        contract_id="queued-start-contract", version=1, schema_version=2,
        verbatim_goal=goal, goal_sha256=hashlib.sha256(goal.encode()).hexdigest(),
        scope=ContractScope(target_origin="https://example.test", start_url=start_url),
        requirements=(ContractRequirement(
            requirement_id="title-visible", source_text=goal, kind="outcome",
            origin="explicit", check=VerifierCheck(
                verifier_id="page.title", verifier_version="1", expected_json='"Dashboard"'
            ), support="supported", display_text='The page title is "Dashboard".',
        ),),
        verifier_registry_version="1",
    )
    digest = calculate_contract_sha256(draft_contract)
    draft_contract = draft_contract.model_copy(update={"contract_sha256": digest})
    confirmed_at = "2026-12-16T10:00:00+00:00"
    confirmed_contract = draft_contract.model_copy(update={
        "confirmed_by": actor_id, "confirmed_at": confirmed_at,
    })
    async with repo._sessions() as db:
        run = await db.get(RunRow, run_id)
        run.dispatch_mode = "queued_v1"
        run.verification_required = True
        db.add(ContractReviewDraftRow(
            id=draft_id, workspace_id=workspace_id, contract_sha256=digest,
            data=draft_contract.model_dump(mode="json"), created_by_user_id=actor_id,
        ))
        from datetime import datetime
        db.add(ContractConfirmationRow(
            id="queued-start-confirmation", workspace_id=workspace_id,
            draft_id=draft_id, contract_sha256=digest,
            confirmed_by_user_id=actor_id,
            confirmed_at=datetime.fromisoformat(confirmed_at),
        ))
        db.add(VerificationContractRow(
            id="queued-start-contract-row", run_id=run_id, workspace_id=workspace_id,
            contract_id=confirmed_contract.contract_id, version=confirmed_contract.version,
            contract_sha256=digest, data=confirmed_contract.model_dump(mode="json"),
        ))
        spec = {
            "spec_version": 1, "run_id": run_id, "workspace_id": workspace_id,
            "actor_id": actor_id, "membership_id": membership_id, "draft_id": draft_id,
            "contract": confirmed_contract.model_dump(mode="json"),
            "contract_id": confirmed_contract.contract_id, "contract_revision": 1,
            "contract_sha256": digest, "start_url": start_url, "goal": goal,
            "engine": {"max_steps": 5}, "egress_policy": {},
            "created_at": "2026-12-16T10:00:00+00:00",
        }
        canonical = json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        db.add(RunSpecRow(
            run_id=run_id, workspace_id=workspace_id, actor_id=actor_id,
            spec_version=1, contract_id=confirmed_contract.contract_id,
            contract_revision=1, contract_sha256=digest,
            spec_sha256=hashlib.sha256(canonical.encode()).hexdigest(),
            canonical_json=canonical, data=spec,
        ))
        await db.commit()

    grant = await repo.claim_queued_attempt(run_id)
    assert grant is not None
    assert await repo.start_queued_attempt(grant) is True
    assert await repo.start_queued_attempt(grant) is False
    run = await repo.get_run(run_id)
    assert run.status == "running"



async def test_queued_v1_cancel_before_start_is_durable_and_invalidates_claim(repo):
    from sqlalchemy import update
    run_id = await repo.create_run("https://example.test", "Inspect the page")
    async with repo._sessions() as db:
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(dispatch_mode="queued_v1"))
        await db.commit()
    assert await repo.request_queued_v1_cancellation(run_id) == "cancelled"
    assert await repo.claim_queued_attempt(run_id) is None
    assert (await repo.get_run(run_id)).status == "cancelled"


async def test_queued_v1_running_cancel_persists_cooperative_request(repo):
    from datetime import datetime, timezone
    from sqlalchemy import update
    run_id = await repo.create_run("https://example.test", "Inspect the page")
    async with repo._sessions() as db:
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(
            dispatch_mode="queued_v1", status="running",
            execution_started_at=datetime.now(timezone.utc),
        ))
        await db.commit()
    assert await repo.request_queued_v1_cancellation(run_id) == "requested"
    assert await repo.request_queued_v1_cancellation(run_id) == "requested"
    async with repo._sessions() as db:
        row = await db.get(RunRow, run_id)
        assert row.status == "running"
        assert row.cancel_requested is True



async def test_queued_v1_durable_cancel_is_observed_at_browser_action_guard(repo):
    import asyncio
    from datetime import datetime, timezone
    from sqlalchemy import update

    run_id = await repo.create_run("https://example.test", "Inspect the page")
    async with repo._sessions() as db:
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(dispatch_mode="queued_v1"))
        await db.commit()
    grant = await repo.claim_execution_lease(run_id, "legacy", None)
    assert grant is not None
    async with repo._sessions() as db:
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(
            status="running", execution_started_at=datetime.now(timezone.utc),
        ))
        await db.commit()
    assert await repo.request_queued_v1_cancellation(run_id) == "requested"
    with pytest.raises(asyncio.CancelledError):
        await repo.assert_execution_authority(grant)


async def test_queued_v1_finalizer_turns_durable_cancel_into_cancelled_terminal_state(repo):
    from datetime import datetime, timezone
    from sqlalchemy import update

    run_id = await repo.create_run("https://example.test", "Inspect the page")
    async with repo._sessions() as db:
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(dispatch_mode="queued_v1"))
        await db.commit()
    grant = await repo.claim_execution_lease(run_id, "legacy", None)
    assert grant is not None
    async with repo._sessions() as db:
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(
            status="running", execution_started_at=datetime.now(timezone.utc),
            cancel_requested=True,
        ))
        await db.commit()
    await repo.finish_run(run_id, Outcome(status="passed", summary="Should not pass"), lease_grant=grant)
    run = await repo.get_run(run_id)
    assert run.status == "cancelled"
    assert run.summary == "Run cancelled by a durable cancellation request."


async def test_queued_v1_discovery_and_spec_loader_verify_canonical_inputs(repo):
    import hashlib
    import json
    from sqlalchemy import update
    from app.db.tables import RunSpecRow

    run_id = await repo.create_run("https://example.test", "Inspect the page")
    data = {
        "spec_version": 1, "run_id": run_id, "workspace_id": "legacy",
        "actor_id": "queued-actor", "contract_id": "contract-a",
        "contract_revision": 1, "contract_sha256": "c" * 64,
    }
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    async with repo._sessions() as db:
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(dispatch_mode="queued_v1"))
        db.add(RunSpecRow(
            run_id=run_id, workspace_id="legacy", actor_id="queued-actor",
            spec_version=1, contract_id="contract-a", contract_revision=1,
            contract_sha256="c" * 64, spec_sha256=hashlib.sha256(canonical.encode()).hexdigest(),
            canonical_json=canonical, data=data,
        ))
        await db.commit()

    assert await repo.list_queued_v1_run_ids() == [run_id]
    assert await repo.get_queued_run_spec(run_id) == data


async def test_queued_v1_spec_loader_rejects_tampered_canonical_bytes(repo):
    import hashlib
    import json
    from sqlalchemy import update
    from app.db.tables import RunSpecRow

    run_id = await repo.create_run("https://example.test", "Inspect the page")
    data = {
        "spec_version": 1, "run_id": run_id, "workspace_id": "legacy",
        "actor_id": "queued-actor", "contract_id": "contract-a",
        "contract_revision": 1, "contract_sha256": "c" * 64,
    }
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    async with repo._sessions() as db:
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(dispatch_mode="queued_v1"))
        db.add(RunSpecRow(
            run_id=run_id, workspace_id="legacy", actor_id="queued-actor",
            spec_version=1, contract_id="contract-a", contract_revision=1,
            contract_sha256="c" * 64, spec_sha256=hashlib.sha256(canonical.encode()).hexdigest(),
            canonical_json=canonical + " ", data=data,
        ))
        await db.commit()

    with pytest.raises(ValueError, match="hash"):
        await repo.get_queued_run_spec(run_id)


async def test_queued_v1_reaper_closes_expired_started_attempt_without_replay(repo):
    from datetime import timedelta
    from sqlalchemy import update
    from app.db.tables import utcnow

    run_id = await repo.create_run("https://example.test", "Submit a form")
    async with repo._sessions() as db:
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(
            dispatch_mode="queued_v1", status="running",
            execution_started_at=utcnow() - timedelta(minutes=2),
            recovery_epoch=7, recovery_claim_token="stale-token",
            recovery_lease_expires_at=utcnow() - timedelta(seconds=1),
        ))
        await db.commit()

    assert await repo.reap_expired_queued_v1_runs() == 1
    run = await repo.get_run(run_id)
    assert run.status == "error"
    assert "outcome is unknown" in run.summary
    async with repo._sessions() as db:
        row = await db.get(RunRow, run_id)
        assert row.recovery_epoch == 8
        assert row.recovery_claim_token is None
        assert row.recovery_lease_expires_at is None
    assert await repo.reap_expired_queued_v1_runs() == 0


async def test_queued_v1_reaper_does_not_close_a_renewed_lease(repo):
    from datetime import timedelta
    from sqlalchemy import update
    from app.db.tables import utcnow

    run_id = await repo.create_run("https://example.test", "Inspect the page")
    async with repo._sessions() as db:
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(
            dispatch_mode="queued_v1", status="running",
            execution_started_at=utcnow() - timedelta(minutes=2),
            recovery_epoch=2, recovery_claim_token="live-token",
            recovery_lease_expires_at=utcnow() + timedelta(minutes=5),
        ))
        await db.commit()

    assert await repo.reap_expired_queued_v1_runs() == 0
    assert (await repo.get_run(run_id)).status == "running"


async def test_queued_v1_reaper_closes_claim_exhausted_never_started_attempt(repo):
    from datetime import timedelta
    from sqlalchemy import update
    from app.db.tables import utcnow

    run_id = await repo.create_run("https://example.test", "Inspect the page")
    async with repo._sessions() as db:
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(
            dispatch_mode="queued_v1", recovery_attempts=5,
            recovery_epoch=5, recovery_claim_token="expired-claim",
            recovery_lease_expires_at=utcnow() - timedelta(seconds=1),
        ))
        await db.commit()

    assert await repo.reap_expired_queued_v1_runs() == 1
    run = await repo.get_run(run_id)
    assert run.status == "error"
    assert "claim attempts" in run.summary


async def test_queued_v1_action_journal_unknown_forces_inconclusive_and_is_append_only(repo):
    from datetime import timedelta
    from sqlalchemy import update
    from app.db.tables import ActionIntentRow, ActionOutcomeRow, utcnow

    actor_id = "journal-actor"
    run_id = await repo.create_run("https://example.test/checkout", "Submit an order")
    token = "journal-lease-token"
    async with repo._sessions() as db:
        db.add(UserRow(id=actor_id, email="journal-actor@example.test", password_hash="x"))
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(
            dispatch_mode="queued_v1",
            status="running",
            execution_started_at=utcnow(),
            created_by_user_id=actor_id,
            recovery_epoch=4,
            recovery_claim_token=token,
            recovery_lease_expires_at=utcnow() + timedelta(minutes=5),
        ))
        await db.commit()

    grant = {
        "run_id": run_id,
        "workspace_id": "legacy",
        "actor_id": actor_id,
        "membership_id": None,
        "epoch": 4,
        "token": token,
        "dispatch_mode": "queued_v1",
    }
    intent_id = await repo.begin_action_intent(
        grant,
        step_ordinal=1,
        action_kind="click",
        locator_hash="a" * 64,
        value_fingerprint=None,
        page_origin_path="https://example.test/checkout",
        action_fingerprint="b" * 64,
    )
    assert await repo.finish_action_intent(
        grant, intent_id, outcome="unknown", reason_code="browser_dispatch_error",
        error_class="TimeoutError",
    )
    assert not await repo.finish_action_intent(grant, intent_id, outcome="succeeded")

    await repo.finish_run(run_id, Outcome(status="passed", summary="The agent said it passed"), lease_grant=grant)
    run = await repo.get_run(run_id)
    assert run.status == "inconclusive"
    assert run.metrics["reason_code"] == "ACTION_OUTCOME_UNKNOWN"

    async with repo._sessions() as db:
        with pytest.raises(Exception):
            await db.execute(
                update(ActionIntentRow).where(ActionIntentRow.id == intent_id).values(action_kind="type")
            )
            await db.commit()
        await db.rollback()
        with pytest.raises(Exception):
            await db.execute(delete(ActionIntentRow).where(ActionIntentRow.id == intent_id))
            await db.commit()
        await db.rollback()
        outcome = await db.get(ActionOutcomeRow, intent_id)
        assert outcome.outcome == "unknown"


async def test_queued_v1_finalizer_closes_open_action_intent_as_unknown(repo):
    from datetime import timedelta
    from sqlalchemy import update
    from app.db.tables import ActionOutcomeRow, utcnow

    actor_id = "journal-open-actor"
    run_id = await repo.create_run("https://example.test/checkout", "Submit an order")
    token = "journal-open-token"
    async with repo._sessions() as db:
        db.add(UserRow(id=actor_id, email="journal-open@example.test", password_hash="x"))
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(
            dispatch_mode="queued_v1",
            status="running",
            execution_started_at=utcnow(),
            created_by_user_id=actor_id,
            recovery_epoch=3,
            recovery_claim_token=token,
            recovery_lease_expires_at=utcnow() + timedelta(minutes=5),
        ))
        await db.commit()

    grant = {
        "run_id": run_id, "workspace_id": "legacy", "actor_id": actor_id,
        "membership_id": None, "epoch": 3, "token": token, "dispatch_mode": "queued_v1",
    }
    intent_id = await repo.begin_action_intent(
        grant, step_ordinal=1, action_kind="type", locator_hash="c" * 64,
        value_fingerprint="d" * 64, page_origin_path="https://example.test/checkout",
        action_fingerprint="e" * 64,
    )
    await repo.finish_run(run_id, Outcome(status="passed", summary="Must not pass"), lease_grant=grant)
    run = await repo.get_run(run_id)
    assert run.status == "inconclusive"
    async with repo._sessions() as db:
        outcome = await db.get(ActionOutcomeRow, intent_id)
        assert outcome.outcome == "unknown"
        assert outcome.recorded_by == "finalizer"


async def test_queued_v1_reaper_closes_open_action_intents_as_unknown(repo):
    from datetime import timedelta
    from sqlalchemy import update
    from app.db.tables import ActionIntentRow, ActionOutcomeRow, utcnow

    actor_id = "journal-reaper-actor"
    run_id = await repo.create_run("https://example.test/checkout", "Submit an order")
    async with repo._sessions() as db:
        db.add(UserRow(id=actor_id, email="journal-reaper@example.test", password_hash="x"))
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(
            dispatch_mode="queued_v1", status="running", execution_started_at=utcnow(), created_by_user_id=actor_id,
            recovery_epoch=9, recovery_claim_token="expired-journal-token",
            execution_started_at=utcnow() - timedelta(minutes=2),
            recovery_lease_expires_at=utcnow() - timedelta(seconds=1),
        ))
        db.add(ActionIntentRow(
            id="journal-reaper-intent", run_id=run_id, workspace_id="legacy",
            actor_id=actor_id, step_ordinal=1, attempt_no=1,
            action_kind="click", effect_class="side_effecting",
            locator_hash="1" * 64, value_fingerprint=None,
            page_origin_path="https://example.test/checkout",
            action_fingerprint="2" * 64, lease_epoch=9, worker_id="worker-a",
        ))
        await db.commit()

    assert await repo.reap_expired_queued_v1_runs() == 1
    run = await repo.get_run(run_id)
    assert run.status == "inconclusive"
    async with repo._sessions() as db:
        outcome = await db.get(ActionOutcomeRow, "journal-reaper-intent")
        assert outcome.outcome == "unknown"
        assert outcome.reason_code == "worker_lost_with_open_intent"
        assert outcome.recorded_by == "reaper"


async def test_action_intent_rejects_duplicate_step_and_cross_workspace_reference(repo):
    from datetime import timedelta
    from sqlalchemy import update
    from app.db.tables import ActionIntentRow, utcnow

    actor_id = "journal-fence-actor"
    run_id = await repo.create_run("https://example.test/checkout", "Submit an order")
    token = "journal-fence-token"
    async with repo._sessions() as db:
        db.add(UserRow(id=actor_id, email="journal-fence@example.test", password_hash="x"))
        await db.execute(update(RunRow).where(RunRow.id == run_id).values(
            dispatch_mode="queued_v1", status="running", created_by_user_id=actor_id,
            recovery_epoch=2, recovery_claim_token=token,
            recovery_lease_expires_at=utcnow() + timedelta(minutes=5),
        ))
        await db.commit()
    grant = {
        "run_id": run_id, "workspace_id": "legacy", "actor_id": actor_id,
        "membership_id": None, "epoch": 2, "token": token, "dispatch_mode": "queued_v1",
    }
    args = {
        "step_ordinal": 1, "action_kind": "click", "locator_hash": "3" * 64,
        "value_fingerprint": None, "page_origin_path": "https://example.test/checkout",
        "action_fingerprint": "4" * 64,
    }
    await repo.begin_action_intent(grant, **args)
    with pytest.raises(IntegrityError):
        await repo.begin_action_intent(grant, **args)

    async with repo._sessions() as db:
        db.add(ActionIntentRow(
            id="cross-workspace-intent", run_id=run_id, workspace_id="another-workspace",
            actor_id=actor_id, step_ordinal=2, attempt_no=1,
            action_kind="click", effect_class="side_effecting",
            locator_hash=None, value_fingerprint=None,
            page_origin_path="https://example.test/",
            action_fingerprint="5" * 64, lease_epoch=2, worker_id="worker-a",
        ))
        with pytest.raises(IntegrityError):
            await db.commit()
