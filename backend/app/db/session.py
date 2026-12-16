"""Engine and session factory. One engine per process."""

from sqlalchemy import event, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, with_loader_criteria
from app.db.tables import (
    WorkspaceOwned, current_workspace_id, WorkspaceRow,
    VerificationContractRow, RunEvidenceRow, RequirementAssessmentRow,
    ContractReviewDraftRow, ContractConfirmationRow,
)
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.db.tables import Base


def normalize_database_url(url: str) -> str:
    """Normalize provider URLs for SQLAlchemy's asyncpg driver.

    Neon connection strings may include libpq-only parameters such as
    ``channel_binding``. asyncpg does not accept those as connection keyword
    arguments, so remove them before creating the engine. asyncpg uses ``ssl``
    rather than libpq's ``sslmode`` parameter.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+asyncpg://" + url[len(prefix) :]
            break

    parsed = make_url(url)
    if parsed.drivername == "postgresql+asyncpg":
        query = dict(parsed.query)
        query.pop("channel_binding", None)
        sslmode = query.pop("sslmode", None)
        if sslmode is not None:
            query.setdefault("ssl", sslmode)
        parsed = parsed.set(query=query)

    return parsed.render_as_string(hide_password=False)

def make_engine(database_url: str) -> AsyncEngine:
    return create_async_engine(normalize_database_url(database_url), pool_pre_ping=True)


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    # expire_on_commit=False keeps objects readable after commit (needed in async code)
    return async_sessionmaker(engine, expire_on_commit=False)


@event.listens_for(Session, "do_orm_execute")
def _scope_workspace_queries(state):
    workspace_id = current_workspace_id.get()
    if workspace_id and state.is_select:
        state.statement = state.statement.options(with_loader_criteria(WorkspaceOwned, lambda model: model.workspace_id == workspace_id, include_aliases=True))

@event.listens_for(Session, "before_flush")
def _reject_verification_record_mutations(session, flush_context, instances):
    immutable_types = (VerificationContractRow, RunEvidenceRow, RequirementAssessmentRow, ContractReviewDraftRow, ContractConfirmationRow)
    if any(isinstance(obj, immutable_types) for obj in session.deleted):
        raise ValueError("Verification contracts, evidence and assessments are append-only")
    for obj in session.dirty:
        if isinstance(obj, immutable_types) and session.is_modified(obj, include_collections=True):
            raise ValueError("Verification contracts, evidence and assessments are append-only")


@event.listens_for(Session, "before_flush")
def _assign_workspace_on_insert(session, flush_context, instances):
    workspace_id = current_workspace_id.get()
    if workspace_id:
        for obj in session.new:
            if isinstance(obj, WorkspaceOwned) and obj.workspace_id is None:
                obj.workspace_id = workspace_id

async def init_db(engine: AsyncEngine) -> None:
    """Create schema and attach pre-account records to a legacy workspace."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        result = await conn.execute(select(WorkspaceRow.id).where(WorkspaceRow.id == "legacy"))
        if result.first() is None:
            await conn.execute(WorkspaceRow.__table__.insert().values(id="legacy", name="Legacy workspace"))
        for table in ("runs", "steps", "run_events", "saved_tests", "test_suites", "suite_executions", "learned_workflows"):
            columns = await conn.run_sync(lambda c, table=table: {x["name"] for x in __import__("sqlalchemy").inspect(c).get_columns(table)})
            if "workspace_id" not in columns:
                await conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN workspace_id VARCHAR(32)")
            await conn.exec_driver_sql(f"UPDATE {table} SET workspace_id = 'legacy' WHERE workspace_id IS NULL")
        run_columns = await conn.run_sync(lambda c: {x["name"] for x in __import__("sqlalchemy").inspect(c).get_columns("runs")})
        if "created_by_user_id" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN created_by_user_id VARCHAR(32)")
        if "created_by_membership_id" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN created_by_membership_id VARCHAR(32)")
        await conn.exec_driver_sql(
            "UPDATE runs SET created_by_membership_id = "
            "(SELECT m.id FROM workspace_memberships AS m "
            "WHERE m.workspace_id = runs.workspace_id AND m.user_id = runs.created_by_user_id) "
            "WHERE created_by_membership_id IS NULL AND created_by_user_id IS NOT NULL"
        )
        if "recovery_claimed_at" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN recovery_claimed_at TIMESTAMP")
        if "recovery_lease_expires_at" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN recovery_lease_expires_at TIMESTAMP")
        if "recovery_claim_token" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN recovery_claim_token VARCHAR(64)")
        if "recovery_epoch" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN recovery_epoch INTEGER NOT NULL DEFAULT 0")
        if "requires_secrets" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN requires_secrets BOOLEAN NOT NULL DEFAULT FALSE")
        if "recovery_attempts" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN recovery_attempts INTEGER NOT NULL DEFAULT 0")
        if "verification_required" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN verification_required BOOLEAN NOT NULL DEFAULT FALSE")
        if "verification_attempt_id" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN verification_attempt_id VARCHAR(64)")
