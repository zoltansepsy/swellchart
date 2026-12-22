from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl

from swellchart.gaps.session_bars import SESSION_TF, session_bars
from tests.data_fakes import minute_bars
from tests.session_fakes import calendar, open_minutes


def z(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


def run(schedule_id: str, start: datetime, end: datetime, **kw):  # type: ignore[no-untyped-def]
    sched = calendar().schedule(schedule_id)
    bars = open_minutes(sched, start, end, **kw)
    closures = sched.closed_between(start - timedelta(days=9), end + timedelta(days=9))
    return bars, closures


def test_es_week_has_five_sessions() -> None:
    bars, closures = run("cme-equity-index", z(2026, 12, 13, 23), z(2026, 12, 18, 22))
    out = session_bars(bars, closures, start=z(2026, 12, 13), end=z(2026, 12, 19))
    assert out["ts_open"].to_list() == [
        z(2026, 12, 13, 23),
        z(2026, 12, 14, 23),
        z(2026, 12, 15, 23),
        z(2026, 12, 16, 23),
        z(2026, 12, 17, 23),
    ]
    first = out.row(0, named=True)
    assert (first["o"], first["h"], first["l"], first["c"]) == (100.0, 100.5, 99.5, 100.0)
    assert first["v"] == 23 * 60  # 23:00Z Sun -> 22:00Z Mon


def test_thanksgiving_makes_a_short_session() -> None:
    bars, closures = run("cme-equity-index", z(2026, 11, 25, 23), z(2026, 11, 27, 0))
    out = session_bars(bars, closures, start=z(2026, 11, 25), end=z(2026, 11, 28))
    assert out["ts_open"].to_list() == [z(2026, 11, 25, 23), z(2026, 11, 26, 23)]
    assert out.row(0, named=True)["v"] == 19 * 60  # Wed 23:00Z -> Thu 18:00Z


def test_crypto_saturday_window_does_not_split() -> None:
    bars, closures = run("cme-crypto", z(2026, 6, 5, 21, 2), z(2026, 6, 8, 21))
    out = session_bars(bars, closures, start=z(2026, 6, 5), end=z(2026, 6, 9))
    assert out["ts_open"].to_list() == [z(2026, 6, 5, 21, 2)]
    assert out["v"][0] == 71 * 60 + 58 - 120  # Fri 21:02Z to Mon 21:00Z minus the Saturday window


def test_es_halt_does_not_split() -> None:
    bars, closures = run("cme-equity-index", z(2021, 6, 23, 22), z(2021, 6, 24, 21))
    out = session_bars(bars, closures, start=z(2021, 6, 23), end=z(2021, 6, 25))
    assert out["ts_open"].to_list() == [z(2021, 6, 23, 22)]


def test_contract_change_and_spike() -> None:
    sched = calendar().schedule("cme-equity-index")
    s = z(2026, 12, 14, 23)
    bars = minute_bars(
        s,
        [(1, 2, 0.5, 1.5, 1), (1.5, 3, 1, 2, 1), (2, 99, 0.1, 50, 1), (2, 2.5, 1.8, 2.2, 1)],
        contract=["A", "A", "A", "B"],
        spikes=[2],
    )
    closures = sched.closed_between(s - timedelta(days=9), s + timedelta(days=9))
    out = session_bars(bars, closures, start=s, end=s + timedelta(days=1))
    assert out["ts_open"].to_list() == [s, s + timedelta(minutes=3)]
    assert out["contract_symbol"].to_list() == ["A", "B"]
    first = out.row(0, named=True)
    assert (first["h"], first["l"], first["c"], first["v"]) == (3.0, 0.5, 2.0, 3.0)


def test_only_sessions_starting_in_range() -> None:
    bars, closures = run("cme-equity-index", z(2026, 12, 13, 23), z(2026, 12, 18, 22))
    out = session_bars(bars, closures, start=z(2026, 12, 14, 23), end=z(2026, 12, 16, 23))
    assert out["ts_open"].to_list() == [z(2026, 12, 14, 23), z(2026, 12, 15, 23)]
    assert SESSION_TF == "1d_session"
    assert session_bars(
        bars.clear(), closures, start=z(2026, 12, 13), end=z(2026, 12, 19)
    ).is_empty()
    assert isinstance(out, pl.DataFrame)
