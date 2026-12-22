"""Fair value gap detection: the rules, the ATR floor, hiding."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import polars as pl

from swellchart.domain import Direction, Timeframe
from swellchart.gaps.fvg import find_fvgs, fvg_instruments, hide_through
from swellchart.indicators import atr
from swellchart.settings import DataSettings
from tests.data_fakes import minute_bars

H1 = Timeframe.H1
HOUR = timedelta(hours=1)
T0 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
FLAT = (100.0, 101.0, 99.0, 100.0)  # a 2-wide bar that closes where it opens: TR = 2 throughout
LEAD = 20  # flat bars before the pattern, so ATR(14) exists and equals 2


def frame(
    tail: Sequence[tuple[float, ...]],
    *,
    lead: int = LEAD,
    spikes: Sequence[int] = (),
    contract: str | Sequence[str | None] | None = None,
) -> pl.DataFrame:
    rows = [FLAT] * lead + list(tail)
    return minute_bars(T0, rows, tf=H1, spikes=spikes, contract=contract)


# a (a flat bar: high 101, low 99), b (anything), c (low 104: a 101-104 gap above a)
BULL = [FLAT, (101.0, 107.0, 100.0, 106.0), (106.0, 108.0, 104.0, 107.0)]
# c's high 96 is below a's low 99: the zone is 96-99
BEAR = [FLAT, (99.0, 100.0, 92.0, 93.0), (93.0, 96.0, 90.0, 91.0)]


def test_a_bullish_fvg() -> None:
    bars = frame(BULL)
    (f,) = [x for x in find_fvgs(bars, H1, 0.0) if x.candle_at == T0 + (LEAD + 2) * HOUR]
    assert f.direction is Direction.UP
    assert (f.zone_low, f.zone_high, f.fill_target) == (101.0, 104.0, 101.0)
    assert f.formed_at == T0 + (LEAD + 3) * HOUR  # the close of candle c
    assert f.tf is H1


def test_a_bearish_fvg_is_the_mirror() -> None:
    bars = frame(BEAR)
    (f,) = [x for x in find_fvgs(bars, H1, 0.0) if x.candle_at == T0 + (LEAD + 2) * HOUR]
    assert f.direction is Direction.DOWN
    assert (f.zone_low, f.zone_high, f.fill_target) == (96.0, 99.0, 99.0)


def test_touching_edges_make_no_fvg() -> None:
    bars = frame([FLAT, (101.0, 107.0, 100.0, 106.0), (106.0, 108.0, 101.0, 107.0)])  # a.h == c.l
    assert not [x for x in find_fvgs(bars, H1, 0.0) if x.candle_at == T0 + (LEAD + 2) * HOUR]


def atr_at(bars: pl.DataFrame, ts: datetime) -> float:
    real = bars.filter(~pl.col("is_spike"))
    s = atr(real, 14).to_list()
    return float(s[real["ts_open"].to_list().index(ts)])


def candle_c(bars: pl.DataFrame) -> datetime:
    return T0 + (LEAD + 2) * HOUR


def hits(bars: pl.DataFrame, mult: float) -> int:
    return len([x for x in find_fvgs(bars, H1, mult) if x.candle_at == candle_c(bars)])


def test_the_minimum_height_is_a_multiple_of_the_atr_at_candle_i() -> None:
    bars = frame(BULL)
    a = atr_at(bars, candle_c(bars))
    exact = 3.0 / a
    assert hits(bars, exact) == 1  # exactly the minimum counts
    assert hits(bars, exact * (1 + 1e-10)) == 1  # within 1e-9
    assert hits(bars, exact * (1 + 1e-6)) == 0  # a hair below
    assert hits(bars, 0.0) == 1


def test_no_fvg_before_the_atr_exists() -> None:
    bars = frame(BULL, lead=10)  # candle c is the 13th bar: ATR(14) is still warming up
    assert find_fvgs(bars, H1, 0.0) == []
    bars14 = frame(BULL, lead=11)  # candle c is the 14th: the first ATR value
    assert len(find_fvgs(bars14, H1, 0.0)) == 1


def test_a_spike_in_a_b_or_c_makes_no_fvg() -> None:
    for offset in (0, 1, 2):
        bars = frame(BULL, spikes=[LEAD + offset])
        assert not [x for x in find_fvgs(bars, H1, 0.0) if x.candle_at == candle_c(bars)]


def test_spike_bars_do_not_feed_the_atr() -> None:
    spike_row = (100.0, 500.0, 1.0, 100.0)
    clean = frame(BULL)
    with_spike = minute_bars(
        T0, [*[FLAT] * 5, spike_row, *[FLAT] * (LEAD - 5), *BULL], tf=H1, spikes=[5]
    )
    f_clean = [x for x in find_fvgs(clean, H1, 0.0) if x.candle_at == candle_c(clean)]
    shifted = T0 + (LEAD + 3) * HOUR
    f_spike = [x for x in find_fvgs(with_spike, H1, 0.0) if x.candle_at == shifted]
    assert f_clean[0].atr == f_spike[0].atr


def test_three_candles_of_different_contracts_make_no_fvg() -> None:
    n = LEAD + 3
    same = ["Z"] * n
    roll_in_c = ["Z"] * (n - 1) + ["F"]
    roll_in_b = ["Z"] * (n - 2) + ["F", "F"]
    assert hits(frame(BULL, contract=same), 0.0) == 1
    assert hits(frame(BULL, contract=roll_in_c), 0.0) == 0
    assert hits(frame(BULL, contract=roll_in_b), 0.0) == 0


def test_hide_through_counts_bars_closed_after_the_candle() -> None:
    bars = frame(BULL)  # 23 bars; candle c is index 22, the last one
    n = bars.height
    assert hide_through(bars, H1, None) is None
    assert hide_through(bars, H1, n) is None  # a short frame
    # With limit L, candle i is visible while n - 1 - i <= L: i = n-2-L is the newest hidden one.
    t = hide_through(bars, H1, 5)
    assert t == T0 + (n - 2 - 5 + 1) * HOUR
    # An FVG whose candle is 5 bars old (index n-1-5) is visible; 6 bars old is hidden.
    visible_formed = T0 + (n - 1 - 5 + 1) * HOUR
    hidden_formed = T0 + (n - 2 - 5 + 1) * HOUR
    assert visible_formed > t
    assert hidden_formed <= t


def test_fvg_instruments_are_deduplicated() -> None:
    d = DataSettings()
    assert fvg_instruments(d) == (d.wave_series_btc, d.plan_instrument)
    assert fvg_instruments(DataSettings(plan_instrument=d.wave_series_btc)) == (d.wave_series_btc,)


def test_an_age_limit_below_one_is_rejected() -> None:
    import pytest

    from swellchart.settings import AnalysisSettings

    for bad in (0, -2):
        with pytest.raises(ValueError, match="fvg_max_age_bars"):
            AnalysisSettings.from_overrides({"gaps": {"fvg_max_age_bars": {"1h": bad}}})
