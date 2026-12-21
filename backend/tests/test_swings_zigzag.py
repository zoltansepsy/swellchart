from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from swellchart.data.timeframes import DURATION
from swellchart.domain import Direction, PivotKind, Timeframe
from swellchart.settings import PriceScale
from swellchart.swings.levels import LevelSpec
from swellchart.swings.model import Pivot
from swellchart.swings.zigzag import OrderSource, ZigZag, ZigZagRun, detect_pivots
from tests.swing_fakes import CountingOrder, FixedOrder, OhlcOrder, at, close, hl_bars, spec

H, L = PivotKind.HIGH, PivotKind.LOW


def piv(i: int, price: float, kind: PivotKind, confirmed: int | None) -> Pivot:
    return Pivot(at(i), price, kind, None if confirmed is None else close(confirmed))


def run(bars: pl.DataFrame, level: LevelSpec, order: OrderSource | None = None) -> ZigZagRun:
    return detect_pivots(bars, level, order or OhlcOrder())


CASE1 = [(100, 99), (105, 103), (110, 108), (104, 100), (101, 98), (99, 95), (103, 97), (106, 101)]


def test_percent_linear() -> None:
    result = run(hl_bars(CASE1), spec("10%"))
    assert result.pivots == (piv(0, 99, L, 2), piv(2, 110, H, 4), piv(5, 95, L, 7))
    assert result.provisional == piv(7, 106, H, None)


def atr_rows() -> list[tuple[float, float, float, float]]:
    rows = [(100.0, 101.0, 99.0, 100.0)] * 14
    for c in range(101, 106):  # bars 14-18
        rows.append((c - 1.0, c + 1.0, c - 1.0, float(c)))
    for c in range(104, 98, -1):  # bars 19-24
        rows.append((c + 1.0, c + 1.0, c - 1.0, float(c)))
    return rows


def test_atr_linear_with_warm_up() -> None:
    result = run(hl_bars(atr_rows()), spec("2atr"))
    assert result.state.atr.value == 2.0
    assert result.pivots == (piv(13, 99, L, 15), piv(18, 106, H, 20))
    assert result.provisional == piv(24, 98, L, None)


def test_the_threshold_is_fixed_when_the_extreme_is_set() -> None:
    rows = [*atr_rows()[:19], (104.0, 105.5, 102.5, 104.0), (104.0, 104.0, 101.9, 102.0)]
    result = run(hl_bars(rows), spec("2atr"))
    assert result.pivots[-1] == piv(18, 106, H, 20)
    # 4.1 reverses H(18) by its own threshold (4), but not by twice the ATR after bar 19.
    atr_after_19 = 2 + (3 - 2) / 14
    assert 2 * atr_after_19 > 106 - 101.9


def test_equal_highs_keep_the_first() -> None:
    rows = [(100, 99), (110, 109), (110, 105), (98, 97)]
    result = run(hl_bars(rows), spec("10%"))
    assert result.pivots == (piv(0, 99, L, 1), piv(1, 110, H, 3))
    moved = [(100.0, 99.0), (110.0, 109.0), (110.0, 105.0), (110.01, 105.0), (98.0, 97.0)]
    assert run(hl_bars(moved), spec("10%")).pivots[-1] == piv(3, 110.01, H, 4)


def test_equal_lows_keep_the_first() -> None:
    rows = [(101, 100), (91, 90), (95, 90), (100, 99)]
    result = run(hl_bars(rows), spec("10%"))
    assert result.pivots == (piv(0, 101, H, 1), piv(1, 90, L, 3))
    moved = [(101.0, 100.0), (91.0, 90.0), (95.0, 90.0), (95.0, 89.99), (100.0, 99.0)]
    assert run(hl_bars(moved), spec("10%")).pivots[-1] == piv(3, 89.99, L, 4)


def test_spike_bars_are_ignored() -> None:
    expected = run(hl_bars(CASE1), spec("10%"))
    prices = [(p.price, p.kind) for p in expected.pivots]
    for position in (0, 1, 3, 5, 8):
        for spike in ((200.0, 199.0), (51.0, 50.0)):
            rows: list[tuple[float, ...]] = list(CASE1)
            rows.insert(position, spike)
            result = run(hl_bars(rows, spikes=[position]), spec("10%"))
            assert [(p.price, p.kind) for p in result.pivots] == prices
            assert result.provisional is not None
            assert result.provisional.price == 106


def test_a_spike_leaves_the_atr_and_previous_close_alone() -> None:
    bars = hl_bars(atr_rows())
    zz = ZigZag(spec("2atr"), OhlcOrder())
    zz.feed(bars.head(20))
    before = zz.state
    spike = hl_bars([(500.0, 1.0)], start=bars["ts_open"][20], spikes=[0])
    zz.feed(spike)
    after = zz.state
    assert (after.atr, after.prev_close) == (before.atr, before.prev_close)
    assert after.processed_through == bars["ts_open"][20]
    assert before.processed_through != after.processed_through
    assert (after.trend, after.high, after.low) == (before.trend, before.high, before.low)


def test_atr_warm_up_skips_spike_bars() -> None:
    rows = [(10, 9), (20, 5), (11, 10), (12, 10)]
    zz = ZigZag(spec("2atr", atr_period=3), OhlcOrder())
    zz.feed(hl_bars(rows, spikes=[1]).head(3))
    assert zz.state.atr.value is None
    assert zz.state.atr.seen == 2
    assert zz.state.high is None
    assert zz.state.low is None
    zz.feed(hl_bars(rows[3:], start=at(3)))
    assert zz.state.atr.value is not None
    assert zz.state.high is not None
    assert zz.state.high.ts == at(3)


def test_percent_thresholds_are_the_same_on_both_scales() -> None:
    bars = hl_bars([(100, 99), (136, 130), (131, 99)])
    scales: list[PriceScale] = ["linear", "log"]
    for scale in scales:
        result = run(bars, spec("35%", scale=scale))
        # 99 -> 136 is a 37% rise, so L(0) is confirmed. 136 -> 99 is only a 27% fall, so the
        # provisional high stays, on the log scale too.
        assert result.pivots == (piv(0, 99, L, 1),)
        assert result.provisional == piv(1, 136, H, None)
    fall = hl_bars([(100, 99), (136, 130), (131, 88)])
    for scale in scales:
        # 136 -> 88 is a 35.3% fall.
        assert run(fall, spec("35%", scale=scale)).pivots[-1] == piv(1, 136, H, 2)


def test_a_percent_fall_is_measured_from_the_high_in_price_terms() -> None:
    exact = hl_bars([(100, 99), (200, 150), (140, 130)])
    # 200 * (1 - 0.35) = 130: exactly the threshold, inclusive.
    assert run(exact, spec("35%", scale="log")).pivots[-1] == piv(1, 200, H, 2)
    short = hl_bars([(100, 99), (200, 150), (140, 130.5)])
    assert run(short, spec("35%", scale="log")).pivots == (piv(0, 99, L, 1),)


def test_log_atr_matches_linear_atr_on_exp_prices() -> None:
    rows = atr_rows()
    linear = run(hl_bars(rows), spec("2atr"))
    mapped = [tuple(math.exp(x / 100) for x in row) for row in rows]
    result = run(hl_bars(mapped), spec("2atr", scale="log"))
    assert [(p.ts, p.kind, p.confirmed_at) for p in result.pivots] == [
        (p.ts, p.kind, p.confirmed_at) for p in linear.pivots
    ]
    for a, b in zip(result.pivots, linear.pivots, strict=True):
        assert a.price == pytest.approx(math.exp(b.price / 100))
    assert result.provisional is not None
    assert linear.provisional is not None
    assert result.provisional.ts == linear.provisional.ts


UP_BASE = [(100.0, 99.0), (105.0, 103.0), (110.0, 108.0)]


def up_bars(bar3: tuple[float, ...], *more: tuple[float, ...]) -> pl.DataFrame:
    return hl_bars([*UP_BASE, bar3, *more])


def test_ambiguous_bar_in_an_up_leg() -> None:
    bars = up_bars((105.0, 112.0, 98.0, 105.0), (100.0, 99.0))
    order = CountingOrder(FixedOrder("HL"))
    hl = run(bars, spec("10%"), order)
    assert hl.pivots == (piv(0, 99, L, 2), piv(3, 112, H, 4))
    assert hl.provisional == piv(4, 99, L, None)
    assert order.asked == [at(3)]
    lh = run(bars, spec("10%"), FixedOrder("LH"))
    assert lh.pivots == (piv(0, 99, L, 2), piv(2, 110, H, 3))
    assert lh.provisional == piv(3, 98, L, None)


def test_ambiguous_bar_in_a_down_leg() -> None:
    bars = hl_bars([(101, 100), (97, 95), (92, 90), (100, 88), (95, 88.5)])
    order = CountingOrder(FixedOrder("HL"))
    hl = run(bars, spec("10%"), order)
    assert hl.pivots == (piv(0, 101, H, 2), piv(2, 90, L, 3), piv(3, 100, H, 4))
    assert hl.provisional == piv(4, 88.5, L, None)
    assert order.asked == [at(3)]
    lh = run(bars, spec("10%"), FixedOrder("LH"))
    assert lh.pivots == (piv(0, 101, H, 2),)
    assert lh.provisional == piv(3, 88, L, None)


@pytest.mark.parametrize(
    ("bar3", "asked"),
    [
        ((112.0, 98.0), True),  # a new high and the low reverses
        ((112.0, 105.0), False),  # a new high only
        ((109.0, 98.0), False),  # the low reverses only
        ((108.0, 105.0), False),  # neither
    ],
)
def test_the_four_up_quadrants(bar3: tuple[float, float], asked: bool) -> None:
    bars = up_bars((105.0, *bar3, 105.0))
    results = []
    for which in ("HL", "LH"):
        order = CountingOrder(FixedOrder(which))
        results.append(run(bars, spec("10%"), order))
        assert bool(order.asked) is asked
    assert (results[0] == results[1]) is (not asked)


@pytest.mark.parametrize(
    ("bar3", "asked"),
    [
        ((100.0, 88.0), True),  # a new low and the high reverses
        ((95.0, 88.0), False),  # a new low only
        ((100.0, 91.0), False),  # the high reverses only
        ((95.0, 91.0), False),  # neither
    ],
)
def test_the_four_down_quadrants(bar3: tuple[float, float], asked: bool) -> None:
    bars = hl_bars([(101, 100), (97, 95), (92, 90), bar3])
    results = []
    for which in ("HL", "LH"):
        order = CountingOrder(FixedOrder(which))
        results.append(run(bars, spec("10%"), order))
        assert bool(order.asked) is asked
    assert (results[0] == results[1]) is (not asked)


def test_searching_ambiguity() -> None:
    bars = hl_bars([(100, 99), (111, 89)])
    order = CountingOrder(FixedOrder("HL"))
    hl = run(bars, spec("10%"), order)
    assert hl.pivots == (piv(0, 99, L, 1),)
    assert hl.provisional == piv(1, 111, H, None)
    assert order.asked == [at(1)]  # the first bar alone never asks
    lh = run(bars, spec("10%"), FixedOrder("LH"))
    assert lh.pivots == (piv(0, 100, H, 1),)
    assert lh.provisional == piv(1, 89, L, None)


def test_weekly_pivots_are_confirmed_at_the_next_monday() -> None:
    start = datetime(2026, 12, 21, tzinfo=UTC)
    bars = hl_bars([(100, 99), (105, 103), (110, 108)], tf=Timeframe.W1, start=start)
    result = run(bars, spec("10%", tf=Timeframe.W1))
    week = DURATION[Timeframe.W1]
    assert result.pivots == (Pivot(start, 99, L, start + 3 * week),)
    assert result.pivots[0].confirmed_at is not None
    assert result.pivots[0].confirmed_at.weekday() == 0


def test_feed_refuses_bars_that_are_not_new() -> None:
    zz = ZigZag(spec("10%"), OhlcOrder())
    bars = hl_bars(CASE1)
    zz.feed(bars.head(4))
    with pytest.raises(ValueError, match="not after"):
        zz.feed(bars.slice(3, 2))
    with pytest.raises(ValueError, match="not after"):
        zz.feed(bars.head(4))
    # A failed feed leaves the state alone.
    assert zz.state.processed_through == at(3)


def test_restore_and_continue() -> None:
    bars = hl_bars(CASE1)
    full = run(bars, spec("10%"))
    first = ZigZag(spec("10%"), OhlcOrder())
    a = first.feed(bars.head(4))
    second = ZigZag(spec("10%"), OhlcOrder(), first.state)
    b = second.feed(bars.tail(4))
    assert tuple(a + b) == full.pivots
    assert second.provisional == full.provisional
    assert second.state == full.state


def test_the_state_tracks_the_trend() -> None:
    assert run(hl_bars(CASE1[:2]), spec("10%")).state.trend is None
    assert run(hl_bars(CASE1[:3]), spec("10%")).state.trend is Direction.UP
    assert run(hl_bars(CASE1[:5]), spec("10%")).state.trend is Direction.DOWN
    assert run(hl_bars(CASE1[:2]), spec("10%")).provisional is None


def test_confirmation_is_never_before_the_bar_closes() -> None:
    for p in run(hl_bars(CASE1), spec("10%")).pivots:
        assert p.confirmed_at is not None
        assert p.confirmed_at >= p.ts + timedelta(hours=1)
