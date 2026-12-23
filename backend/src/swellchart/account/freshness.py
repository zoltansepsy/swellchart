"""How old a figure read from a member's account may be before the app says so (M9)."""

from __future__ import annotations

from datetime import datetime, timedelta

from swellchart.domain import AccountStatus

STALE_AFTER = timedelta(minutes=15)
FEES_OLD_AFTER = timedelta(days=1)  # they are read hourly


def is_old(read_at: datetime | None, now: datetime, after: timedelta = STALE_AFTER) -> bool:
    """Never read, or read longer ago than `after`."""
    return read_at is None or now - read_at > after


def sync_is_stale(status: AccountStatus, last_sync_at: datetime | None, now: datetime) -> bool:
    """Not `ok`, never read, or not read for 15 minutes."""
    return (
        status is not AccountStatus.OK or last_sync_at is None or now - last_sync_at > STALE_AFTER
    )
