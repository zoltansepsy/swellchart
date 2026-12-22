"""Quiet hours on the user's wall clock (spec: Alerts). Pure; DST-correct.

On a spring-forward night whose end time is skipped, quiet hours end at the jump; on a fall-back
night the repeated part of the window is quiet twice.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

_MINUTE = timedelta(minutes=1)
_CAP = timedelta(days=2)


def _minutes(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def in_quiet_hours(at: datetime, quiet: tuple[str, str] | None, tz: ZoneInfo) -> bool:
    if quiet is None:
        return False
    start, end = _minutes(quiet[0]), _minutes(quiet[1])
    if start == end:
        return False
    local = at.astimezone(tz)
    t = local.hour * 60 + local.minute
    if start < end:
        return start <= t < end
    return t >= start or t < end


def quiet_until(at: datetime, quiet: tuple[str, str] | None, tz: ZoneInfo) -> datetime | None:
    """When the quiet hours `at` lies in end (UTC); None when `at` is not quiet."""
    if not in_quiet_hours(at, quiet, tz):
        return None
    # Minute steps from the next whole minute are exact: quiet hours are HH:MM and every zone's
    # transitions fall on whole minutes. At most 2,880 conversions, only for held alerts.
    step = at.astimezone(UTC).replace(second=0, microsecond=0) + _MINUTE
    while step <= at + _CAP:
        if not in_quiet_hours(step, quiet, tz):
            return step
        step += _MINUTE
    log.error("Quiet hours %s in %s never end", quiet, tz.key)
    return at + timedelta(days=1)
