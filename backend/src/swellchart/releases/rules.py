"""When a release is near, when the calendar may be out of date and when to read a page again.
Pure."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Literal

from swellchart.domain import ContextSourceError, ReleaseEvent
from swellchart.releases.model import Release, SourceState

# Weekly on a daily tick: a little under seven days, so that the tick's jitter does not add one.
READ_AGAIN = timedelta(days=6, hours=20)
# A page that could not be reached or read is tried again the next day.
TRY_AGAIN = timedelta(hours=20)

# Dates loaded by hand (BLS) are not read again by themselves, so their age says little until the
# next year's schedule is due: what counts is how far ahead they reach.
HAND_MIN_AHEAD = timedelta(days=45)
HAND_MAX_AGE = timedelta(days=200)

OutOfDate = Literal["never_read", "no_future", "running_out", "old"]


def should_read(state: SourceState | None, now: datetime) -> bool:
    """Weekly. A refusal is respected for as long as a success, not repeated daily."""
    if state is None:
        return True
    if state.error is None and state.read_at is not None:
        return now - state.read_at >= READ_AGAIN
    wait = READ_AGAIN if state.error is ContextSourceError.REFUSED else TRY_AGAIN
    return now - state.tried_at >= wait


def in_window(
    releases: Sequence[Release], now: datetime, before: timedelta, after: timedelta
) -> list[Release]:
    """The releases whose warning window holds `now` (ts - before <= now < ts + after), the
    coming ones first."""
    near = [r for r in releases if r.ts - before <= now < r.ts + after]
    return sorted(near, key=lambda r: (r.ts <= now, r.ts, r.event))


def next_releases(releases: Sequence[Release], now: datetime) -> dict[ReleaseEvent, Release]:
    """The first release after `now`, per event."""
    found: dict[ReleaseEvent, Release] = {}
    for r in sorted(releases):
        if r.ts > now:
            found.setdefault(r.event, r)
    return found


def out_of_date(
    event: ReleaseEvent,
    releases: Sequence[Release],
    state: SourceState | None,
    now: datetime,
    max_age: timedelta,
) -> OutOfDate | None:
    if state is None or state.read_at is None:
        return "never_read"
    ahead = [r.ts for r in releases if r.event is event and r.ts > now]
    if not ahead:
        return "no_future"
    if state.by_hand:
        if max(ahead) - now < HAND_MIN_AHEAD:
            return "running_out"
        max_age = HAND_MAX_AGE
    return "old" if now - state.read_at > max_age else None


def heads_up_due(releases: Sequence[Release], now: datetime, lead: timedelta) -> list[Release]:
    return sorted(r for r in releases if r.ts - lead <= now < r.ts)
