"""Run lifecycle: start a run in the background, store progress, enforce limits."""

import asyncio
import logging
import time
from pathlib import Path
from typing import Any

from app.agent.approval import ApprovalGate
from app.agent.factory import build_agent
from app.agent.parser import ActionParseError
from app.agent.pagination_execution import execute_pagination_scope
from app.browser.base import ActionError, BrowserRuntime
from app.cache import Cache
from app.config import Settings
from app.db.repository import RunRepository
from app.db.tables import current_workspace_id, current_actor_id
from app.llm.base import LLMClient, LLMError
from app.memory_probe import log_memory
from app.models.agent import Outcome, StepRecord
from app.agent.contract_execution import capture_contract_evidence
from app.models.api import CreateRunRequest
from app.observability import Tracer, metrics_fields, start_metrics
from app.security import UrlNotAllowedError, redact, validate_url

log = logging.getLogger(__name__)


_CGROUP_ROOT = Path("/sys/fs/cgroup")
_CGROUP_UNLIMITED = 1 << 60


def _read_stat_value(stat_path: Path, key: str) -> int:
    """Return a non-negative cgroup statistic, or zero if unavailable/invalid."""
    try:
        for line in stat_path.read_text().splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] == key:
                return max(0, int(parts[1]))
    except (OSError, ValueError):
        pass
    return 0


def _container_memory_usage_percent(root: Path = _CGROUP_ROOT) -> float | None:
    """Estimate cgroup working-set memory, excluding inactive file cache.

    Supports cgroup v2 and v1. Returns None when no finite cgroup limit
    can be read; callers should then retain their existing no-measurement
    behavior rather than treating an unavailable reading as zero.
    """
    candidates = (
        # cgroup v2
        (root / "memory.current", root / "memory.max", root / "memory.stat", "inactive_file"),
        # cgroup v1
        (
            root / "memory" / "memory.usage_in_bytes",
            root / "memory" / "memory.limit_in_bytes",
            root / "memory" / "memory.stat",
            "total_inactive_file",
        ),
    )

    for usage_path, limit_path, stat_path, cache_key in candidates:
        try:
            usage = int(usage_path.read_text().strip())
            limit_raw = limit_path.read_text().strip()
            if limit_raw == "max":
                continue
            limit = int(limit_raw)
        except (OSError, ValueError):
            continue

        if usage < 0 or limit <= 0 or limit >= _CGROUP_UNLIMITED:
            continue

        # Missing or malformed stats conservatively fall back to raw usage.
        reclaimable = min(_read_stat_value(stat_path, cache_key), usage)
        working_set = usage - reclaimable
        return min(100.0, working_set * 100.0 / limit)

    return None

def unexpected_error_summary(exc: Exception, credentials: dict[str, str]) -> str:
    """Return a useful, bounded diagnostic without leaking runtime credentials."""
    message = redact(str(exc).strip(), credentials).replace("\n", " ").replace("\r", " ")
    if not message:
        message = "No exception message was provided"
    return f"Unexpected error ({type(exc).__name__}): {message[:240]}"


def _queued_v1_public_policy_error(spec: dict, settings: Settings) -> tuple[str, str] | None:
    """Fail closed unless queued-v1 is a public, unauthenticated execution."""
    if any(spec.get(key) for key in ("credentials", "credential_refs", "auth", "auth_binding")):
        return (
            "queued_auth_not_supported",
            "Queued contract execution currently supports public unauthenticated targets only.",
        )
    egress = spec.get("egress_policy") or {}
    if settings.allow_private_urls or egress.get("allow_private_urls") is not False:
        return (
            "queued_private_target_policy",
            "Queued contract execution requires private-network access to be disabled.",
        )
    return None


def _install_queued_v1_browser_safety(browser: Any, repo: RunRepository, grant: dict) -> None:
    """Require and install both per-action authority and durable journaling hooks."""
    set_guard = getattr(browser, "set_action_guard", None)
    set_journal = getattr(browser, "set_action_journal", None)
    missing = []
    if not callable(set_guard):
        missing.append("action authority guard")
    if not callable(set_journal):
        missing.append("durable action journal")
    if missing:
        raise RuntimeError(
            "Queued-v1 browser runtime is missing required safety capabilities: "
            + ", ".join(missing)
        )

    set_guard(lambda: repo.assert_execution_authority(grant))
    set_journal(
        lambda **kwargs: repo.begin_action_intent(grant, **kwargs),
        lambda intent_id, **kwargs: repo.finish_action_intent(grant, intent_id, **kwargs),
    )


class DbRecorder:
    """Implements the agent Recorder interface with durable database-backed evidence."""

    def __init__(self, repo: RunRepository, run_id: str, data_dir: Path | None = None, lease_grant: dict | None = None) -> None:
        self._repo = repo
        self._run_id = run_id
        self._lease_grant = lease_grant

    async def application_context(self, page_url: str) -> dict:
        return await self._repo.get_application_context(page_url)

    async def event(self, type_: str, data: dict) -> None:
        payload = dict(data)
        knowledge = payload.pop("_application_knowledge", None)
        await self._repo.add_event(self._run_id, type_, payload, lease_grant=self._lease_grant)
        if type_ == "observation" and isinstance(knowledge, dict):
            try:
                await self._repo.capture_application_observation(self._run_id, knowledge)
            except Exception:
                # Knowledge capture is best-effort and must never fail an otherwise valid QA run.
                log.warning("Could not persist application knowledge for run %s", self._run_id, exc_info=True)

    async def step(self, step: StepRecord) -> None:
        await self._repo.add_step(self._run_id, step, lease_grant=self._lease_grant)
        await self.event("step_result", step.model_dump())

    async def screenshot(self, index: int, png: bytes) -> str:
        await self._repo.save_screenshot(self._run_id, index, png, lease_grant=self._lease_grant)
        return f"/api/runs/{self._run_id}/steps/{index}/screenshot"

    async def checkpoint(self, data: dict) -> None:
        await self._repo.save_checkpoint(self._run_id, data, lease_grant=self._lease_grant)


class RunManager:
    def __init__(
        self,
        *,
        repo: RunRepository,
        runtime: BrowserRuntime,
        llm: LLMClient,
        cache: Cache,
        settings: Settings,
        gate: ApprovalGate | None = None,
        tracer: Tracer | None = None,
        checkpointer: Any | None = None,
    ) -> None:
        self._repo = repo
        self._runtime = runtime
        self._llm = llm
        self._cache = cache
        self._settings = settings
        self._gate = gate or ApprovalGate()
        self._tracer = tracer or Tracer()
        self._checkpointer = checkpointer
        self._tasks: dict[str, asyncio.Task] = {}
        # Volatile task recordings: never written to the database or durable disk.
        self._recordings: dict[str, tuple[bytes, str, float]] = {}
        self._slots = asyncio.Semaphore(settings.max_concurrent_runs)  # one browser per slot

    def save_temporary_recording(self, run_id: str, webm: bytes) -> None:
        """Keep a small recording in process memory for this task only (30-minute TTL)."""
        self._purge_expired_recordings()
        if webm and len(webm) <= 20 * 1024 * 1024:
            expires_at = time.monotonic() + 1800
            self._recordings[run_id] = (webm, current_workspace_id.get() or "legacy", expires_at)
            asyncio.get_running_loop().call_later(1800, self._expire_temporary_recording, run_id, expires_at)

    def _expire_temporary_recording(self, run_id: str, expires_at: float) -> None:
        item = self._recordings.get(run_id)
        if item is not None and item[2] == expires_at:
            self._recordings.pop(run_id, None)

    def get_temporary_recording(self, run_id: str) -> bytes | None:
        self._purge_expired_recordings()
        item = self._recordings.get(run_id)
        if item is None or item[1] != (current_workspace_id.get() or "legacy"):
            return None
        return item[0]

    def delete_temporary_recording(self, run_id: str) -> None:
        item = self._recordings.get(run_id)
        if item is not None and item[1] == (current_workspace_id.get() or "legacy"):
            self._recordings.pop(run_id, None)

    def _purge_expired_recordings(self) -> None:
        now = time.monotonic()
        for key, (_, _, expires_at) in list(self._recordings.items()):
            if expires_at <= now:
                self._recordings.pop(key, None)

    async def recover_interrupted_runs(self) -> int:
        """Restart only queued runs proven not to have issued a browser action."""
        if self._settings.agent_engine != "loop":
            return 0
        candidates = await self._repo.list_recoverable_runs(principal="system-recovery")
        started = 0
        for item in candidates:
            run_id = item["id"]
            if run_id in self._tasks:
                continue
            grant = await self._repo.claim_recovery(run_id, principal="system-recovery")
            if grant is None:
                continue
            task = asyncio.create_task(
                self._execute(
                    run_id, item["url"], item["goal"], {}, self._settings.max_steps_default,
                    workspace_id=grant["workspace_id"],
                    actor_id=grant["actor_id"],
                    execution_grant=grant,
                )
            )
            self._tasks[run_id] = task
            task.add_done_callback(lambda _t, key=run_id: self._tasks.pop(key, None))
            started += 1
        return started

    async def start_run(self, request: CreateRunRequest) -> str:
        """Validate, store, and start a run. Returns immediately with the run id."""
        assert request.url is not None and request.goal is not None  # a scenario was already turned into these
        url = str(request.url)
        await validate_url(url, allow_private=self._settings.allow_private_urls)  # SSRF guard
        workspace_id = current_workspace_id.get() or "legacy"
        actor_id = current_actor_id.get()
        run_id = await self._repo.create_run(url, request.goal, requires_secrets=bool(request.credentials))
        lease_grant = await self._repo.claim_execution_lease(run_id, workspace_id, actor_id)
        if lease_grant is None:
            raise PermissionError("The initiating actor no longer has execution permission in this workspace")
        max_steps = min(request.max_steps or self._settings.max_steps_default, 30)
        pagination_scope = request.pagination_scope.model_dump(mode="json") if request.pagination_scope is not None else None
        task = asyncio.create_task(
            self._execute(
                run_id, url, request.goal, dict(request.credentials or {}), max_steps,
                pagination_scope=pagination_scope,
                workspace_id=workspace_id,
                actor_id=actor_id,
                execution_grant=lease_grant,
            )
        )
        self._tasks[run_id] = task
        task.add_done_callback(lambda _t: self._tasks.pop(run_id, None))
        return run_id

    async def dispatch_queued_v1_once(self) -> int:
        """Claim and start queued-v1 attempts only when a browser slot is available."""
        available = max(0, self._settings.max_concurrent_runs - len(self._tasks))
        if available == 0:
            return 0
        candidates = await self._repo.list_queued_v1_run_ids(
            limit=min(available, self._settings.queued_v1_claim_limit)
        )
        dispatched = 0
        for run_id in candidates:
            if len(self._tasks) >= self._settings.max_concurrent_runs:
                break
            grant = await self._repo.claim_queued_attempt(run_id)
            if grant is None:
                continue
            try:
                spec = await self._repo.get_queued_run_spec(run_id)
                policy_error = _queued_v1_public_policy_error(spec, self._settings)
                if policy_error is not None:
                    reason_code, summary = policy_error
                    await self._repo.reject_queued_attempt(
                        grant, reason_code=reason_code, summary=summary,
                    )
                    continue
                engine = spec.get("engine") or {}
                expected = {
                    "llm_provider": self._settings.llm_provider,
                    "model": self._settings.active_model,
                    "fallback_model": self._settings.gemini_fallback_model if self._settings.llm_provider == "gemini" else "",
                    "use_vision": self._settings.use_vision,
                    "agent_engine": self._settings.agent_engine,
                    "require_approval": self._settings.require_approval,
                    "approval_timeout_seconds": self._settings.approval_timeout_seconds,
                    "max_actions_per_call": self._settings.max_actions_per_call,
                    "max_heal_attempts": self._settings.max_heal_attempts,
                    "max_elements": self._settings.max_elements,
                    "run_timeout_seconds": self._settings.run_timeout_seconds,
                    "browser_engine": self._settings.browser_engine,
                    "headless": self._settings.headless,
                    "page_timeout_ms": self._settings.page_timeout_ms,
                    "action_timeout_ms": self._settings.action_timeout_ms,
                }
                egress = spec.get("egress_policy") or {}
                expected_egress = {
                    "allow_private_urls": self._settings.allow_private_urls,
                    "allowed_domains": sorted(self._settings.allowed_domain_set),
                }
                if any(engine.get(key) != value for key, value in expected.items()):
                    await self._repo.reject_queued_attempt(
                        grant,
                        reason_code="queued_engine_configuration_changed",
                        summary="Queued execution was not started because the worker configuration differs from the immutable run spec.",
                    )
                    continue
                if egress != expected_egress:
                    await self._repo.reject_queued_attempt(
                        grant,
                        reason_code="queued_egress_configuration_changed",
                        summary="Queued execution was not started because the worker egress policy differs from the immutable run spec.",
                    )
                    continue
                url = spec.get("start_url")
                goal = spec.get("goal")
                max_steps = engine.get("max_steps")
                if not isinstance(url, str) or not isinstance(goal, str) or not isinstance(max_steps, int) or not 1 <= max_steps <= 30:
                    await self._repo.reject_queued_attempt(
                        grant,
                        reason_code="queued_engine_inputs_invalid",
                        summary="Queued execution was not started because its immutable engine inputs are invalid.",
                    )
                    continue
                await validate_url(url, allow_private=False)
            except (ValueError, UrlNotAllowedError) as exc:
                await self._repo.reject_queued_attempt(
                    grant,
                    reason_code="queued_spec_or_url_invalid",
                    summary="Queued execution was rejected before start: " + str(exc),
                )
                continue

            # A committed start is irreversible. If task creation or the process
            # fails afterward, the lease reaper closes the attempt; it is never replayed.
            if not await self._repo.start_queued_attempt(grant):
                continue
            task = asyncio.create_task(
                self._execute(
                    run_id,
                    url,
                    goal,
                    {},
                    max_steps,
                    workspace_id=grant["workspace_id"],
                    actor_id=grant["actor_id"],
                    execution_grant=grant,
                    verification_contract=spec.get("contract"),
                )
            )
            self._tasks[run_id] = task
            task.add_done_callback(lambda _task, key=run_id: self._tasks.pop(key, None))
            dispatched += 1
        return dispatched

    async def cancel(self, run_id: str) -> bool:
        task = self._tasks.get(run_id)
        if task is None:
            return False
        task.cancel()
        return True

    async def shutdown(self) -> None:
        for task in list(self._tasks.values()):
            task.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    async def _execute(
        self, run_id: str, url: str, goal: str, credentials: dict[str, str], max_steps: int,
        pagination_scope: dict | None = None,
        workspace_id: str | None = None,
        actor_id: str | None = None,
        execution_grant: dict | None = None,
        verification_contract: dict | None = None,
    ) -> None:
        # Explicitly establish the persisted scope; never rely on request context
        # surviving a process restart or being inherited from another task.
        workspace_token = current_workspace_id.set(workspace_id or "legacy")
        actor_token = current_actor_id.set(actor_id)
        heartbeat_task: asyncio.Task | None = None
        if execution_grant is not None:
            owner_task = asyncio.current_task()
            if not hasattr(self, "_active_browser_sessions"):
                self._active_browser_sessions = {}
            active_browser = self._active_browser_sessions

            async def maintain_execution_lease() -> None:
                while True:
                    await asyncio.sleep(15)
                    alive = await self._repo.heartbeat_execution_lease(
                        run_id,
                        execution_grant["workspace_id"],
                        execution_grant["epoch"],
                        execution_grant["token"],
                    )
                    if not alive:
                        log.error("Execution lease lost for run %s; terminating its browser session", run_id)
                        browser = active_browser.get(run_id)
                        abort = getattr(browser, "abort", None)
                        if abort is not None:
                            try:
                                await abort()
                            except Exception:
                                log.exception("Could not terminate browser session for stale run %s", run_id)
                        if owner_task is not None:
                            owner_task.cancel()
                        return

            heartbeat_task = asyncio.create_task(maintain_execution_lease())
        try:
            await self._execute_scoped(
                run_id, url, goal, credentials, max_steps,
                pagination_scope=pagination_scope,
                execution_grant=execution_grant,
                verification_contract=verification_contract,
            )
        finally:
            if heartbeat_task is not None:
                heartbeat_task.cancel()
                await asyncio.gather(heartbeat_task, return_exceptions=True)
            getattr(self, "_active_browser_sessions", {}).pop(run_id, None)
            current_actor_id.reset(actor_token)
            current_workspace_id.reset(workspace_token)
            if execution_grant is not None:
                await self._repo.release_execution_lease(
                    run_id,
                    execution_grant["workspace_id"],
                    execution_grant["epoch"],
                    execution_grant["token"],
                )

    async def _execute_scoped(
        self, run_id: str, url: str, goal: str, credentials: dict[str, str], max_steps: int,
        pagination_scope: dict | None = None,
        execution_grant: dict | None = None,
        verification_contract: dict | None = None,
    ) -> None:
        settings = self._settings
        # Share the run-scoped browser registry with the lease supervisor in _execute.
        # Both methods execute in the same task, but have separate local scopes.
        if not hasattr(self, "_active_browser_sessions"):
            self._active_browser_sessions = {}
        active_browser = self._active_browser_sessions
        start_metrics()  # fresh counters for this run (this task's own context)
        recorder = DbRecorder(self._repo, run_id, settings.data_dir, execution_grant)

        async def set_status(status: str) -> None:
            await self._repo.set_status(run_id, status, lease_grant=execution_grant)

        timeout = settings.run_timeout_seconds
        if settings.require_approval:
            timeout += settings.approval_timeout_seconds  # human review is outside the execution budget
        try:
            agent = None if pagination_scope is not None else build_agent(
                engine=settings.agent_engine,
                llm=self._llm,
                cache=self._cache,
                settings=settings,
                recorder=recorder,
                run_id=run_id,
                gate=self._gate,
                on_status=set_status,
                tracer=self._tracer,
                checkpointer=self._checkpointer,
            )
            with self._tracer.span(
                "testflow-run",
                input={"goal": goal, "url": url},
                metadata={"run_id": run_id, "engine": settings.agent_engine},
            ) as root:
                async with self._slots:  # queued runs wait here
                    memory_percent = _container_memory_usage_percent()
                    if memory_percent is not None:
                        log.info("Run %s starting at %.1f%% of the container memory limit", run_id, memory_percent)
                        if memory_percent >= 90.0:
                            raise RuntimeError(
                                f"Browser run not started: container memory is already at {memory_percent:.0f}% "
                                "of its limit. Wait for memory to recover and retry."
                            )
                    async with self._runtime.new_session() as browser:
                        if execution_grant is not None:
                            active_browser[run_id] = browser
                            if execution_grant.get("dispatch_mode") == "queued_v1":
                                _install_queued_v1_browser_safety(browser, self._repo, execution_grant)
                            else:
                                set_guard = getattr(browser, "set_action_guard", None)
                                if callable(set_guard):
                                    set_guard(lambda: self._repo.assert_execution_authority(execution_grant))
                        await self._repo.set_status(run_id, "running", lease_grant=execution_grant)
                        await recorder.event("run_started", {"url": url, "goal": goal, "max_steps": max_steps})
                        if pagination_scope is not None:
                            # Explicitly scoped pagination is deterministic and LLM-free.
                            page = getattr(browser, "page", None)
                            if page is None:
                                raise RuntimeError("The configured browser runtime does not expose a Playwright page for pagination.")
                            report = await asyncio.wait_for(
                                execute_pagination_scope(
                                    page,
                                    pagination_scope,
                                    allow_private_urls=settings.allow_private_urls,
                                ),
                                timeout=timeout,
                            )
                            verdict = report.get("verdict", "INCONCLUSIVE")
                            if verdict == "PASS":
                                status = "passed"
                                summary = (
                                    f"Pagination inventory verified: {report.get('item_count', 0)} unique item identities "
                                    f"across {report.get('page_count', 0)} pages."
                                )
                            elif verdict == "FAIL":
                                status = "failed"
                                summary = "Pagination verification failed: " + "; ".join(report.get("reasons", []))
                            else:
                                status = "error"
                                summary = f"Pagination {verdict.lower()}: " + "; ".join(report.get("reasons", []))
                            inventory = report.pop("inventory", [])
                            await recorder.event("pagination_result", report)
                            await recorder.event(
                                "pagination_inventory",
                                {"scope_hash": report.get("scope_hash"), "items": inventory},
                            )
                            outcome = Outcome(
                                status=status,
                                summary=summary[:2000],
                                pagination=report,
                                **metrics_fields(settings),
                            )
                        else:
                            run_args = {
                                "browser": browser, "start_url": url, "goal": goal,
                                "credentials": credentials, "max_steps": max_steps,
                            }
                            assert agent is not None
                            outcome = await asyncio.wait_for(agent.run(**run_args), timeout=timeout)
                            if verification_contract is not None and execution_grant is not None and outcome.status != "cancelled":
                                try:
                                    stored_run = await self._repo.get_run(run_id)
                                    persisted_steps = stored_run.steps if stored_run is not None else ()
                                    evidence, assessments = await capture_contract_evidence(
                                        browser,
                                        verification_contract,
                                        run_id,
                                        execution_grant.get("attempt_id") or "",
                                        outcome.steps,
                                        settings.max_elements,
                                        steps=persisted_steps,
                                    )
                                    await self._repo.record_contract_evidence(
                                        run_id, evidence, assessments, lease_grant=execution_grant
                                    )
                                except asyncio.CancelledError:
                                    raise
                                except Exception as exc:
                                    log.warning(
                                        "Contract evidence capture unavailable for run %s (%s)",
                                        run_id, type(exc).__name__,
                                    )
                    if execution_grant is not None:
                        active_browser.pop(run_id, None)
                    recording = getattr(browser, "recording_bytes", None)
                    if recording:
                        self.save_temporary_recording(run_id, recording)
                    log_memory("run.after_session_close", run_id=run_id)
                root.update(output={"status": outcome.status, "summary": outcome.summary})
        except asyncio.CancelledError:
            outcome = Outcome(status="cancelled", summary="Run cancelled", **metrics_fields(settings))
        except TimeoutError:
            outcome = Outcome(status="error", summary=f"Run timed out after {timeout}s", **metrics_fields(settings))
        except (UrlNotAllowedError, ActionError, LLMError, ActionParseError, RuntimeError) as exc:
            # Browser/LLM exceptions can include substituted credential values.
            # Apply the same redaction policy as unexpected failures before the
            # message is persisted, streamed, or returned by the API.
            outcome = Outcome(
                status="error",
                summary=unexpected_error_summary(exc, credentials),
                **metrics_fields(settings),
            )
        except Exception as exc:  # last resort: never leave a run stuck in "running"
            # Do not log the exception or traceback: either can contain secrets.
            log.error("Run %s crashed (%s)", run_id, type(exc).__name__)
            outcome = Outcome(
                status="error", summary=unexpected_error_summary(exc, credentials), **metrics_fields(settings)
            )
        await self._repo.finish_run(run_id, outcome, lease_grant=execution_grant)
