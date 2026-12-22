"""Loads the session calendar (session_profile, session_window, session_holiday) from Postgres."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC

from psycopg_pool import ConnectionPool

from swellchart.data.sessions import HolidayRule, SessionCalendar, SessionSchedule, WindowRule
from swellchart.db import exact_connection, get_pool
from swellchart.domain import BreakKind, HolidayVerification

_WINDOW_KINDS = (BreakKind.WEEKEND, BreakKind.DAILY_MAINT, BreakKind.SAT_MAINT)


def load_session_calendar(pool: ConnectionPool | None = None) -> SessionCalendar:
    """Reads the three tables on one connection."""
    pool = pool or get_pool()
    windows: dict[str, list[WindowRule]] = defaultdict(list)
    holidays: dict[str, list[HolidayRule]] = defaultdict(list)
    with exact_connection(pool) as conn:
        window_rows = conn.execute(
            """
            select profile_id, valid_from, valid_to, kind, weekday, start_time, end_weekday,
                   end_time, timezone, splits_day
            from session_window order by profile_id, valid_from, weekday, start_time, id
            """
        ).fetchall()
        holiday_rows = conn.execute(
            """
            select profile_id, ts_close, ts_reopen, name, verification
            from session_holiday order by profile_id, ts_close
            """
        ).fetchall()
    for pid, vf, vt, kind, wd, st, ewd, et, tz, splits in window_rows:
        k = BreakKind(kind)
        if k not in _WINDOW_KINDS:
            raise ValueError(f"session_window kind {kind!r} is not a weekly break")
        windows[pid].append(WindowRule(vf, vt, k, wd, st, ewd, et, tz, splits))
    for pid, close, reopen, name, verification in holiday_rows:
        holidays[pid].append(
            HolidayRule(
                close.astimezone(UTC),
                reopen.astimezone(UTC),
                name or "",
                HolidayVerification(verification),
            )
        )
    return SessionCalendar(
        {pid: SessionSchedule(pid, ws, holidays.get(pid, [])) for pid, ws in windows.items()}
    )
