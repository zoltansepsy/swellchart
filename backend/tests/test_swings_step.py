from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl
import pytest

from swellchart.data.frame import Instrument
from swellchart.data.step import LoadBars
from swellchart.data.timeframes import DURATION
from swellchart.domain import Sensitivity, Timeframe
from swellchart.pipeline import STEPS, BarClose, Step, run_bar_close
from swellchart.settings import AnalysisSettings
from swellchart.swings.levels import level_specs
from swellchart.swings.step import DetectSwings, SwingResult
from swellchart.swings.store import MemoryPivotStore
from swellchart.swings.zigzag import detect_pivots
from tests.data_fakes import BINANCE, BITSTAMP, T0, MemoryCandleStore, minute_bars
from tests.swing_fakes import OhlcOrder, at, close, hl_bars, walk_rows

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

    def __init__(
        self,
        n: int,
        *,
        seed: int = 1,
        config: AnalysisSettings | None = None,
        real_order: bool = False,
    ) -> None:
        self.candles = MemoryCandleStore()
        self.pivots = MemoryPivotStore()
        self.config = config or settings()
        self.rows = walk_rows(n, seed)
        self.stored = 0
        self.add(n)
        self.steps: list[Step] = [
            LoadBars(self.candles),
            DetectSwings(self.pivots, self.candles)
            if real_order  # the MinuteOrder, over whatever 1m bars are stored
            else DetectSwings(self.pivots, self.candles, order_factory=lambda *_: OhlcOrder()),
        ]

    def add(self, n: int) -> None:
        """Store the next n bars."""
        bars = minute_bars(T0 + self.stored * HOUR, self.rows[self.stored : self.stored + n], tf=H1)
        with self.candles.session() as s:
            s.upsert(BINANCE.id, H1, bars)
        self.stored += n

    def revise(self, i: int, *, high_by: float) -> None:
        """Change a stored bar's high, as a late 1m bar would."""
        o, h, low, c = self.rows[i]
        self.rows[i] = (o, h + high_by, low, c)
        with self.candles.session() as s:
            s.upsert(BINANCE.id, H1, minute_bars(at(i), [self.rows[i]], tf=H1))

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


def test_the_steps_are_data_fvgs_then_swings() -> None:
    names = [s.name for s in STEPS]
    assert names[:3] == ["data", "fvgs", "swings"]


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


def test_the_same_bar_dispatched_again_costs_nothing() -> None:
    rig = Rig(200)
    first = rig.run(199)
    before = {s: rig.rows_of(s) for s in Sensitivity}
    states = {s: rig.state_of(s) for s in Sensitivity}
    again = rig.run(199)
    assert not any(lv.rebuilt for lv in again.levels.values())
    assert not again.any_new_pivot
    assert {s: rig.rows_of(s) for s in Sensitivity} == before
    assert {s: rig.state_of(s) for s in Sensitivity} == states
    for sens, level in again.levels.items():
        assert level.pivots == first.levels[sens].pivots
        assert level.provisional == first.levels[sens].provisional


def test_a_revised_newest_bar_rebuilds(caplog: pytest.LogCaptureFixture) -> None:
    rig = Rig(200)
    rig.run(199)
    rig.revise(199, high_by=500)
    with caplog.at_level(logging.INFO):
        result = rig.run(199)
    assert all(lv.rebuilt for lv in result.levels.values())
    assert "data" in caplog.text
    reference = cold(rig.rows, 200, rig.config)
    for sens in Sensitivity:
        assert rig.rows_of(sens) == reference.rows_of(sens)
        assert any(p.price == rig.rows[199][1] for p in rig.rows_of(sens).values())


def test_a_burst_of_revisions_rebuilds_once() -> None:
    rig = Rig(250)
    rig.run(249)
    for i in range(150, 164):  # one ingest revises 14 buckets
        rig.revise(i, high_by=15)
    results = [rig.run(i) for i in range(150, 164)]
    assert [any(lv.rebuilt for lv in r.levels.values()) for r in results] == [True] + [False] * 13
    reference = cold(rig.rows, 250, rig.config)
    for sens in Sensitivity:
        assert rig.rows_of(sens) == reference.rows_of(sens)
        assert rig.state_of(sens).state.processed_through == at(249)


def test_bars_filled_in_inside_the_processed_range_rebuild(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = Rig(300)
    # Bars 50..199 are not loaded yet: a forward backfill that has done its first chunk only.
    with rig.candles.session() as s:
        s.replace_range(BINANCE.id, H1, at(50), at(200), minute_bars(T0, [], tf=H1))
    rig.run(299)
    with rig.candles.session() as s:  # the next chunk: nothing is dispatched
        s.upsert(BINANCE.id, H1, minute_bars(at(50), rig.rows[50:200], tf=H1))
    rig.grow(1)
    with caplog.at_level(logging.INFO):
        result = rig.run(300)
    assert all(lv.rebuilt for lv in result.levels.values())
    reference = cold(rig.rows, 301, rig.config)
    for sens in Sensitivity:
        assert rig.rows_of(sens) == reference.rows_of(sens)
        assert rig.state_of(sens).state == reference.state_of(sens).state


def test_an_older_as_of_never_moves_the_table_back() -> None:
    rig = Rig(250)
    rig.run(249)
    rig.revise(230, high_by=40)
    result = rig.run(230)  # the revised bucket is dispatched again
    assert all(lv.rebuilt for lv in result.levels.values())
    final = cold(rig.rows, 250, rig.config)
    prefix = cold(rig.rows, 231, rig.config).candles.frame(BINANCE, H1)
    window_start = at(231 - LOOKBACK)
    for spec in level_specs(H1, rig.config):
        sens = spec.sensitivity
        # The table is what a full recomputation gives, up to the newest bar...
        assert rig.rows_of(sens) == final.rows_of(sens)
        assert rig.state_of(sens).state.processed_through == at(249)
        # ...and the result is as of bar 230, so it sees nothing later.
        expected = detect_pivots(prefix, spec, OhlcOrder())
        assert result.levels[sens].pivots == tuple(
            p for p in expected.pivots if p.ts >= window_start
        )
        assert result.levels[sens].provisional == expected.provisional


def test_an_older_bucket_dispatched_again_with_unchanged_data_gives_its_own_result() -> None:
    rig = Rig(250)
    rig.run(249)
    before = {s: rig.rows_of(s) for s in Sensitivity}
    result = rig.run(230)
    assert not result.any_new_pivot
    assert {s: rig.rows_of(s) for s in Sensitivity} == before
    prefix = cold(rig.rows, 231, rig.config).candles.frame(BINANCE, H1)
    for spec in level_specs(H1, rig.config):
        expected = detect_pivots(prefix, spec, OhlcOrder())
        level = result.levels[spec.sensitivity]
        assert level.pivots == tuple(p for p in expected.pivots if p.ts >= at(231 - LOOKBACK))
        assert level.provisional == expected.provisional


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
    assert "data" in caplog.text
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
    assert "data" in caplog.text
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
    assert rig.pivots.locks == [(BINANCE.id, H1)]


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


def test_the_order_decided_from_1m_bars_survives_their_deletion() -> None:
    candles = MemoryCandleStore()
    pivots = MemoryPivotStore()
    config = AnalysisSettings.from_overrides(
        {"swings": {"sensitivity": {"1h": ["10%", "10%", "10%"]}}}
    )
    # Bar 3 is an outside bar: its open and close are in the middle, so the OHLC rule says "LH".
    rows = [
        (100.0, 99.0),
        (105.0, 103.0),
        (110.0, 108.0),
        (105.0, 112.0, 98.0, 105.0),
        (100.0, 99.0),
    ]
    with candles.session() as s:
        s.upsert(BINANCE.id, H1, hl_bars(rows))
        # Its 1m bars say the high came first.
        minutes = [(105.0, 112.0, 104.0, 106.0)] + [(106.0, 107.0, 104.0, 105.0)] * 30
        minutes += [(105.0, 105.0, 98.0, 100.0)] + [(100.0, 106.0, 99.0, 105.0)] * 28
        s.upsert(BINANCE.id, Timeframe.M1, minute_bars(at(3), minutes))
    steps: list[Step] = [LoadBars(candles), DetectSwings(pivots, candles)]  # the real MinuteOrder

    def served(t: datetime) -> list[tuple[int, str, float]]:
        got = pivots.read(
            BINANCE.id, H1, sensitivities=[Sensitivity.MEDIUM], start=None, end=None,
            confirmed_by=t, limit=100,
        )[Sensitivity.MEDIUM]  # fmt: skip
        return [(p.ts.hour, p.kind.value, p.price) for p in got.pivots]

    run_bar_close(BarClose(BINANCE.key, H1, close(4), config), steps)
    live = served(close(4))
    assert live == [(10, "L", 99.0), (13, "H", 112.0)]
    assert pivots.orders[(BINANCE.id, H1)][at(3)].first == "HL"
    # Much later the 1m bars are gone, bar 0 is revised (a high that is not a pivot) and bar 5
    # closes: the levels rebuild, and the stored order still decides bar 3.
    with candles.session() as s:
        s.replace_range(BINANCE.id, Timeframe.M1, T0, T0 + timedelta(days=1), minute_bars(T0, []))
        s.upsert(BINANCE.id, H1, hl_bars([(100.5, 99.0)], start=at(0)))
        s.upsert(BINANCE.id, H1, hl_bars([(101.0, 100.0)], start=at(5)))
    result = run_bar_close(BarClose(BINANCE.key, H1, close(5), config), steps).results["swings"]
    assert result.levels[Sensitivity.MEDIUM].rebuilt
    assert served(close(4)) == live
    assert pivots.orders[(BINANCE.id, H1)][at(3)].first == "HL"


def test_binance_bars_added_before_its_first_bar_rebuild_the_composed_series(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rows = walk_rows(261, 8)
    day = datetime(2026, 1, 5, tzinfo=UTC)
    d1 = Timeframe.D1

    def daily(first: int, last: int) -> pl.DataFrame:
        return minute_bars(day + timedelta(days=first), rows[first:last], tf=d1)

    def run(candles: MemoryCandleStore, pivots: MemoryPivotStore, last: int) -> SwingResult:
        steps: list[Step] = [
            LoadBars(candles),
            DetectSwings(pivots, candles, order_factory=lambda *_: OhlcOrder()),
        ]
        bar = BarClose(BINANCE.key, d1, day + timedelta(days=last + 1), settings())
        result = run_bar_close(bar, steps).results["swings"]
        assert isinstance(result, SwingResult)
        return result

    candles, pivots = MemoryCandleStore(), MemoryPivotStore()
    with candles.session() as s:
        s.upsert(BITSTAMP.id, d1, daily(50, 150))
        s.upsert(BINANCE.id, d1, daily(150, 260))
    run(candles, pivots, 259)
    # Binance data for days 100..149 arrives: later than Bitstamp's first bar, earlier than
    # Binance's own, so the middle of the composed series changes (Binance replaces Bitstamp).
    changed = daily(100, 150).with_columns((pl.col("h") + 30).alias("h"))
    with candles.session() as s:
        s.upsert(BINANCE.id, d1, changed)
        s.upsert(BINANCE.id, d1, daily(260, 261))
    with caplog.at_level(logging.INFO):
        result = run(candles, pivots, 260)
    assert all(lv.rebuilt for lv in result.levels.values())
    assert "data" in caplog.text
    reference_pivots = MemoryPivotStore()
    run(candles, reference_pivots, 260)
    for sens in Sensitivity:
        key = (BINANCE.id, d1, sens)
        assert pivots.pivots[key] == reference_pivots.pivots[key]


def test_a_revision_one_day_back_resumes_from_a_checkpoint(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = Rig(400)
    rig.run(399)
    assert rig.pivots.checkpoints[(BINANCE.id, H1, Sensitivity.MEDIUM)]  # one per UTC day
    rig.revise(380, high_by=40)  # 19 hours back
    before = rig.candles.rows_read.get(H1, 0)
    with caplog.at_level(logging.INFO):
        result = rig.run(380)  # its own run, as the dispatcher sends a revision
    read = rig.candles.rows_read[H1] - before
    assert "swings resume" in caplog.text
    assert "swings rebuild" not in caplog.text
    # The data step's window (lookback + 2 rows) and the bars after the checkpoint (under 2 days),
    # not the 400 of the history.
    assert read <= LOOKBACK + 2 + 48
    assert all(lv.rebuilt for lv in result.levels.values())
    reference = cold(rig.rows, 400, rig.config)
    for sens in Sensitivity:
        assert rig.rows_of(sens) == reference.rows_of(sens)
        assert rig.state_of(sens).state == reference.state_of(sens).state
    # The checkpoints after the revision were replaced by the replay's own.
    for sens in Sensitivity:
        assert (
            rig.pivots.checkpoints[(BINANCE.id, H1, sens)]
            == (reference.pivots.checkpoints[(BINANCE.id, H1, sens)])
        )


def test_a_revision_before_every_checkpoint_rebuilds(caplog: pytest.LogCaptureFixture) -> None:
    rig = Rig(900)  # checkpoints reach 30 days (720 bars) back from the last bar
    rig.run(899)
    rig.revise(10, high_by=40)
    with caplog.at_level(logging.INFO):
        result = rig.run(899)
    assert "no checkpoint" in caplog.text
    assert all(lv.rebuilt for lv in result.levels.values())
    reference = cold(rig.rows, 900, rig.config)
    for sens in Sensitivity:
        assert rig.rows_of(sens) == reference.rows_of(sens)


def test_a_write_that_only_changes_volume_costs_the_swings_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = Rig(200)
    rig.run(199)
    states = {s: rig.state_of(s) for s in Sensitivity}
    version = rig.candles.data_version(BINANCE.id, H1)
    for i in (100, 150):
        bars = minute_bars(at(i), [rig.rows[i]], tf=H1)
        with rig.candles.session() as s:
            s.upsert(BINANCE.id, H1, bars.with_columns(pl.col("v") + 1.0))
    rig.grow(1)
    with caplog.at_level(logging.INFO):
        result = rig.run(200)
    assert rig.candles.data_version(BINANCE.id, H1) == version
    assert not any(lv.rebuilt for lv in result.levels.values())
    assert "swings rebuild" not in caplog.text
    assert "swings resume" not in caplog.text
    for sens in Sensitivity:
        assert rig.state_of(sens).first_bar == states[sens].first_bar


def test_a_late_minute_changes_the_order_decided_from_the_minutes() -> None:
    candles = MemoryCandleStore()
    pivots = MemoryPivotStore()
    config = AnalysisSettings.from_overrides(
        {"swings": {"sensitivity": {"1h": ["10%", "10%", "10%"]}}}
    )
    rows = [
        (100.0, 99.0),
        (105.0, 103.0),
        (110.0, 108.0),
        (105.0, 112.0, 98.0, 105.0),
        (100.0, 99.0),
    ]
    flat = (105.0, 106.0, 104.0, 105.0)
    minutes = [flat] * 60
    minutes[10] = (105.0, 105.0, 98.0, 100.0)  # the low (98) at minute 10
    minutes[40] = (100.0, 112.0, 99.0, 105.0)  # the high (112) at minute 40
    with candles.session() as s:
        s.upsert(BINANCE.id, H1, hl_bars(rows))
        s.upsert(BINANCE.id, Timeframe.M1, minute_bars(at(3), minutes))
    steps: list[Step] = [LoadBars(candles), DetectSwings(pivots, candles)]

    def served() -> list[tuple[int, str, float]]:
        got = pivots.read(
            BINANCE.id, H1, sensitivities=[Sensitivity.MEDIUM], start=None, end=None,
            confirmed_by=close(4), limit=100,
        )[Sensitivity.MEDIUM]  # fmt: skip
        return [(p.ts.hour, p.kind.value, p.price) for p in got.pivots]

    run_bar_close(BarClose(BINANCE.key, H1, close(4), config), steps)
    assert pivots.orders[(BINANCE.id, H1)][at(3)].first == "LH"
    # A late minute 5 also reaches 112: the H1 bar is unchanged (volume at most), the order is not.
    late = minute_bars(at(3) + 5 * timedelta(minutes=1), [(105.0, 112.0, 104.0, 106.0)])
    with candles.session() as s:
        s.upsert(BINANCE.id, Timeframe.M1, late)
    pivots.states.clear()  # a rebuild for another reason
    run_bar_close(BarClose(BINANCE.key, H1, close(4), config), steps)
    assert pivots.orders[(BINANCE.id, H1)][at(3)].first == "HL"
    assert served() == [(10, "L", 99.0), (13, "H", 112.0)]


class WriteBetween:
    """A step that writes once, between the data step and the swings step: a revision that lands
    after the data step read its window."""

    name = "write_between"

    def __init__(self, write: Any) -> None:
        self._write = write
        self.done = False

    def __call__(self, bar: BarClose) -> None:
        if not self.done:
            self.done = True
            self._write()


def test_a_revision_between_the_data_step_and_the_swings_session_is_fed() -> None:
    rig = Rig(250)
    rig.run(199)
    # Bars 200..249 are stored: this run is as of bar 210, the revised bar 205 lies after what the
    # level processed (bar 199), and the bump is read by the session, so the version is the new one.
    writer = WriteBetween(lambda: rig.revise(205, high_by=60))
    rig.steps.insert(1, writer)
    rig.run(210)
    assert writer.done
    reference = cold(rig.rows, 211, rig.config)
    for sens in Sensitivity:
        assert rig.rows_of(sens) == reference.rows_of(sens)
        assert rig.state_of(sens).state == reference.state_of(sens).state
    # And the next close continues from the right state.
    rig.run(211)
    reference = cold(rig.rows, 212, rig.config)
    for sens in Sensitivity:
        assert rig.rows_of(sens) == reference.rows_of(sens)


def test_removing_the_newest_bars_back_to_a_checkpoint_rebuilds(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = Rig(400)
    rig.run(399)
    # The newest bars back to the first one of a UTC day are removed: the checkpoint before that
    # day is the last state, and no bar follows it.
    first_of_day = next(i for i in range(399, 0, -1) if at(i).hour == 0 and i < 390)
    with rig.candles.session() as s:
        s.replace_range(BINANCE.id, H1, at(first_of_day), at(400), minute_bars(T0, [], tf=H1))
    with caplog.at_level(logging.INFO):
        result = rig.run(first_of_day - 1)
    assert "no bar after the checkpoint" in caplog.text
    assert "swings resume" not in caplog.text
    assert all(lv.rebuilt for lv in result.levels.values())
    reference = cold(rig.rows, first_of_day, rig.config)
    for sens in Sensitivity:
        assert rig.rows_of(sens) == reference.rows_of(sens)


class WaveRig:
    """The BTC wave series on 1d or 1w: Binance from bar `LISTED`, Bitstamp over every bar, with
    other prices, so a Bitstamp bar fed in Binance's place shows."""

    N = 140
    LISTED = 60

    def __init__(self, tf: Timeframe) -> None:
        self.tf = tf
        self.start = datetime(2026, 1, 5, tzinfo=UTC)  # a Monday
        self.binance = walk_rows(self.N, 11)
        self.bitstamp = walk_rows(self.N, 12)
        self.candles = MemoryCandleStore()
        self.pivots = MemoryPivotStore()
        self.steps: list[Step] = [
            LoadBars(self.candles),
            DetectSwings(self.pivots, self.candles, order_factory=lambda *_: OhlcOrder()),
        ]

    def when(self, i: int) -> datetime:
        return self.start + i * DURATION[self.tf]

    def put(self, inst: Instrument, first: int, stop: int) -> None:
        rows = self.binance if inst is BINANCE else self.bitstamp
        if first < stop:
            with self.candles.session() as s:
                s.upsert(
                    inst.id, self.tf, minute_bars(self.when(first), rows[first:stop], tf=self.tf)
                )

    def revise(self, inst: Instrument, i: int) -> None:
        rows = self.binance if inst is BINANCE else self.bitstamp
        o, h, low, c = rows[i]
        rows[i] = (o, h + 200, low, c)
        self.put(inst, i, i + 1)

    def run(self, last: int) -> SwingResult:
        bar = BarClose(BINANCE.key, self.tf, self.when(last + 1), settings())
        result = run_bar_close(bar, self.steps).results["swings"]
        assert isinstance(result, SwingResult)
        return result

    def stored(self) -> dict[Sensitivity, Any]:
        out = {}
        for sens in Sensitivity:
            key = (BINANCE.id, self.tf, sens)
            level = self.pivots.states[key]
            out[sens] = (dict(self.pivots.pivots[key]), level.first_bar, level.state)
        return out

    def cold(self) -> WaveRig:
        """One cold run over all bars, as they are stored now."""
        rig = WaveRig(self.tf)
        rig.binance, rig.bitstamp = self.binance, self.bitstamp
        rig.put(BITSTAMP, 0, self.N)
        rig.put(BINANCE, self.LISTED, self.N)
        rig.run(self.N - 1)
        return rig


def wave_rig(tf: Timeframe, split: int) -> WaveRig:
    """A cold run as of bar `split`, with Bitstamp stored at least to Binance's first bar."""
    rig = WaveRig(tf)
    rig.put(BITSTAMP, 0, max(split, rig.LISTED) + 1)
    rig.put(BINANCE, rig.LISTED, split + 1)
    rig.run(split)
    return rig


@pytest.mark.parametrize("bitstamp_first", [True, False], ids=["before-the-run", "after-the-run"])
@pytest.mark.parametrize("split", [20, 58, 59, 60, 61, 100])
@pytest.mark.parametrize("tf", [Timeframe.D1, Timeframe.W1])
def test_the_composed_series_bar_by_bar_equals_a_cold_start(
    tf: Timeframe, split: int, bitstamp_first: bool, caplog: pytest.LogCaptureFixture
) -> None:
    rig = wave_rig(tf, split)
    caplog.set_level(logging.INFO)
    for i in range(split + 1, rig.N):
        if i > rig.LISTED and bitstamp_first:
            rig.put(BITSTAMP, i, i + 1)
        rig.put(BINANCE, max(i, rig.LISTED), i + 1)  # nothing before it is listed
        if i % 9 == 0 and i - 2 >= rig.LISTED:  # a late revision: the levels resume
            rig.revise(BINANCE, i - 2)
        rig.run(i)
        if i > rig.LISTED and not bitstamp_first:
            rig.put(BITSTAMP, i, i + 1)
    if split < 100:
        assert "swings resume" in caplog.text
    assert rig.stored() == rig.cold().stored()


@pytest.mark.parametrize("tf", [Timeframe.D1, Timeframe.W1])
def test_a_new_bitstamp_bar_after_a_close_leaves_the_levels_incremental(
    tf: Timeframe, caplog: pytest.LogCaptureFixture
) -> None:
    rig = wave_rig(tf, 100)
    rig.put(BITSTAMP, 101, 102)
    caplog.set_level(logging.INFO)
    for i in (101, 102):
        rig.put(BINANCE, i, i + 1)
        result = rig.run(i)
        assert not any(lv.rebuilt for lv in result.levels.values())
        rig.put(BITSTAMP, i + 1, i + 2)
    assert "swings resume" not in caplog.text
    assert rig.stored() == wave_rig(tf, 102).stored()


@pytest.mark.parametrize("tf", [Timeframe.D1, Timeframe.W1])
def test_only_history_changes_that_the_composed_series_uses_count(
    tf: Timeframe, caplog: pytest.LogCaptureFixture
) -> None:
    rig = wave_rig(tf, 100)
    caplog.set_level(logging.INFO)
    rig.revise(BITSTAMP, rig.LISTED + 1)  # Binance covers it
    rig.put(BINANCE, 101, 102)
    result = rig.run(101)
    assert not any(lv.rebuilt for lv in result.levels.values())
    assert "swings re" not in caplog.text
    # Binance's first bar is Bitstamp's, and everything before it.
    for n, changed in enumerate((rig.LISTED, rig.LISTED - 1), start=102):
        rig.revise(BITSTAMP, changed)
        rig.put(BINANCE, n, n + 1)
        assert all(lv.rebuilt for lv in rig.run(n).levels.values())
