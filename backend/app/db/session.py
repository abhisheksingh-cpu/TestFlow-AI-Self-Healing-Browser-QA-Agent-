"""Engine and session factory. One engine per process."""

from sqlalchemy import event, select, inspect as sa_inspect
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, with_loader_criteria
from app.db.tables import (
    WorkspaceOwned, current_workspace_id, WorkspaceRow,
    VerificationContractRow, RunEvidenceRow, RequirementAssessmentRow,
    ContractReviewDraftRow, ContractConfirmationRow, RunSpecRow, RunIdempotencyRow,
    ActionIntentRow, ActionOutcomeRow,
)
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.db.tables import Base
# Ensure application-knowledge tables are registered in Base.metadata before create_all.
import app.knowledge as _application_knowledge_models
from app.knowledge import ApplicationObservationRow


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
    immutable_types = (
        VerificationContractRow, RunEvidenceRow, RequirementAssessmentRow,
        ContractReviewDraftRow, ContractConfirmationRow, RunSpecRow, RunIdempotencyRow,
        ActionIntentRow, ActionOutcomeRow, ApplicationObservationRow,
    )
    if any(isinstance(obj, immutable_types) for obj in session.deleted):
        raise ValueError("Verification contracts, evidence and assessments are append-only")
    for obj in session.dirty:
        if isinstance(obj, immutable_types) and session.is_modified(obj, include_collections=True):
            raise ValueError("Verification contracts, evidence and assessments are append-only")


@event.listens_for(Session, "before_flush")
def _assign_workspace_on_insert(session, flush_context, instances):
    workspace_id = current_workspace_id.get()
    for obj in session.new:
        if isinstance(obj, WorkspaceOwned) and obj.workspace_id is None:
            if workspace_id:
                obj.workspace_id = workspace_id
            elif isinstance(obj, (VerificationContractRow, RunEvidenceRow, RequirementAssessmentRow)):
                # Unauthenticated compatibility runs are explicitly owned by
                # the legacy workspace rather than left unscoped.
                obj.workspace_id = "legacy"

async def _migrate_verification_contract_uniqueness(conn) -> None:
    """Make each run own exactly one immutable contract snapshot.

    The migration is intentionally fail-closed: ambiguous legacy data or an
    unexpected foreign-key dependency aborts startup rather than rewriting it.
    """
    table_name = "verification_contracts"
    table = Base.metadata.tables[table_name]
    dialect = conn.dialect.name
    columns = await conn.run_sync(
        lambda sync_conn: {column["name"]: column for column in sa_inspect(sync_conn).get_columns(table_name)}
    )
    required_columns = {
        "id", "run_id", "contract_id", "version", "contract_sha256",
        "data", "created_at", "workspace_id",
    }
    if set(columns) != required_columns:
        raise RuntimeError(
            "Cannot migrate verification_contracts: unexpected columns; "
            "manual migration review is required"
        )

    null_run = (await conn.exec_driver_sql(
        "SELECT COUNT(*) FROM verification_contracts WHERE run_id IS NULL"
    )).scalar_one()
    duplicate_run = (await conn.exec_driver_sql(
        "SELECT COUNT(*) FROM (SELECT run_id FROM verification_contracts "
        "GROUP BY run_id HAVING COUNT(*) > 1) AS duplicate_runs"
    )).scalar_one()
    if null_run or duplicate_run:
        raise RuntimeError(
            "Cannot enforce one verification contract per run: "
            f"{null_run} null run_id rows and {duplicate_run} duplicate run_id groups"
        )

    unique_constraints = await conn.run_sync(
        lambda sync_conn: sa_inspect(sync_conn).get_unique_constraints(table_name)
    )
    unique_sets = {tuple(item.get("column_names") or ()) for item in unique_constraints}
    expected_unique_sets = {("run_id",)}

    if dialect == "sqlite":
        # SQLite cannot drop a table-level UNIQUE constraint. Rebuild only when
        # the existing constraint set differs from the desired run_id-only rule.
        if unique_sets != expected_unique_sets or columns["run_id"].get("nullable", True):
            foreign_references = await conn.run_sync(
                lambda sync_conn: [
                    (other.name, fk.get("name"))
                    for other in sa_inspect(sync_conn).get_table_names()
                    if other != table_name
                    for fk in sa_inspect(sync_conn).get_foreign_keys(other)
                    if fk.get("referred_table") == table_name
                ]
            )
            if foreign_references:
                raise RuntimeError(
                    "Cannot rebuild verification_contracts while other tables reference it: "
                    f"{foreign_references}"
                )

            triggers = (await conn.exec_driver_sql(
                "SELECT sql FROM sqlite_master WHERE type='trigger' "
                "AND tbl_name='verification_contracts' AND sql IS NOT NULL"
            )).scalars().all()
            indexes = (await conn.exec_driver_sql(
                "SELECT sql FROM sqlite_master WHERE type='index' "
                "AND tbl_name='verification_contracts' AND sql IS NOT NULL"
            )).scalars().all()
            await conn.exec_driver_sql(
                "CREATE TABLE verification_contracts__new ("
                "id VARCHAR(64) NOT NULL PRIMARY KEY, "
                "run_id VARCHAR(32) NOT NULL REFERENCES runs(id), "
                "contract_id VARCHAR(64) NOT NULL, "
                "version INTEGER NOT NULL, "
                "contract_sha256 VARCHAR(64) NOT NULL, "
                "data JSON NOT NULL, "
                "created_at DATETIME NOT NULL, "
                "workspace_id VARCHAR(32), "
                "CONSTRAINT uq_verification_contracts_run_id UNIQUE (run_id)"
                ")"
            )
            await conn.exec_driver_sql(
                "INSERT INTO verification_contracts__new "
                "(id, run_id, contract_id, version, contract_sha256, data, created_at, workspace_id) "
                "SELECT id, run_id, contract_id, version, contract_sha256, data, created_at, workspace_id "
                "FROM verification_contracts"
            )
            await conn.exec_driver_sql("DROP TABLE verification_contracts")
            await conn.exec_driver_sql(
                "ALTER TABLE verification_contracts__new RENAME TO verification_contracts"
            )
            for index_sql in indexes:
                await conn.exec_driver_sql(index_sql)
            for trigger_sql in triggers:
                await conn.exec_driver_sql(trigger_sql)
    elif dialect == "postgresql":
        # PostgreSQL can replace the constraints transactionally in place.
        for item in unique_constraints:
            column_set = tuple(item.get("column_names") or ())
            if column_set != expected_unique_sets and item.get("name"):
                quoted_name = conn.dialect.identifier_preparer.quote(item["name"])
                await conn.exec_driver_sql(
                    f"ALTER TABLE verification_contracts DROP CONSTRAINT {quoted_name}"
                )
        if ("run_id",) not in unique_sets:
            await conn.exec_driver_sql(
                "ALTER TABLE verification_contracts "
                "ADD CONSTRAINT uq_verification_contracts_run_id UNIQUE (run_id)"
            )
        if columns["run_id"].get("nullable", True):
            await conn.exec_driver_sql(
                "ALTER TABLE verification_contracts ALTER COLUMN run_id SET NOT NULL"
            )
    else:
        raise RuntimeError(
            f"Unsupported database dialect for verification contract migration: {dialect}"
        )

    # The hash remains indexed for integrity lookups, but is deliberately not unique.
    for index in table.indexes:
        await conn.run_sync(lambda sync_conn, index=index: index.create(sync_conn, checkfirst=True))


async def init_db(engine: AsyncEngine) -> None:
    """Create schema and attach pre-account records to a legacy workspace."""
    async with engine.begin() as conn:
        # Existing databases need the referenced composite key before create_all
        # creates the new action-intent foreign key.
        existing_tables = await conn.run_sync(lambda c: set(sa_inspect(c).get_table_names()))
        if "runs" in existing_tables:
            run_columns = await conn.run_sync(
                lambda c: {column["name"] for column in sa_inspect(c).get_columns("runs")}
            )
            if "workspace_id" not in run_columns:
                await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN workspace_id VARCHAR(32)")
            await conn.exec_driver_sql("UPDATE runs SET workspace_id = 'legacy' WHERE workspace_id IS NULL")
            await conn.exec_driver_sql(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_runs_id_workspace_idx ON runs (id, workspace_id)"
            )
        await conn.run_sync(Base.metadata.create_all)
        await _migrate_verification_contract_uniqueness(conn)
        # Additive Test Case Studio migration; existing saved tests remain intact.
        saved_columns = await conn.run_sync(
            lambda c: {column["name"] for column in sa_inspect(c).get_columns("saved_tests")}
        )
        if "folder" not in saved_columns:
            await conn.exec_driver_sql("ALTER TABLE saved_tests ADD COLUMN folder VARCHAR(80) NOT NULL DEFAULT 'General'")
        if "tags" not in saved_columns:
            await conn.exec_driver_sql("ALTER TABLE saved_tests ADD COLUMN tags JSON")
        if "description" not in saved_columns:
            await conn.exec_driver_sql("ALTER TABLE saved_tests ADD COLUMN description TEXT")
        await conn.exec_driver_sql("UPDATE saved_tests SET tags = '[]' WHERE tags IS NULL")
        result = await conn.execute(select(WorkspaceRow.id).where(WorkspaceRow.id == "legacy"))
        if result.first() is None:
            await conn.execute(WorkspaceRow.__table__.insert().values(id="legacy", name="Legacy workspace"))
        for table in ("runs", "steps", "run_events", "saved_tests", "test_suites", "suite_executions", "learned_workflows", "application_explorations"):
            columns = await conn.run_sync(lambda c, table=table: {x["name"] for x in __import__("sqlalchemy").inspect(c).get_columns(table)})
            if "workspace_id" not in columns:
                await conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN workspace_id VARCHAR(32)")
            await conn.exec_driver_sql(f"UPDATE {table} SET workspace_id = 'legacy' WHERE workspace_id IS NULL")

        # Add after legacy workspace-column migration so existing databases are supported.
        await conn.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_runs_id_workspace_idx ON runs (id, workspace_id)"
        )
        for table_name in ("verification_contracts", "run_evidence", "requirement_assessments"):
            await conn.exec_driver_sql(
                f"UPDATE {table_name} SET workspace_id = "
                f"(SELECT workspace_id FROM runs WHERE runs.id = {table_name}.run_id) "
                "WHERE workspace_id IS NULL"
            )
        spec_columns = await conn.run_sync(lambda c: {x["name"] for x in __import__("sqlalchemy").inspect(c).get_columns("run_specs")})
        if "canonical_json" not in spec_columns:
            await conn.exec_driver_sql("ALTER TABLE run_specs ADD COLUMN canonical_json TEXT")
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
        if "dispatch_mode" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN dispatch_mode VARCHAR(24) NOT NULL DEFAULT 'legacy'")
        if "execution_started_at" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN execution_started_at TIMESTAMP")
        if "cancel_requested" not in run_columns:
            await conn.exec_driver_sql("ALTER TABLE runs ADD COLUMN cancel_requested BOOLEAN NOT NULL DEFAULT FALSE")

        # Database-level append-only protection also covers direct SQL writes.
        if conn.dialect.name == "sqlite":
            for table_name in ("action_intents", "action_outcomes"):
                await conn.exec_driver_sql(
                    f"CREATE TRIGGER IF NOT EXISTS trg_{table_name}_no_update "
                    f"BEFORE UPDATE ON {table_name} BEGIN SELECT RAISE(ABORT, 'action journal is append-only'); END"
                )
                await conn.exec_driver_sql(
                    f"CREATE TRIGGER IF NOT EXISTS trg_{table_name}_no_delete "
                    f"BEFORE DELETE ON {table_name} BEGIN SELECT RAISE(ABORT, 'action journal is append-only'); END"
                )
            await conn.exec_driver_sql(
                "CREATE TRIGGER IF NOT EXISTS trg_action_intents_workspace_insert "
                "BEFORE INSERT ON action_intents "
                "WHEN NOT EXISTS (SELECT 1 FROM runs WHERE runs.id = NEW.run_id AND runs.workspace_id = NEW.workspace_id) "
                "BEGIN SELECT RAISE(ABORT, 'action intent workspace mismatch'); END"
            )
            await conn.exec_driver_sql(
                "CREATE TRIGGER IF NOT EXISTS trg_action_outcomes_workspace_insert "
                "BEFORE INSERT ON action_outcomes "
                "WHEN NOT EXISTS (SELECT 1 FROM action_intents i JOIN runs r "
                "ON r.id = NEW.run_id AND r.workspace_id = NEW.workspace_id "
                "WHERE i.id = NEW.intent_id AND i.run_id = NEW.run_id AND i.workspace_id = NEW.workspace_id) "
                "BEGIN SELECT RAISE(ABORT, 'action outcome workspace mismatch'); END"
            )
        elif conn.dialect.name == "postgresql":
            await conn.exec_driver_sql(
                "CREATE OR REPLACE FUNCTION testflow_reject_action_journal_mutation() RETURNS trigger "
                "LANGUAGE plpgsql AS $action_journal$ BEGIN RAISE EXCEPTION 'action journal is append-only'; END; $action_journal$"
            )
            for table_name in ("action_intents", "action_outcomes"):
                await conn.exec_driver_sql(f"DROP TRIGGER IF EXISTS trg_{table_name}_append_only ON {table_name}")
                await conn.exec_driver_sql(
                    f"CREATE TRIGGER trg_{table_name}_append_only BEFORE UPDATE OR DELETE ON {table_name} "
                    "FOR EACH ROW EXECUTE FUNCTION testflow_reject_action_journal_mutation()"
                )

