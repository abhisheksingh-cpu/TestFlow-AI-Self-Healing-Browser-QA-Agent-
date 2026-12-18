"""Real PostgreSQL concurrency tests for execution leases and action fencing.

These tests intentionally run against PostgreSQL: SQLite ignores SELECT FOR UPDATE
and cannot prove the row-locking guarantees required by multi-worker deployments.
"""
import asyncio
import hashlib
import os
import uuid

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.db.repository import RunRepository
from app.db.session import (
    _migrate_verification_contract_uniqueness,
    init_db,
    make_engine,
    make_session_factory,
)
from app.db.tables import (
    MembershipRow,
    RunRow,
    VerificationContractRow,
    UserRow,
    WorkspaceRow,
    current_actor_id,
    current_workspace_id,
)

POSTGRES_URL = os.getenv("TEST_POSTGRES_URL", "")


@pytest.fixture
async def postgres_repo():
    if not POSTGRES_URL:
        pytest.skip("TEST_POSTGRES_URL is required for real PostgreSQL concurrency tests")
    engine = make_engine(POSTGRES_URL)
    await init_db(engine)
    yield RunRepository(make_session_factory(engine))
    await engine.dispose()


async def _create_actor_run(repo: RunRepository) -> tuple[str, str, str, str]:
    suffix = uuid.uuid4().hex[:12]
    actor_id = f"actor-{suffix}"
    workspace_id = f"workspace-{suffix}"
    membership_id = f"membership-{suffix}"
    async with repo._sessions() as session:
        session.add(UserRow(id=actor_id, email=f"{suffix}@example.test", password_hash="x"))
        session.add(WorkspaceRow(id=workspace_id, name="Concurrency test"))
        await session.flush()
        session.add(MembershipRow(
            id=membership_id, user_id=actor_id, workspace_id=workspace_id, role="owner"
        ))
        await session.commit()

    workspace_token = current_workspace_id.set(workspace_id)
    actor_token = current_actor_id.set(actor_id)
    try:
        run_id = await repo.create_run("https://example.test", "Inspect the page")
    finally:
        current_actor_id.reset(actor_token)
        current_workspace_id.reset(workspace_token)
    return run_id, actor_id, workspace_id, membership_id


@pytest.mark.asyncio
async def test_postgres_many_workers_have_exactly_one_recovery_claimant(postgres_repo):
    run_id, _, _, _ = await _create_actor_run(postgres_repo)
    barrier = asyncio.Barrier(8)

    async def claim():
        await barrier.wait()
        return await postgres_repo.claim_recovery(run_id, principal="system-recovery")

    grants = await asyncio.gather(*(claim() for _ in range(8)))
    winners = [grant for grant in grants if grant is not None]
    assert len(winners) == 1
    assert winners[0]["run_id"] == run_id
    assert winners[0]["epoch"] == 1


@pytest.mark.asyncio
async def test_postgres_action_authority_fails_after_membership_revocation(postgres_repo):
    run_id, actor_id, workspace_id, membership_id = await _create_actor_run(postgres_repo)
    workspace_token = current_workspace_id.set(workspace_id)
    actor_token = current_actor_id.set(actor_id)
    try:
        grant = await postgres_repo.claim_execution_lease(run_id, workspace_id, actor_id)
    finally:
        current_actor_id.reset(actor_token)
        current_workspace_id.reset(workspace_token)
    assert grant is not None

    async with postgres_repo._sessions() as session:
        await session.execute(delete(MembershipRow).where(MembershipRow.id == membership_id))
        await session.commit()

    with pytest.raises(PermissionError, match="no longer has permission"):
        await postgres_repo.assert_execution_authority(grant)


@pytest.mark.asyncio
async def test_postgres_stale_epoch_cannot_authorize_a_browser_action(postgres_repo):
    run_id, actor_id, workspace_id, _ = await _create_actor_run(postgres_repo)
    workspace_token = current_workspace_id.set(workspace_id)
    actor_token = current_actor_id.set(actor_id)
    try:
        stale = await postgres_repo.claim_execution_lease(run_id, workspace_id, actor_id)
    finally:
        current_actor_id.reset(actor_token)
        current_workspace_id.reset(workspace_token)
    assert stale is not None

    async with postgres_repo._sessions() as session:
        await session.execute(
            update(RunRow)
            .where(RunRow.id == run_id)
            .values(recovery_epoch=RunRow.recovery_epoch + 1, recovery_claim_token="new-owner")
        )
        await session.commit()

    with pytest.raises(PermissionError, match="lease is no longer valid"):
        await postgres_repo.assert_execution_authority(stale)


@pytest.mark.asyncio
async def test_postgres_populated_contract_migration_scopes_hash_uniqueness(postgres_repo):
    run_a = await postgres_repo.create_run("https://example.test/a", "Inspect A")
    run_b = await postgres_repo.create_run("https://example.test/b", "Inspect B")
    digest = hashlib.sha256(uuid.uuid4().hex.encode("utf-8")).hexdigest()

    async with postgres_repo._sessions() as session:
        connection = await session.connection()
        await connection.exec_driver_sql(
            "ALTER TABLE verification_contracts DROP CONSTRAINT uq_verification_contracts_run_id"
        )
        await connection.exec_driver_sql(
            "ALTER TABLE verification_contracts "
            "ADD CONSTRAINT uq_legacy_run_contract_version UNIQUE (run_id, contract_id, version)"
        )
        await connection.exec_driver_sql(
            "ALTER TABLE verification_contracts "
            "ADD CONSTRAINT uq_legacy_contract_hash UNIQUE (contract_sha256)"
        )
        session.add(VerificationContractRow(
            id=f"legacy-contract-{run_a}", run_id=run_a, workspace_id="legacy",
            contract_id="legacy-contract", version=1, contract_sha256=digest, data={},
        ))
        await session.flush()

        await _migrate_verification_contract_uniqueness(connection)
        await session.commit()

        session.add(VerificationContractRow(
            id=f"second-contract-{run_b}", run_id=run_b, workspace_id="legacy",
            contract_id="legacy-contract", version=1, contract_sha256=digest, data={},
        ))
        await session.commit()

        session.add(VerificationContractRow(
            id=f"duplicate-contract-{run_a}", run_id=run_a, workspace_id="legacy",
            contract_id="other-contract", version=2, contract_sha256="b" * 64, data={},
        ))
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()


@pytest.mark.asyncio
async def test_postgres_duplicate_action_intents_have_one_winner(postgres_repo):
    from datetime import timedelta
    from app.db.tables import utcnow

    run_id, actor_id, workspace_id, membership_id = await _create_actor_run(postgres_repo)
    token = uuid.uuid4().hex
    async with postgres_repo._sessions() as session:
        await session.execute(update(RunRow).where(RunRow.id == run_id).values(
            dispatch_mode="queued_v1", status="running", execution_started_at=utcnow(),
            recovery_epoch=1, recovery_claim_token=token,
            recovery_lease_expires_at=utcnow() + timedelta(minutes=5),
        ))
        await session.commit()
    grant = {
        "run_id": run_id, "workspace_id": workspace_id, "actor_id": actor_id,
        "membership_id": membership_id, "epoch": 1, "token": token,
        "dispatch_mode": "queued_v1",
    }
    barrier = asyncio.Barrier(2)

    async def insert_intent():
        await barrier.wait()
        try:
            return await postgres_repo.begin_action_intent(
                grant, step_ordinal=1, action_kind="click", locator_hash="a" * 64,
                value_fingerprint=None, page_origin_path="https://example.test/checkout",
                action_fingerprint="b" * 64,
            )
        except (IntegrityError, PermissionError):
            return None

    results = await asyncio.gather(insert_intent(), insert_intent())
    assert sum(result is not None for result in results) == 1


@pytest.mark.asyncio
async def test_postgres_action_outcome_races_reaper_with_one_append_only_winner(postgres_repo):
    from datetime import timedelta
    from app.db.tables import ActionOutcomeRow, utcnow

    run_id, actor_id, workspace_id, membership_id = await _create_actor_run(postgres_repo)
    token = uuid.uuid4().hex
    async with postgres_repo._sessions() as session:
        await session.execute(update(RunRow).where(RunRow.id == run_id).values(
            dispatch_mode="queued_v1", status="running", execution_started_at=utcnow(),
            recovery_epoch=1, recovery_claim_token=token,
            recovery_lease_expires_at=utcnow() + timedelta(minutes=5),
        ))
        await session.commit()
    grant = {
        "run_id": run_id, "workspace_id": workspace_id, "actor_id": actor_id,
        "membership_id": membership_id, "epoch": 1, "token": token,
        "dispatch_mode": "queued_v1",
    }
    intent_id = await postgres_repo.begin_action_intent(
        grant, step_ordinal=1, action_kind="click", locator_hash="c" * 64,
        value_fingerprint=None, page_origin_path="https://example.test/checkout",
        action_fingerprint="d" * 64,
    )
    async with postgres_repo._sessions() as session:
        await session.execute(update(RunRow).where(RunRow.id == run_id).values(
            recovery_lease_expires_at=utcnow() - timedelta(seconds=1),
        ))
        await session.commit()

    barrier = asyncio.Barrier(2)

    async def worker_outcome():
        await barrier.wait()
        return await postgres_repo.finish_action_intent(grant, intent_id, outcome="succeeded")

    async def reap():
        await barrier.wait()
        return await postgres_repo.reap_expired_queued_v1_runs()

    await asyncio.gather(worker_outcome(), reap())
    # A skipped reaper pass may see the worker holding the row lock; the next
    # pass closes the started attempt without ever creating a second outcome.
    await postgres_repo.reap_expired_queued_v1_runs()
    async with postgres_repo._sessions() as session:
        outcomes = (await session.execute(
            select(ActionOutcomeRow).where(ActionOutcomeRow.intent_id == intent_id)
        )).scalars().all()
        run = await session.get(RunRow, run_id)
    assert len(outcomes) == 1
    assert outcomes[0].outcome in {"succeeded", "unknown"}
    assert run.status == "inconclusive"
