"""App factory. Run with:  python -m uvicorn app.main:create_app --factory --reload

Dependencies (settings, LLM, browser runtime) can be injected, which is how tests run the
whole API without a real browser or API key.
"""

import asyncio
import logging
import os
import time
from contextlib import AsyncExitStack, asynccontextmanager\nfrom datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.agent.approval import ApprovalGate
from app.agent.checkpoint import open_checkpointer
from app.api.routes import router
from app.api.auth import router as auth_router
from app.browser.base import BrowserRuntime
from app.browser.playwright_browser import PlaywrightRuntime
from app.cache import build_cache
from app.config import Settings, get_settings
from app.db.repository import RunRepository
from app.db.session import init_db, make_engine, make_session_factory
from app.llm.base import LLMClient
from app.llm.factory import build_llm
from app.observability import build_tracer
from app.runner import RunManager
from app.suite_runner import SuiteRunManager
from app.db.tables import ScheduleRow, current_workspace_id, current_actor_id
from sqlalchemy import select, update
from app.models.api import CreateRunRequest\nfrom app.db.tables import ScheduleRow, current_workspace_id, current_actor_id\nfrom sqlalchemy import select, update\nfrom app.models.api import CreateRunRequest

log = logging.getLogger(__name__)


async def _dispatch_queued_v1(
    repo: RunRepository,
    manager: RunManager,
    settings: Settings,
    health: dict[str, float],
) -> None:
    """Opt-in durable dispatcher; heartbeat advances only after a successful cycle."""
    while True:
        try:
            reaped = await repo.reap_expired_queued_v1_runs()
            dispatched = await manager.dispatch_queued_v1_once()
            health["last_success"] = time.monotonic()
            if reaped or dispatched:
                log.info("Queued-v1 worker reaped %d expired attempt(s) and dispatched %d attempt(s)", reaped, dispatched)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Queued-v1 dispatcher cycle failed; the next interval will retry")
        await asyncio.sleep(max(0.5, settings.queued_v1_poll_interval_seconds))


async def _sweep_interrupted_runs(repo: RunRepository, manager: RunManager) -> None:
    """Periodically close expired unknown-outcome runs and restart safe queued runs."""
    while True:
        await asyncio.sleep(30)
        try:
            closed = await repo.fail_orphaned_runs()
            recovered = await manager.recover_interrupted_runs()
            if closed or recovered:
                log.warning(
                    "Recovery sweep closed %d unknown-outcome run(s) and restarted %d never-started run(s)",
                    closed,
                    recovered,
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Interrupted-run recovery sweep failed; the next interval will retry")



async def _run_due_schedules(sessions, repo: RunRepository, manager: RunManager, suite_manager: SuiteRunManager) -> None:
    """Claim due schedules transactionally before dispatch to avoid duplicate fires."""
    while True:
        try:
            now = datetime.now(UTC)
            async with sessions() as db:
                due = (await db.execute(select(ScheduleRow).where(
                    ScheduleRow.enabled.is_(True), ScheduleRow.next_run_at <= now
                ).order_by(ScheduleRow.next_run_at).limit(5))).scalars().all()
                claimed = []
                for row in due:
                    next_at = now + timedelta(minutes=row.interval_minutes)
                    result = await db.execute(update(ScheduleRow).where(
                        ScheduleRow.id == row.id, ScheduleRow.enabled.is_(True),
                        ScheduleRow.next_run_at <= now
                    ).values(next_run_at=next_at, last_run_at=now))
                    if result.rowcount == 1:
                        claimed.append((row.id, row.workspace_id, row.created_by_user_id, row.target_type, row.target_id))
                await db.commit()
            for schedule_id, workspace_id, actor_id, target_type, target_id in claimed:
                workspace_token = current_workspace_id.set(workspace_id)
                actor_token = current_actor_id.set(actor_id)
                execution_id = None
                try:
                    if target_type == "test":
                        test = next((item for item in await repo.list_saved_tests() if item.id == target_id), None)
                        if test is None:
                            log.warning("Schedule %s skipped: saved test %s no longer exists", schedule_id, target_id)
                            continue
                        execution_id = await manager.start_run(CreateRunRequest(url=test.url, goal=test.goal))
                    elif target_type == "suite":
                        execution = await suite_manager.start(target_id)
                        execution_id = execution.id if execution else None
                    else:
                        log.error("Schedule %s has unsupported target type %s", schedule_id, target_type)
                    if execution_id:
                        async with sessions() as db:
                            row = await db.get(ScheduleRow, schedule_id)
                            if row and row.workspace_id == workspace_id:
                                row.last_execution_id = execution_id
                                await db.commit()
                except Exception:
                    log.exception("Scheduled execution failed for schedule %s", schedule_id)
                finally:
                    current_actor_id.reset(actor_token)
                    current_workspace_id.reset(workspace_token)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Schedule worker cycle failed; retrying")
        await asyncio.sleep(15)


def create_app(
    *,
    settings: Settings | None = None,
    llm: LLMClient | None = None,
    runtime: BrowserRuntime | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        if os.getenv("RENDER") and settings.database_url.startswith("sqlite"):
            log.warning(
                "RENDER_STORAGE_WARNING: DATABASE_URL uses SQLite at %s. Render instance "
                "restarts/replacements can discard local database files, including users and "
                "sessions. Configure DATABASE_URL with a durable PostgreSQL database, or mount "
                "a persistent disk and point SQLite to its mounted path.",
                settings.database_url.rsplit("/", 1)[-1],
            )
        engine = make_engine(settings.database_url)
        await init_db(engine)
        sessions = make_session_factory(engine)
        repo = RunRepository(sessions)
        orphaned_runs = await repo.fail_orphaned_runs()
        orphaned_suites = await repo.fail_orphaned_suite_executions()
        if orphaned_runs or orphaned_suites:
            log.warning(
                "Closed %d orphaned runs and %d interrupted suite executions",
                orphaned_runs,
                orphaned_suites,
            )

        async with AsyncExitStack() as stack:
            checkpointer = await open_checkpointer(settings, stack)
            llm_client = llm or build_llm(settings)
            log.info(
                "LLM configuration: provider=%s primary=%s fallback=%s",
                settings.llm_provider,
                settings.gemini_model,
                settings.gemini_fallback_model or "disabled",
            )
            cache = build_cache(settings.redis_url)
            tracer = build_tracer(settings)
            gate = ApprovalGate()
            browser_runtime = runtime or PlaywrightRuntime(settings)
            await browser_runtime.start()
            manager = RunManager(
                repo=repo,
                runtime=browser_runtime,
                llm=llm_client,
                cache=cache,
                settings=settings,
                gate=gate,
                tracer=tracer,
                checkpointer=checkpointer,
            )
            suite_manager = SuiteRunManager(repo=repo, runs=manager, settings=settings)
            recovered_runs = await manager.recover_interrupted_runs()
            if recovered_runs:
                log.warning("Restarted %d queued run(s) that had not issued a browser action", recovered_runs)
            recovery_sweeper = asyncio.create_task(_sweep_interrupted_runs(repo, manager))\n            schedule_worker = asyncio.create_task(_run_due_schedules(sessions, repo, manager, suite_manager))
            queued_dispatcher_health = {"last_success": time.monotonic()}
            queued_dispatcher = (
                asyncio.create_task(_dispatch_queued_v1(repo, manager, settings, queued_dispatcher_health))
                if settings.queued_v1_dispatch_enabled else None
            )
            app.state.browser_runtime_ready = True
            app.state.queued_dispatcher_task = queued_dispatcher
            app.state.queued_dispatcher_health = queued_dispatcher_health if queued_dispatcher else None
            app.state.settings = settings
            app.state.sessions = sessions
            app.state.repo = repo
            app.state.cache = cache
            app.state.manager = manager
            app.state.suite_manager = suite_manager
            app.state.gate = gate
            app.state.llm = llm_client
            log.info("Agent engine: %s | tracing: %s", settings.agent_engine, type(tracer).__name__)
            yield
            app.state.browser_runtime_ready = False
            app.state.queued_dispatcher_task = None
            app.state.queued_dispatcher_health = None
            recovery_sweeper.cancel()
            await asyncio.gather(recovery_sweeper, return_exceptions=True)
            if queued_dispatcher is not None:
                queued_dispatcher.cancel()
                await asyncio.gather(queued_dispatcher, return_exceptions=True)
            await suite_manager.shutdown()
            await manager.shutdown()
            await browser_runtime.close()
            await cache.aclose()
            tracer.close()
        await engine.dispose()

    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.state.browser_runtime_ready = False
    app.state.queued_dispatcher_task = None
    app.state.queued_dispatcher_health = None
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=True,
    )
    app.include_router(auth_router)
    app.include_router(router)

    @app.get("/health")
    async def health() -> dict:
        """Liveness probe for Docker/Render."""
        return {"status": "ok", "app": settings.app_name}

    if settings.demo_site_dir and Path(settings.demo_site_dir).is_dir():
        app.mount("/demo-shop", StaticFiles(directory=settings.demo_site_dir, html=True), name="demo-shop")
    static_ok = bool(settings.static_dir) and (Path(settings.static_dir) / "index.html").is_file()
    if static_ok:
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="ui")
    else:
        log.warning("The dashboard is not served: STATIC_DIR=%r has no index.html", settings.static_dir)

        @app.get("/", include_in_schema=False)
        async def root() -> dict:
            return {
                "app": settings.app_name,
                "dashboard": "not served: set STATIC_DIR to the built dashboard folder (it must contain index.html)",
                "static_dir_setting": settings.static_dir,
                "api_docs": "/docs",
                "health": "/health",
            }

    return app
