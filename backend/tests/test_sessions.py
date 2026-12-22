from __future__ import annotations

import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from swellchart.data.hours import ALWAYS_OPEN
from swellchart.data.sessions import ClosedInterval
from swellchart.domain import BreakKind, InstrumentKind
from tests.data_fakes import BINANCE, CME_ES, ins
from tests.session_fakes import CME_BTC_P, CME_ES_P, calendar


def z(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


def spans(closed: list[ClosedInterval]) -> list[tuple[datetime, datetime, BreakKind]]:
    return [(c.start, c.end, c.kind) for c in closed]


def test_es_weekends_over_both_dst_changes() -> None:
    es = calendar().schedule("cme-equity-index")
    spring = [
        c for c in es.closed_between(z(2026, 3, 6), z(2026, 3, 9)) if c.kind is BreakKind.WEEKEND
    ]
    assert spans(spring) == [(z(2026, 3, 6, 22), z(2026, 3, 8, 22), BreakKind.WEEKEND)]
    assert spring[0].end - spring[0].start == timedelta(hours=48)
    fall = [
        c for c in es.closed_between(z(2026, 10, 30), z(2026, 11, 2)) if c.kind is BreakKind.WEEKEND
    ]
    assert spans(fall) == [(z(2026, 10, 30, 21), z(2026, 11, 1, 23), BreakKind.WEEKEND)]
    assert fall[0].end - fall[0].start == timedelta(hours=50)
    roll = es.closed_between(z(2026, 12, 11), z(2026, 12, 14))
    assert spans(roll)[0] == (z(2026, 12, 11, 22), z(2026, 12, 13, 23), BreakKind.WEEKEND)
    daily = es.closed_between(z(2026, 12, 14, 12), z(2026, 12, 14, 23, 30))
    assert spans(daily) == [(z(2026, 12, 14, 22), z(2026, 12, 14, 23), BreakKind.DAILY_MAINT)]


def test_crypto_goes_24_7() -> None:
    crypto = calendar().schedule("cme-crypto")
    closed = crypto.closed_between(z(2026, 5, 27), z(2026, 6, 2))
    assert spans(closed) == [
        (z(2026, 5, 27, 21), z(2026, 5, 27, 22), BreakKind.DAILY_MAINT),
        (z(2026, 5, 28, 21), z(2026, 5, 28, 22), BreakKind.DAILY_MAINT),
        (z(2026, 5, 29, 21), z(2026, 5, 29, 21, 30), BreakKind.DAILY_MAINT),
        (z(2026, 5, 30, 7), z(2026, 5, 30, 9), BreakKind.SAT_MAINT),
        (z(2026, 6, 1, 21), z(2026, 6, 1, 21, 2), BreakKind.DAILY_MAINT),
    ]
    assert not any(c.kind is BreakKind.WEEKEND for c in closed)
    assert [c.splits_day for c in closed] == [True, True, True, False, True]
    winter = crypto.closed_between(z(2026, 12, 19), z(2026, 12, 20))
    assert spans(winter) == [(z(2026, 12, 19, 8), z(2026, 12, 19, 10), BreakKind.SAT_MAINT)]


def test_es_halt_ends_with_valid_to_exclusive() -> None:
    es = calendar().schedule("cme-equity-index")
    fri = es.closed_between(z(2021, 6, 25, 12), z(2021, 6, 25, 22))
    assert (z(2021, 6, 25, 20, 15), z(2021, 6, 25, 20, 30), BreakKind.DAILY_MAINT) in spans(fri)
    mon = es.closed_between(z(2021, 6, 28, 12), z(2021, 6, 28, 22))
    assert all(c.start != z(2021, 6, 28, 20, 15) for c in mon)
    assert [c for c in es.closed_between(z(2021, 6, 28, 12), z(2021, 6, 28, 21))] == []


def test_holidays_merge_with_windows() -> None:
    es = calendar().schedule("cme-equity-index")
    thanks = es.closed_between(z(2026, 11, 26, 12), z(2026, 11, 26, 23, 30))
    assert spans(thanks) == [(z(2026, 11, 26, 18), z(2026, 11, 26, 23), BreakKind.HOLIDAY)]
    assert [h.name for h in thanks[0].holidays] == ["Thanksgiving Day"]
    black = es.closed_between(z(2026, 11, 27, 12), z(2026, 11, 29, 12))
    assert spans(black) == [(z(2026, 11, 27, 18, 15), z(2026, 11, 29, 23), BreakKind.HOLIDAY)]
    assert black[0].splits_day
    assert [h.name for h in black[0].holidays] == ["Day after Thanksgiving"]


def test_crypto_good_friday_2026() -> None:
    crypto = calendar().schedule("cme-crypto")
    closed = crypto.closed_between(z(2026, 4, 3, 12), z(2026, 4, 5, 12))
    assert spans(closed) == [(z(2026, 4, 3, 15, 15), z(2026, 4, 5, 22), BreakKind.HOLIDAY)]


def test_trading_time_and_is_open() -> None:
    es = calendar().schedule("cme-equity-index")
    assert es.trading_time_between(z(2026, 12, 18, 21), z(2026, 12, 20, 23, 30)) == timedelta(
        hours=1, minutes=30
    )
    assert es.trading_time_between(z(2026, 12, 20), z(2026, 12, 19)) == timedelta(0)
    assert not es.is_open(z(2026, 12, 19, 12))
    assert es.is_open(z(2026, 12, 20, 23))
    assert not es.is_open(z(2026, 12, 20, 22, 59))


def test_hours_for(caplog: pytest.LogCaptureFixture) -> None:
    cal = calendar()
    assert cal.hours_for(CME_ES_P) is cal.schedule("cme-equity-index")
    assert cal.hours_for(CME_BTC_P) is cal.schedule("cme-crypto")
    assert cal.hours_for(BINANCE) is ALWAYS_OPEN
    assert cal.hours_for(CME_ES) is None
    ghost = replace(CME_ES, session_profile_id="ghost")
    with caplog.at_level(logging.ERROR):
        assert cal.hours_for(ghost) is None
        assert cal.hours_for(ghost) is None
    assert len([r for r in caplog.records if r.levelno == logging.ERROR]) == 1
    assert cal.hours_for(ins(9, "X@v-perp", InstrumentKind.PERP)) is ALWAYS_OPEN
