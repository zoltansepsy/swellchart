from __future__ import annotations

import itertools
import logging
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from swellchart.data.frame import CANDLE_SCHEMA
from swellchart.data.sessions import SessionSchedule
from swellchart.domain import BreakKind
from swellchart.gaps.breaks import BreakScan, ContractBars, find_breaks
from tests.data_fakes import minute_bars
from tests.session_fakes import calendar, open_minutes

MIN = timedelta(minutes=1)


def z(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


def no_contracts(symbol: str, start: datetime, end: datetime) -> pl.DataFrame | None:
    return None


def scan(
    sched: SessionSchedule,
    bars: pl.DataFrame,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    data_end: datetime | None = None,
    fills: tuple[datetime, ...] = (),
    contract_bars: ContractBars = no_contracts,
) -> BreakScan:
    first, last = bars["ts_open"][0], bars["ts_open"][-1] + MIN
    start, end = start or first, end or last
    closures = sched.closed_between(first - timedelta(days=9), last + timedelta(days=9))
    return find_breaks(
        bars,
        fills,
        closures,
        scope_start=start,
        scope_end=end,
        data_end=data_end or end,
        contract_bars=contract_bars,
    )


def crypto() -> SessionSchedule:
    return calendar().schedule("cme-crypto")


def es() -> SessionSchedule:
    return calendar().schedule("cme-equity-index")


def joined(*parts: pl.DataFrame) -> pl.DataFrame:
    return pl.concat(parts).sort("ts_open")


def test_weekend_before_24_7() -> None:
    s = crypto()
    bars = joined(
        open_minutes(s, z(2026, 5, 15, 12), z(2026, 5, 15, 21), 100, "BTCK6"),
        open_minutes(s, z(2026, 5, 17, 22), z(2026, 5, 18), 101, "BTCK6"),
    )
    out = scan(s, bars)
    assert len(out.breaks) == 1
    assert not out.unscheduled
    assert not out.anomalies
    b = out.breaks[0]
    assert (b.kind, b.ts_close, b.ts_reopen) == (
        BreakKind.WEEKEND,
        z(2026, 5, 15, 21),
        z(2026, 5, 17, 22),
    )
    assert (b.last_price_before, b.first_price_after) == (100.0, 101.0)
    assert (b.last_bar_at, b.first_bar_at) == (z(2026, 5, 15, 20, 59), z(2026, 5, 17, 22))
    assert b.contract_symbol == "BTCK6"
    assert b.notes is None


def test_holiday_is_one_break_per_closure() -> None:
    s = es()
    bars = joined(
        open_minutes(s, z(2026, 11, 26, 12), z(2026, 11, 26, 18), 100, "ESZ6"),
        open_minutes(s, z(2026, 11, 26, 23), z(2026, 11, 27, 18, 15), 101, "ESZ6"),
        open_minutes(s, z(2026, 11, 29, 23), z(2026, 11, 30, 3), 102, "ESZ6"),
    )
    out = scan(s, bars)
    assert [(b.kind, b.ts_close, b.ts_reopen) for b in out.breaks] == [
        (BreakKind.HOLIDAY, z(2026, 11, 26, 18), z(2026, 11, 26, 23)),
        (BreakKind.HOLIDAY, z(2026, 11, 27, 18, 15), z(2026, 11, 29, 23)),
    ]


def test_daily_and_saturday_windows() -> None:
    s = es()
    bars = joined(
        open_minutes(s, z(2026, 12, 14, 20), z(2026, 12, 14, 22), 100, "ESZ6"),
        open_minutes(s, z(2026, 12, 14, 23), z(2026, 12, 15, 1), 100.5, "ESZ6"),
    )
    (b,) = scan(s, bars).breaks
    assert (b.kind, b.ts_close, b.ts_reopen) == (
        BreakKind.DAILY_MAINT,
        z(2026, 12, 14, 22),
        z(2026, 12, 14, 23),
    )
    c = crypto()
    bars = joined(
        open_minutes(c, z(2026, 6, 6, 5), z(2026, 6, 6, 7), 100, "BTCN6"),
        open_minutes(c, z(2026, 6, 6, 9), z(2026, 6, 6, 11), 100.4, "BTCN6"),
    )
    (b,) = scan(c, bars).breaks
    assert (b.kind, b.ts_close, b.ts_reopen) == (
        BreakKind.SAT_MAINT,
        z(2026, 6, 6, 7),
        z(2026, 6, 6, 9),
    )


def test_the_24_7_switch() -> None:
    c = crypto()
    bars = open_minutes(c, z(2026, 5, 28), z(2026, 6, 2), 100, "BTCN6")
    out = scan(c, bars, start=z(2026, 5, 28), end=z(2026, 6, 2))
    assert [(b.kind, b.ts_close) for b in out.breaks] == [
        (BreakKind.DAILY_MAINT, z(2026, 5, 28, 21)),
        (BreakKind.DAILY_MAINT, z(2026, 5, 29, 21)),
        (BreakKind.SAT_MAINT, z(2026, 5, 30, 7)),
        (BreakKind.DAILY_MAINT, z(2026, 6, 1, 21)),
    ]
    assert not out.unscheduled
    assert not out.anomalies


def roll_frame() -> pl.DataFrame:
    s = es()
    return joined(
        open_minutes(s, z(2026, 12, 11, 20), z(2026, 12, 11, 22), 6000, "ESZ2026"),
        open_minutes(s, z(2026, 12, 13, 23), z(2026, 12, 14, 1), 6060, "ESH2027"),
    )


def test_roll_across_a_break_is_measured_on_the_new_contract() -> None:
    def own(symbol: str, start: datetime, end: datetime) -> pl.DataFrame | None:
        assert symbol == "ESH2027"
        return minute_bars(
            z(2026, 12, 11, 21, 58),
            [(6050, 6052, 6049, 6051), (6051, 6053, 6050, 6052)],
            contract="ESH2027",
        )

    out = scan(es(), roll_frame(), contract_bars=own)
    (b,) = out.breaks
    assert b.contract_symbol == "ESH2027"
    assert (b.last_price_before, b.first_price_after) == (6052.0, 6060.0)
    assert b.roll_from == "ESZ2026"
    assert b.notes is not None
    assert "measured on ESH2027" in b.notes
    assert b.last_bar_at == z(2026, 12, 11, 21, 59)
    assert not out.roll_skips


@pytest.mark.parametrize("empty", [True, False])
def test_roll_without_a_prior_trade(empty: bool, caplog: pytest.LogCaptureFixture) -> None:
    def own(symbol: str, start: datetime, end: datetime) -> pl.DataFrame | None:
        return pl.DataFrame(schema=CANDLE_SCHEMA) if empty else None

    with caplog.at_level(logging.WARNING):
        out = scan(es(), roll_frame(), contract_bars=own)
    (b,) = out.breaks
    assert b.last_price_before is None
    assert b.first_price_after == 6060.0
    assert out.roll_skips == (b,)
    assert "skipped" in (b.notes or "")
    assert any("skipped" in r.message for r in caplog.records)


def test_quiet_minutes_are_not_breaks() -> None:
    c = crypto()
    start, end = z(2026, 6, 7, 6), z(2026, 6, 7, 12)
    bars = open_minutes(c, start, end, 100, "BTCN6")
    for hole in (z(2026, 6, 7, 7), z(2026, 6, 7, 8), z(2026, 6, 7, 9, 30)):
        n = {z(2026, 6, 7, 7): 1, z(2026, 6, 7, 8): 5, z(2026, 6, 7, 9, 30): 14}[hole]
        bars = bars.filter(~pl.col("ts_open").is_between(hole, hole + n * MIN, closed="left"))
    out = scan(c, bars)
    assert not out.breaks
    assert not out.unscheduled
    e = es()
    bars = open_minutes(e, z(2026, 12, 15, 14), z(2026, 12, 15, 18), 100, "ESZ6").filter(
        ~pl.col("ts_open").is_between(z(2026, 12, 15, 15), z(2026, 12, 15, 15, 10), closed="left")
    )
    assert not scan(e, bars).unscheduled


def test_unscheduled_breaks() -> None:
    c = crypto()
    bars = open_minutes(c, z(2026, 6, 7, 6), z(2026, 6, 7, 12), 100, "BTCN6").filter(
        ~pl.col("ts_open").is_between(z(2026, 6, 7, 8, 1), z(2026, 6, 7, 8, 16), closed="left")
    )
    (u,) = scan(c, bars).unscheduled
    assert (u.kind, u.ts_close, u.ts_reopen) == (
        BreakKind.UNSCHEDULED,
        z(2026, 6, 7, 8, 1),
        z(2026, 6, 7, 8, 16),
    )
    assert (u.last_bar_at, u.first_bar_at) == (z(2026, 6, 7, 8), z(2026, 6, 7, 8, 16))
    # three hours on a 24/7 Sunday
    bars = open_minutes(c, z(2026, 6, 7, 6), z(2026, 6, 7, 12), 100, "BTCN6").filter(
        ~pl.col("ts_open").is_between(z(2026, 6, 7, 8), z(2026, 6, 7, 11), closed="left")
    )
    out = scan(c, bars)
    assert [b.kind for b in out.unscheduled] == [BreakKind.UNSCHEDULED]
    assert not out.breaks
    # ES quiet from Friday 21:40Z, and a late first Sunday trade
    s = es()
    bars = joined(
        open_minutes(s, z(2026, 12, 11, 20), z(2026, 12, 11, 21, 40), 100, "ESZ6"),
        open_minutes(s, z(2026, 12, 13, 23, 20), z(2026, 12, 14, 1), 101, "ESZ6"),
    )
    out = scan(s, bars)
    assert [(b.ts_close, b.ts_reopen) for b in out.unscheduled] == [
        (z(2026, 12, 11, 21, 40), z(2026, 12, 11, 22)),
        (z(2026, 12, 13, 23), z(2026, 12, 13, 23, 20)),
    ]
    assert [b.kind for b in out.breaks] == [BreakKind.WEEKEND]


def test_fills_are_never_prices() -> None:
    s = es()
    bars = (
        joined(
            open_minutes(s, z(2026, 12, 11, 20), z(2026, 12, 11, 22), 100, "ESZ6"),
            open_minutes(s, z(2026, 12, 13, 23), z(2026, 12, 14, 1), 101, "ESZ6"),
        )
        .with_columns(
            pl.when(pl.col("ts_open") >= z(2026, 12, 11, 21, 58))
            .then(pl.col("c") + 5)
            .otherwise(pl.col("c"))
            .alias("c"),
            pl.when(pl.col("ts_open") == z(2026, 12, 13, 23))
            .then(pl.col("o") + 1)
            .otherwise(pl.col("o"))
            .alias("o"),
        )
        .with_columns(pl.max_horizontal("h", "c", "o").alias("h"))
    )
    fills = (z(2026, 12, 11, 21, 58), z(2026, 12, 11, 21, 59), z(2026, 12, 13, 23))
    (b,) = scan(s, bars, fills=fills).breaks
    assert b.last_bar_at == z(2026, 12, 11, 21, 57)
    assert b.last_price_before == 100.0
    assert b.first_bar_at == z(2026, 12, 13, 23, 1)
    assert b.first_price_after == 101.0


def test_spikes_are_skipped() -> None:
    s = es()
    first = open_minutes(s, z(2026, 12, 11, 20), z(2026, 12, 11, 22), 100, "ESZ6")
    bars = joined(first, open_minutes(s, z(2026, 12, 13, 23), z(2026, 12, 14, 1), 101, "ESZ6"))
    bars = bars.with_columns(
        (pl.col("ts_open").is_in([z(2026, 12, 11, 21, 59), z(2026, 12, 13, 23)])).alias("is_spike")
    )
    (b,) = scan(s, bars).breaks
    assert b.last_bar_at == z(2026, 12, 11, 21, 58)
    assert b.first_bar_at == z(2026, 12, 13, 23, 1)


def week() -> pl.DataFrame:
    s = es()
    return joined(
        open_minutes(s, z(2026, 12, 7, 23), z(2026, 12, 11, 22), 100, "ESZ6", drift=0.001),
        open_minutes(s, z(2026, 12, 13, 23), z(2026, 12, 18, 22), 101, "ESZ6", drift=0.001),
    )


def test_pending_break_is_not_recorded_until_traded() -> None:
    s = es()
    bars = open_minutes(s, z(2026, 12, 7, 23), z(2026, 12, 11, 22), 100, "ESZ6")
    out = scan(s, bars, start=z(2026, 12, 7, 23), end=z(2026, 12, 14), data_end=z(2026, 12, 12, 12))
    assert [p.start for p in out.pending] == [z(2026, 12, 11, 22)]
    assert all(b.ts_close < z(2026, 12, 11, 22) for b in out.breaks)
    assert out.settled_until == z(2026, 12, 11, 22)
    more = joined(bars, open_minutes(s, z(2026, 12, 13, 23), z(2026, 12, 14, 1), 101, "ESZ6"))
    out = scan(s, more, start=z(2026, 12, 7, 23), end=z(2026, 12, 14), data_end=z(2026, 12, 14))
    assert z(2026, 12, 11, 22) in [b.ts_close for b in out.breaks]
    assert not out.pending


def test_no_look_ahead_property() -> None:
    s = es()
    full = week()
    closures = s.closed_between(z(2026, 11, 20), z(2027, 1, 5))

    def run(cut: datetime) -> BreakScan:
        data = full.filter(pl.col("ts_open") < cut)
        return find_breaks(
            data,
            (),
            closures,
            scope_start=z(2026, 12, 7, 23),
            scope_end=z(2026, 12, 19),
            data_end=cut,
            contract_bars=no_contracts,
        )

    cuts = [
        z(2026, 12, 9, 12),
        z(2026, 12, 11, 21, 30),
        z(2026, 12, 12, 12),
        z(2026, 12, 13, 23, 30),
        z(2026, 12, 16, 5),
        z(2026, 12, 18, 22),
    ]
    scans = [run(c) for c in cuts]
    for earlier, later in itertools.pairwise(scans):
        for kind in ("breaks", "unscheduled"):
            new = {b.ts_close: b.stored() for b in getattr(later, kind)}
            for b in getattr(earlier, kind):
                if b.ts_close < earlier.settled_until:
                    assert new[b.ts_close] == b.stored()


def test_anomaly_bar_inside_a_closure() -> None:
    c = crypto()
    bars = joined(
        open_minutes(c, z(2026, 5, 15, 12), z(2026, 5, 15, 21), 100, "BTCK6"),
        minute_bars(z(2026, 5, 16, 12), [(100, 101, 99, 100)], contract="BTCK6"),
        open_minutes(c, z(2026, 5, 17, 22), z(2026, 5, 18), 101, "BTCK6"),
    )
    out = scan(c, bars)
    assert len(out.anomalies) == 1
    assert out.anomalies[0].bars == 1
    assert out.anomalies[0].first_ts == z(2026, 5, 16, 12)
    assert not out.breaks


def test_no_trade_in_the_session_after_or_before() -> None:
    s = es()
    # data passes the next closure (the Monday break) with no bar after the weekend reopen
    bars = joined(
        open_minutes(s, z(2026, 12, 11, 20), z(2026, 12, 11, 22), 100, "ESZ6"),
        open_minutes(s, z(2026, 12, 14, 23), z(2026, 12, 15, 1), 101, "ESZ6"),
    )
    out = scan(s, bars, start=z(2026, 12, 11, 20), end=z(2026, 12, 15, 1))
    weekend = next(b for b in out.breaks if b.kind is BreakKind.WEEKEND)
    assert weekend.first_price_after is None
    assert weekend.last_price_before == 100.0
    assert weekend.notes == "no trade in the session after"


def test_no_trade_in_the_session_before() -> None:
    s = es()
    bars = joined(
        open_minutes(s, z(2026, 12, 7, 23), z(2026, 12, 8, 1), 100, "ESZ6"),
        open_minutes(s, z(2026, 12, 13, 23), z(2026, 12, 14, 1), 101, "ESZ6"),
    )
    out = scan(s, bars, start=z(2026, 12, 11, 20))
    weekend = next(b for b in out.breaks if b.kind is BreakKind.WEEKEND)
    assert weekend.last_price_before is None
    assert weekend.first_price_after == 101.0
    assert weekend.notes == "no trade in the session before"


def test_dst_weekend() -> None:
    s = es()
    bars = joined(
        open_minutes(s, z(2026, 3, 6, 20), z(2026, 3, 6, 22), 100, "ESH6"),
        open_minutes(s, z(2026, 3, 8, 22), z(2026, 3, 9, 1), 101, "ESH6"),
    )
    (b,) = [x for x in scan(s, bars).breaks if x.kind is BreakKind.WEEKEND]
    assert (b.ts_close, b.ts_reopen) == (z(2026, 3, 6, 22), z(2026, 3, 8, 22))
