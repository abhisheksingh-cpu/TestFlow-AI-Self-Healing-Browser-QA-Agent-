"""Server-managed sequential suite execution with durable progress records."""

import asyncio
import logging
import time

from app.config import Settings
from app.db.repository import RunRepository
from app.models.api import CreateRunRequest, SuiteExecution, SuiteExecutionResult
from app.runner import RunManager

log = logging.getLogger(__name__)
TERMINAL_RUNS = {"passed", "failed", "inconclusive", "error", "cancelled"}


def rollup_suite_status(statuses: list[str], expected_count: int, *, suite_cancelled: bool = False) -> str:
    """Conservative suite verdict: success requires every expected child to pass."""
    if suite_cancelled:
        return "cancelled"
    if "failed" in statuses:
        return "failed"
    if "error" in statuses:
        return "error"
    if expected_count <= 0 or len(statuses) != expected_count:
        return "inconclusive"
    if any(status != "passed" for status in statuses):
        return "inconclusive"
    return "passed"


class SuiteRunManager:
    """Orchestrates saved tests sequentially and persists progress after each state change."""

    def __init__(self, *, repo: RunRepository, runs: RunManager, settings: Settings) -> None:
        self._repo = repo
        self._runs = runs
        self._settings = settings
        self._tasks: dict[str, asyncio.Task] = {}

    async def start(self, suite_id: str) -> SuiteExecution | None:
        suite = await self._repo.get_suite(suite_id)
        if suite is None:
            return None
        tests = await self._repo.get_saved_tests_by_ids(suite.test_ids)
        if len(tests) != len(suite.test_ids):
            raise ValueError("This suite references a saved test that no longer exists. Edit the suite before running it.")
        if not tests:
            raise ValueError("Add at least one saved test to this suite before running it.")

        execution = await self._repo.create_suite_execution(suite.id, suite.name)
        task = asyncio.create_task(self._execute(execution.id, tests))
        self._tasks[execution.id] = task
        task.add_done_callback(lambda _task: self._tasks.pop(execution.id, None))
        return execution

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _save(
        self,
        execution_id: str,
        status: str,
        results: list[SuiteExecutionResult],
        summary: str | None = None,
        *,
        finished: bool = False,
    ) -> None:
        await self._repo.update_suite_execution(
            execution_id,
            status=status,
            results=[item.model_dump() for item in results],
            summary=summary,
            finished=finished,
        )

    async def _execute(self, execution_id: str, tests: list) -> None:
        results: list[SuiteExecutionResult] = []
        try:
            await self._save(execution_id, "running", results)
            for test in tests:
                result = SuiteExecutionResult(
                    test_id=test.id,
                    test_name=test.name,
                    status="queued",
                )
                results.append(result)
                await self._save(execution_id, "running", results)
                try:
                    run_id = await self._runs.start_run(
                        CreateRunRequest(url=test.url, goal=test.goal)
                    )
                    result.run_id = run_id
                    result.status = "running"
                    await self._save(execution_id, "running", results)

                    # Allow the configured agent timeout plus the human approval window.
                    deadline = time.monotonic() + (
                        self._settings.run_timeout_seconds
                        + self._settings.approval_timeout_seconds
                        + 60
                    )
                    status = await self._repo.get_status(run_id)
                    while status in {"queued", "running", "needs_approval"} and time.monotonic() < deadline:
                        result.status = status
                        await self._save(execution_id, "running", results)
                        await asyncio.sleep(1)
                        status = await self._repo.get_status(run_id)

                    if status not in TERMINAL_RUNS:
                        await self._runs.cancel(run_id)
                        # Re-read after cancellation: a verified failure may have
                        # completed concurrently with the suite deadline.
                        status_after_cancel = await self._repo.get_status(run_id)
                        if status_after_cancel in TERMINAL_RUNS:
                            detail = await self._repo.get_run(run_id)
                            result.status = status_after_cancel
                            result.summary = detail.summary if detail else "Run finished; details are unavailable."
                        else:
                            result.status = "inconclusive"
                            result.summary = "Could not verify: the child run exceeded the suite wait budget."
                    else:
                        detail = await self._repo.get_run(run_id)
                        result.status = status
                        result.summary = detail.summary if detail else "Run finished; details are unavailable."
                except Exception as exc:
                    log.exception("Suite execution %s failed to start test %s", execution_id, test.id)
                    result.status = "error"
                    result.summary = f"{type(exc).__name__}: {str(exc)[:180]}"

                await self._save(execution_id, "running", results)

            statuses = [item.status for item in results]
            counts = {status: statuses.count(status) for status in ("passed", "failed", "inconclusive", "error", "cancelled")}
            final_status = rollup_suite_status(statuses, len(tests))
            summary = (
                f"{counts['passed']} passed, {counts['failed']} failed, "
                f"{counts['inconclusive']} inconclusive, {counts['error']} errors, "
                f"{counts['cancelled']} cancelled out of {len(tests)} expected tests."
            )
            await self._save(execution_id, final_status, results, summary, finished=True)
        except asyncio.CancelledError:
            await self._save(
                execution_id,
                "cancelled",
                results,
                "The suite was cancelled before execution completed.",
                finished=True,
            )
        except Exception as exc:
            log.exception("Suite execution %s crashed", execution_id)
            await self._save(
                execution_id,
                "error",
                results,
                f"Suite runner error ({type(exc).__name__}): {str(exc)[:180]}",
                finished=True,
            )
