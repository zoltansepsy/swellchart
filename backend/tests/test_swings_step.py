from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl
import pytest

from swellchart.data.step import LoadBars
from swellchart.domain import Sensitivity, Timeframe
from swellchart.pipeline import STEPS, BarClose, Step, run_bar_close
from swellchart.settings import AnalysisSettings
from swellchart.swings.levels import level_specs
from swellchart.swings.step import DetectSwings, SwingResult
from swellchart.swings.store import MemoryPivotStore
from swellchart.swings.zigzag import detect_pivots
from tests.data_fakes import BINANCE, BITSTAMP, T0, MemoryCandleStore, minute_bars
from tests.swing_fakes import OhlcOrder, close, walk_rows

HOUR = timedelta(hours=1)
H1 = Timeframe.H1
LOOKBACK = 100


def settings(**swings: Any) -> AnalysisSettings:
    overrides: dict[str, Any] = {"data": {"analysis_lookback_bars": LOOKBACK}}
    if swings:
        overrides["swings"] = swings
    return AnalysisSettings.from_overrides(overrides)


class Rig:
    """A candle store, a pivot store and the two steps, as the worker wires them."""

    def __init__(self, n: int, *, seed: int = 1, config: AnalysisSettings | None = None) -> None:
        self.candles = MemoryCandleStore()
        self.pivots = MemoryPivotStore()
        self.config = config or settings()
        self.rows = walk_rows(n, seed)
        self.stored = 0
        self.add(n)
        self.steps: list[Step] = [
            LoadBars(self.candles),
            DetectSwings(self.pivots, self.candles, order_factory=lambda *_: OhlcOrder()),
        ]

    def add(self, n: int) -> None:
        """Store the next n bars."""
        bars = minute_bars(T0 + self.stored * HOUR, self.rows[self.stored : self.stored + n], tf=H1)
        with self.candles.session() as s:
            s.upsert(BINANCE.id, H1, bars)
        self.stored += n

    def grow(self, n: int) -> None:
        """Create and store n more bars."""
        self.rows += walk_rows(n, 100 + len(self.rows))
        self.add(n)

    def run(self, last: int, config: AnalysisSettings | None = None) -> SwingResult:
        """Dispatch the close of bar `last`."""
        bar = BarClose(BINANCE.key, H1, close(last), config or self.config)
        result = run_bar_close(bar, self.steps).results["swings"]
        assert isinstance(result, SwingResult)
        return result

    def rows_of(self, sens: Sensitivity) -> dict[datetime, Any]:
        return dict(self.pivots.pivots[(BINANCE.id, H1, sens)])

    def state_of(self, sens: Sensitivity) -> Any:
        return self.pivots.states[(BINANCE.id, H1, sens)]


def cold(rows: list[tuple[float, ...]], n: int, config: AnalysisSettings) -> Rig:
    """What a store holds after one cold-start run over the first n bars."""
    rig = Rig(0, config=config)
    rig.rows = rows
    rig.add(n)
    rig.run(n - 1)
    return rig


def test_the_steps_are_data_then_swings() -> None:
    assert [s.name for s in STEPS] == ["data", "swings"]


def test_a_cold_start_reads_the_whole_history() -> None:
    rig = Rig(300)
    result = rig.run(299)
    full = rig.candles.frame(BINANCE, H1)
    window_start = full["ts_open"][300 - LOOKBACK]
    assert result.any_new_pivot
    for spec in level_specs(H1, rig.config):
        expected = detect_pivots(full, spec, OhlcOrder())
        stored = rig.rows_of(spec.sensitivity)
        everything = [*expected.pivots, *([expected.provisional] if expected.provisional else [])]
        assert sorted(stored.values(), key=lambda p: p.ts) == everything
        level = result.levels[spec.sensitivity]
        assert level.rebuilt
        assert level.new_confirmed == ()
        assert level.pivots == tuple(p for p in expected.pivots if p.ts >= window_start)
        assert level.provisional == expected.provisional
    # The window is shorter than the history, so some pivots lie before it.
    fine = result.levels[Sensitivity.FINE]
    assert len(fine.pivots) < len(rig.rows_of(Sensitivity.FINE))


def test_incremental_runs_equal_a_cold_start() -> None:
    rig = Rig(250)
    rig.run(199)
    quiet = 0
    for last in range(200, 250):
        result = rig.run(last)
        reference = cold(rig.rows, last + 1, rig.config)
        assert not any(lv.rebuilt for lv in result.levels.values())
        for spec in level_specs(H1, rig.config):
            full = reference.candles.frame(BINANCE, H1)
            expected = detect_pivots(full, spec, OhlcOrder())
            level = result.levels[spec.sensitivity]
            assert level.new_confirmed == tuple(
                p for p in expected.pivots if p.confirmed_at == close(last)
            )
            assert level.provisional == expected.provisional
            assert rig.rows_of(spec.sensitivity) == reference.rows_of(spec.sensitivity)
            assert rig.state_of(spec.sensitivity) == reference.state_of(spec.sensitivity)
        quiet += not result.any_new_pivot
    assert 0 < quiet < 50  # some bars confirm nothing, and some do


def test_the_same_bar_dispatched_again_rebuilds_with_the_same_rows() -> None:
    rig = Rig(200)
    rig.run(199)
    before = {s: rig.rows_of(s) for s in Sensitivity}
    again = rig.run(199)
    assert all(lv.rebuilt for lv in again.levels.values())
    assert {s: rig.rows_of(s) for s in Sensitivity} == before


def test_a_revised_bar_gives_the_corrected_pivots() -> None:
    rig = Rig(200)
    rig.run(199)
    last = rig.candles.frame(BINANCE, H1).tail(1)
    revised = last.with_columns((pl.col("h") + 500).alias("h"))
    with rig.candles.session() as s:
        s.upsert(BINANCE.id, H1, revised)
    result = rig.run(199)
    assert all(lv.rebuilt for lv in result.levels.values())
    full = rig.candles.frame(BINANCE, H1)
    for spec in level_specs(H1, rig.config):
        expected = detect_pivots(full, spec, OhlcOrder())
        assert result.levels[spec.sensitivity].provisional == expected.provisional
        assert any(p.price == last["h"][0] + 500 for p in rig.rows_of(spec.sensitivity).values())


def test_changing_one_threshold_rebuilds_only_that_level(caplog: pytest.LogCaptureFixture) -> None:
    rig = Rig(200)
    rig.run(199)
    changed = settings(sensitivity={"1h": ["5atr", "4atr", "2.5atr"]})
    rig.grow(1)
    with caplog.at_level(logging.INFO):
        result = rig.run(200, changed)
    assert {s: lv.rebuilt for s, lv in result.levels.items()} == {
        Sensitivity.COARSE: True,
        Sensitivity.MEDIUM: False,
        Sensitivity.FINE: False,
    }
    assert "settings" in caplog.text
    assert rig.state_of(Sensitivity.COARSE).key.threshold == "5atr"


def test_a_window_that_misses_the_processed_bars_rebuilds(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = Rig(200)
    rig.run(199)
    rig.grow(150)
    with caplog.at_level(logging.INFO):
        result = rig.run(349)
    assert all(lv.rebuilt for lv in result.levels.values())
    assert "gap" in caplog.text
    reference = cold(rig.rows, 350, rig.config)
    assert rig.rows_of(Sensitivity.MEDIUM) == reference.rows_of(Sensitivity.MEDIUM)


def test_older_history_added_by_a_backfill_rebuilds(caplog: pytest.LogCaptureFixture) -> None:
    rig = Rig(250)
    # The first 50 bars are not loaded yet.
    with rig.candles.session() as s:
        s.replace_range(BINANCE.id, H1, T0, T0 + 50 * HOUR, minute_bars(T0, [], tf=H1))
    rig.run(249)
    assert rig.state_of(Sensitivity.MEDIUM).first_bar == T0 + 50 * HOUR
    with rig.candles.session() as s:
        s.upsert(BINANCE.id, H1, minute_bars(T0, rig.rows[:50], tf=H1))
    rig.grow(1)
    with caplog.at_level(logging.INFO):
        result = rig.run(250)
    assert all(lv.rebuilt for lv in result.levels.values())
    assert "history" in caplog.text
    assert rig.state_of(Sensitivity.MEDIUM).first_bar == T0


def test_the_btc_wave_series_is_composed_from_bitstamp_history(
    caplog: pytest.LogCaptureFixture,
) -> None:
    candles = MemoryCandleStore()
    pivots = MemoryPivotStore()
    rows = walk_rows(261, 7)
    day = datetime(2026, 1, 5, tzinfo=UTC)  # a Monday
    d1 = Timeframe.D1

    def daily(first: int, last: int) -> pl.DataFrame:
        return minute_bars(day + timedelta(days=first), rows[first:last], tf=d1)

    with candles.session() as s:
        s.upsert(BITSTAMP.id, d1, daily(50, 150))
        s.upsert(BINANCE.id, d1, daily(150, 260))
    steps: list[Step] = [
        LoadBars(candles),
        DetectSwings(pivots, candles, order_factory=lambda *_: OhlcOrder()),
    ]
    config = settings()
    key = (BINANCE.id, d1, Sensitivity.MEDIUM)
    run_bar_close(BarClose(BINANCE.key, d1, day + timedelta(days=260), config), steps)
    # The window holds Binance bars only, but the rebuild reads the composed series.
    assert pivots.states[key].first_bar == day + timedelta(days=50)
    # Older Bitstamp bars appear, and a new Binance bar closes.
    with candles.session() as s:
        s.upsert(BITSTAMP.id, d1, daily(0, 50))
        s.upsert(BINANCE.id, d1, daily(260, 261))
    with caplog.at_level(logging.INFO):
        result = run_bar_close(
            BarClose(BINANCE.key, d1, day + timedelta(days=261), config), steps
        ).results["swings"]
    assert "history" in caplog.text
    assert all(lv.rebuilt for lv in result.levels.values())
    assert pivots.states[key].first_bar == day


def test_results_as_of_t_do_not_change_when_later_bars_arrive() -> None:
    rig = Rig(200)
    rig.run(149)
    first = rig.pivots.read(
        BINANCE.id,
        H1,
        sensitivities=list(Sensitivity),
        start=None,
        end=None,
        confirmed_by=close(149),
        limit=1000,
    )
    rig.run(199)
    again = rig.pivots.read(
        BINANCE.id,
        H1,
        sensitivities=list(Sensitivity),
        start=None,
        end=None,
        confirmed_by=close(149),
        limit=1000,
    )
    assert {s: r.pivots for s, r in first.items()} == {s: r.pivots for s, r in again.items()}
    assert all(r.pivots for r in first.values())


def test_the_session_takes_the_instruments_lock() -> None:
    rig = Rig(120)
    rig.run(119)
    assert rig.pivots.locks == [BINANCE.id]


def test_one_minute_bars_have_no_swings() -> None:
    rig = Rig(10)
    bar = BarClose(BINANCE.key, Timeframe.M1, T0 + timedelta(minutes=5), rig.config)
    result = run_bar_close(bar, rig.steps).results["swings"]
    assert result.levels == {}


def test_no_bars_means_no_levels() -> None:
    rig = Rig(0)
    assert rig.run(5).levels == {}
    assert rig.pivots.locks == []


def test_the_step_needs_the_data_steps_bars() -> None:
    with pytest.raises(RuntimeError, match="data step"):
        DetectSwings(MemoryPivotStore(), MemoryCandleStore())(
            BarClose(BINANCE.key, H1, T0, AnalysisSettings())
        )
