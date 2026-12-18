from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

from app.scheduler import _next_occurrence

from app.api.routes import _schedule_as_utc, _schedule_next_run


def test_daily_schedule_uses_next_occurrence_in_utc():
    after = datetime(2026, 12, 18, 8, 30, tzinfo=UTC)
    assert _schedule_next_run("daily", "09:15", None, after) == datetime(2026, 12, 18, 9, 15, tzinfo=UTC)


def test_daily_schedule_moves_to_tomorrow_when_time_has_passed():
    after = datetime(2026, 12, 18, 9, 16, tzinfo=UTC)
    assert _schedule_next_run("daily", "09:15", None, after) == datetime(2026, 12, 19, 9, 15, tzinfo=UTC)


def test_weekly_schedule_selects_the_next_requested_weekday():
    after = datetime(2026, 12, 18, 8, 0, tzinfo=UTC)  # Friday; Monday is 0.
    assert _schedule_next_run("weekly", "09:00", 0, after) == datetime(2026, 12, 21, 9, 0, tzinfo=UTC)


def test_weekly_schedule_rolls_seven_days_when_selected_time_passed_today():
    after = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)  # Friday; Friday is 4.
    assert _schedule_next_run("weekly", "09:00", 4, after) == datetime(2026, 12, 25, 9, 0, tzinfo=UTC)


def test_dispatcher_skips_backlog_and_sets_the_next_future_daily_occurrence():
    schedule = SimpleNamespace(time_utc="09:00", frequency="daily")
    scheduled = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
    now = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    assert _next_occurrence(schedule, scheduled, now) == datetime(2026, 12, 19, 9, 0, tzinfo=UTC)


def test_dispatcher_skips_backlog_and_sets_the_next_future_weekly_occurrence():
    schedule = SimpleNamespace(time_utc="09:00", frequency="weekly")
    scheduled = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)
    now = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    assert _next_occurrence(schedule, scheduled, now) == datetime(2026, 12, 25, 9, 0, tzinfo=UTC)


def test_naive_sqlite_timestamp_is_serialized_as_utc():
    value = datetime(2026, 12, 18, 9, 0)
    assert _schedule_as_utc(value) == datetime(2026, 12, 18, 9, 0, tzinfo=UTC)


def test_aware_timestamp_is_normalized_to_utc():
    value = datetime(2026, 12, 18, 14, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    assert _schedule_as_utc(value) == datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
