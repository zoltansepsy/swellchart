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
    the first of two when clocks go back, the jump when they skip the time. None when no instant of
    `day` is that late: the zone skips the whole date, or the clocks jump over midnight and take the
    time with them (America/Nuuk, 27 Mar 2027, from 23:00)."""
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


def _latest(now: datetime, s: AlertSettings, tz: ZoneInfo) -> datetime | None:
    """The newest time up to `now` at which a brief was due. A time inside quiet hours moves to
    their end."""
    today = now.astimezone(tz).date()
    for back in range(3):
        nominal = due_at(today - timedelta(days=back), s.daily_brief_time, tz)
        if nominal is None or nominal > now:
            continue
        at = quiet_until(nominal, s.quiet_hours, tz) or nominal
        if at <= now:
            return at
    return None


def _served(at: datetime, last_due_at: datetime | None, tz: ZoneInfo) -> bool:
    """One brief per local date, read in the member's current zone."""
    return last_due_at is not None and last_due_at.astimezone(tz).date() >= at.astimezone(tz).date()


def brief_due(now: datetime, s: AlertSettings, last_due_at: datetime | None) -> datetime | None:
    """When the brief that should go out now was due, or None."""
    tz = ZoneInfo(s.timezone)
    at = _latest(now, s, tz)
    if at is None or now - at > GRACE or _served(at, last_due_at, tz):
        return None
    if in_quiet_hours(now, s.quiet_hours, tz):
        return None
    return at


def brief_missed(now: datetime, s: AlertSettings, last_due_at: datetime | None) -> datetime | None:
    """When the newest brief that can no longer go out was due, or None."""
    tz = ZoneInfo(s.timezone)
    at = _latest(now, s, tz)
    if at is None or now - at <= GRACE or _served(at, last_due_at, tz):
        return None
    return at
