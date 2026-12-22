"""When a member's daily brief is due, on their wall clock. Pure; DST-correct."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from swellchart.alerts.quiet import in_quiet_hours, quiet_until
from swellchart.settings import AlertSettings

GRACE = timedelta(hours=3)  # a brief later than this is skipped until the next day
_MINUTE = timedelta(minutes=1)


def due_at(day: date, clock: str, tz: ZoneInfo) -> datetime | None:
    """The first instant (UTC) of the local date `day` whose wall clock is at or past `clock`:
    the first of two when clocks go back, the jump when they skip the time. None when the zone
    skips the whole date."""
    hours, minutes = clock.split(":")
    naive = datetime.combine(day, time(int(hours), int(minutes)))

    def wall(at: datetime) -> datetime:
        return at.astimezone(tz).replace(tzinfo=None)

    at = naive.replace(tzinfo=tz, fold=0).astimezone(UTC)
    if wall(at) != naive:
        # The time does not exist and `at` lies after the jump: walk back to it.
        while wall(at - _MINUTE) >= naive:
            at -= _MINUTE
    return at if at.astimezone(tz).date() == day else None


def brief_due(now: datetime, s: AlertSettings, last_due_at: datetime | None) -> datetime | None:
    """When the brief that should go out now was due, or None. A time inside quiet hours moves to
    their end; one brief per local date, read in the member's current zone."""
    tz = ZoneInfo(s.timezone)
    today = now.astimezone(tz).date()
    for back in range(3):
        nominal = due_at(today - timedelta(days=back), s.daily_brief_time, tz)
        if nominal is None or nominal > now:
            continue
        at = quiet_until(nominal, s.quiet_hours, tz) or nominal
        if at <= now:
            break
    else:
        return None
    if now - at > GRACE:
        return None
    if last_due_at is not None and last_due_at.astimezone(tz).date() >= at.astimezone(tz).date():
        return None
    if in_quiet_hours(now, s.quiet_hours, tz):
        return None
    return at
