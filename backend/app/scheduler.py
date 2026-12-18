"""Bounded UTC recurring-suite dispatcher. Claims due rows before launching work."""
import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db.tables import TestScheduleRow, current_workspace_id
from app.suite_runner import SuiteRunManager

log = logging.getLogger(__name__)


def _next_occurrence(row: TestScheduleRow, scheduled: datetime) -> datetime:
    hour, minute = (int(part) for part in row.time_utc.split(":"))
    if row.frequency == "weekly":
        candidate = scheduled + timedelta(days=7)
    else:
        candidate = scheduled + timedelta(days=1)
    return candidate.replace(hour=hour, minute=minute, second=0, microsecond=0)


async def dispatch_due_schedules(sessions, suite_manager: SuiteRunManager) -> int:
    """Claim due schedules transactionally, then launch one suite execution per claim."""
    now = datetime.now(UTC)
    claimed: list[tuple[str, str, str, datetime]] = []
    async with sessions() as db:
        rows = (await db.execute(
            select(TestScheduleRow)
            .where(TestScheduleRow.enabled.is_(True), TestScheduleRow.next_run_at <= now)
            .order_by(TestScheduleRow.next_run_at.asc())
            .limit(5)
            .with_for_update(skip_locked=True)
        )).scalars().all()
        for row in rows:
            scheduled = row.next_run_at
            row.next_run_at = _next_occurrence(row, scheduled)
            row.last_run_at = now
            claimed.append((row.id, row.suite_id, row.workspace_id or "legacy", scheduled))
        if claimed:
            await db.commit()

    launched = 0
    for schedule_id, suite_id, workspace_id, scheduled in claimed:
        token = current_workspace_id.set(workspace_id)
        try:
            execution = await suite_manager.start(suite_id)
            if execution is None:
                log.warning("Schedule %s references missing suite %s; disabling it", schedule_id, suite_id)
                async with sessions() as db:
                    row = await db.get(TestScheduleRow, schedule_id)
                    if row:
                        row.enabled = False
                        await db.commit()
                continue
            async with sessions() as db:
                row = await db.get(TestScheduleRow, schedule_id)
                if row:
                    row.last_execution_id = execution.id
                    await db.commit()
            launched += 1
            log.info("Scheduled suite execution %s launched for schedule %s (due %s)", execution.id, schedule_id, scheduled.isoformat())
        except Exception:
            log.exception("Could not launch scheduled suite for schedule %s", schedule_id)
        finally:
            current_workspace_id.reset(token)
    return launched


async def schedule_dispatch_loop(sessions, suite_manager: SuiteRunManager) -> None:
    while True:
        try:
            count = await dispatch_due_schedules(sessions, suite_manager)
            if count:
                log.info("Recurring schedule dispatcher launched %d suite execution(s)", count)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Recurring schedule dispatcher cycle failed; retrying")
        await asyncio.sleep(15)
