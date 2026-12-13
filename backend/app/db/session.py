"""Engine and session factory. One engine per process."""

from sqlalchemy import event, select
from sqlalchemy.orm import Session, with_loader_criteria
from app.db.tables import WorkspaceOwned, current_workspace_id, WorkspaceRow
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.db.tables import Base


def normalize_database_url(url: str) -> str:
    """Providers hand out 'postgresql://'; SQLAlchemy async needs the asyncpg driver name."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+asyncpg://" + url[len(prefix) :]
            break
    if url.startswith("postgresql+asyncpg://"):
        url = url.replace("sslmode=", "ssl=")  # asyncpg spells it 'ssl'
    return url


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
