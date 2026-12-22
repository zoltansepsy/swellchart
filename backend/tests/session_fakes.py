"""Session calendar fixtures: Python mirrors of the #15 migration's windows and a few holidays."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import polars as pl

from swellchart.data.sessions import (
    HolidayRule,
    SessionCalendar,
    SessionSchedule,
    WindowRule,
)
from swellchart.domain import BreakKind, HolidayVerification
from tests.data_fakes import CME_BTC, CME_ES, flat_bars

START = date(2017, 12, 1)
CUTOVER = date(2026, 5, 29)


def _std(weekday_range: range = range(1, 5)) -> list[WindowRule]:
    return [
        WindowRule(START, None, BreakKind.WEEKEND, 5, time(16), 7, time(17)),
        *(
            WindowRule(START, None, BreakKind.DAILY_MAINT, d, time(16), d, time(17))
            for d in weekday_range
        ),
    ]


EQUITY_WINDOWS = [
    *_std(),
    *(
        WindowRule(
            START,
            date(2021, 6, 28),
            BreakKind.DAILY_MAINT,
            d,
            time(15, 15),
            d,
            time(15, 30),
            splits_day=False,
        )
        for d in range(1, 6)
    ),
]
METALS_WINDOWS = _std()
CRYPTO_WINDOWS = [
    WindowRule(START, CUTOVER, BreakKind.WEEKEND, 5, time(16), 7, time(17)),
    *(
        WindowRule(START, CUTOVER, BreakKind.DAILY_MAINT, d, time(16), d, time(17))
        for d in range(1, 5)
    ),
    *(
        WindowRule(CUTOVER, None, BreakKind.DAILY_MAINT, d, time(16), d, time(16, 2))
        for d in range(1, 6)
    ),
    WindowRule(CUTOVER, date(2026, 5, 30), BreakKind.DAILY_MAINT, 5, time(16), 5, time(16, 30)),
    WindowRule(CUTOVER, None, BreakKind.SAT_MAINT, 6, time(2), 6, time(4), splits_day=False),
]


def ct(y: int, mo: int, d: int, h: int, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=ZoneInfo("America/Chicago")).astimezone(UTC)


EQUITY_HOLIDAYS = [
    HolidayRule(
        ct(2026, 11, 26, 12), ct(2026, 11, 26, 17), "Thanksgiving Day", HolidayVerification.BROKER
    ),
    HolidayRule(
        ct(2026, 11, 27, 12, 15),
        ct(2026, 11, 29, 17),
        "Day after Thanksgiving",
        HolidayVerification.BROKER,
    ),
    HolidayRule(
        ct(2026, 12, 31, 16), ct(2027, 1, 3, 17), "New Year's Day", HolidayVerification.PROVISIONAL
    ),
]
CRYPTO_HOLIDAYS = [
    HolidayRule(
        ct(2026, 4, 3, 10, 15), ct(2026, 4, 5, 17), "Good Friday", HolidayVerification.LEAN
    ),
]

CME_BTC_P = replace(CME_BTC, session_profile_id="cme-crypto")
CME_ES_P = replace(CME_ES, session_profile_id="cme-equity-index")


def calendar() -> SessionCalendar:
    return SessionCalendar(
        {
            "cme-crypto": SessionSchedule("cme-crypto", CRYPTO_WINDOWS, CRYPTO_HOLIDAYS),
            "cme-equity-index": SessionSchedule(
                "cme-equity-index", EQUITY_WINDOWS, EQUITY_HOLIDAYS
            ),
            "cme-metals": SessionSchedule("cme-metals", METALS_WINDOWS, []),
        }
    )


def open_minutes(
    schedule: SessionSchedule,
    start: datetime,
    end: datetime,
    price: float = 100.0,
    contract: str | None = "X",
    *,
    drift: float = 0.0,
) -> pl.DataFrame:
    """Flat 1m bars on the minutes the schedule is open in [start, end) (`drift` per bar)."""
    frames = []
    cursor = start
    closed = schedule.closed_between(start, end)
    for c in [*closed, None]:
        stop = end if c is None else min(c.start, end)
        if stop > cursor:
            n = int((stop - cursor) / timedelta(minutes=1))
            frames.append(flat_bars(cursor, n, price, contract=contract))
        if c is not None:
            cursor = max(cursor, c.end)
    if not frames:
        return flat_bars(start, 0)
    out = pl.concat(frames)
    if drift:
        out = out.with_columns(
            (pl.col(col) + pl.int_range(pl.len()) * drift).alias(col)
            for col in ("o", "h", "l", "c")
        )
    return out
