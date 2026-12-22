"""The `fvgs` pipeline step and the FVG history runner, over in-memory stores."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from swellchart.data.step import LoadBars
from swellchart.domain import Direction, GapKind, GapStatus, Timeframe
from swellchart.gaps.fill_tracker import FillTracker, track_history
from swellchart.gaps.fvg_step import DetectFvgs, FvgResult, run_fvg_history
from swellchart.pipeline import BarClose, Step, run_bar_close
from swellchart.settings import AnalysisSettings
from tests.data_fakes import BINANCE, BYBIT, CME_BTC, MemoryCandleStore, minute_bars
from tests.fill_fakes import MemoryFillStore, MemoryFvgStore, MinutesOf, MonthSplitter

H1 = Timeframe.H1
HOUR = timedelta(hours=1)
MIN = timedelta(minutes=1)
T0 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)


def config(**gaps: Any) -> AnalysisSettings:
    overrides: dict[str, Any] = {"data": {"analysis_lookback_bars": 500}}
    if gaps:
        overrides["gaps"] = gaps
    return AnalysisSettings.from_overrides(overrides)


def level_rows(levels: list[tuple[int, int]]) -> list[tuple[float, ...]]:
    """Flat bars at each level; moving 10 up or down puts one bridging bar between them and leaves
    exactly one FVG, at the first bar of the next level: up zone [L+1, L+9], down zone
    [L-9, L-1]."""
    rows: list[tuple[float, ...]] = []
    for k, (level, n) in enumerate(levels):
        if k:
            prev = levels[k - 1][0]
            if level > prev:
                rows.append((prev, prev + 11, prev - 1, level))
            else:
                rows.append((prev, prev + 1, prev - 11, level))
        rows += [(level, level + 1, level - 1, level)] * n
    return rows


LEVELS = [(100, 30), (110, 30), (100, 30), (110, 30)]  # FVGs at bars 31 (up), 62 (down), 93 (up)


def formed(index: int) -> datetime:
    return T0 + (index + 1) * HOUR


class Rig:
    def __init__(self, levels: list[tuple[int, int]] | None = None, **gaps: Any) -> None:
        self.rows = level_rows(levels or LEVELS)
        self.candles = MemoryCandleStore()
        self.fills = MemoryFillStore()
        self.fvgs = MemoryFvgStore(self.fills)
        self.minutes = MinutesOf(self.candles)
        self.tracker = FillTracker(self.fills, self.minutes, self.candles)
        self.step = DetectFvgs(self.fvgs, self.tracker, self.candles)
        self.config = config(**gaps)
        with self.candles.session() as s:
            s.upsert(BINANCE.id, H1, minute_bars(T0, self.rows, tf=H1))
            # The 1m series follows the 1h one: 60 minutes repeating each bar's range.
            minute_rows = [r for r in self.rows for _ in range(60)]
            s.upsert(BINANCE.id, Timeframe.M1, minute_bars(T0, minute_rows))

    def run(self, bars_closed: int, key: str = BINANCE.key, tf: Timeframe = H1) -> FvgResult:
        as_of = T0 + bars_closed * HOUR
        bar = run_bar_close(
            BarClose(key, tf, as_of, self.config), [LoadBars(self.candles), self.step]
        )
        result = bar.results["fvgs"]
        assert isinstance(result, FvgResult)
        return result

    def fvg_rows(self) -> list[Any]:
        return sorted(
            (r for r in self.fills.gaps.values() if r.kind is GapKind.FVG),
            key=lambda r: (r.tf.value if r.tf else "", r.formed_at),
        )


class Boom:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"touched {name}")


def test_an_instrument_or_timeframe_outside_the_settings_is_skipped_and_touches_nothing() -> None:
    step = DetectFvgs(Boom(), Boom(), Boom())  # type: ignore[arg-type]
    for key, tf in [(CME_BTC.key, H1), (BINANCE.key, Timeframe.W1), (BINANCE.key, Timeframe.M1)]:
        bar = BarClose(key, tf, T0, config())
        assert step(bar).skipped


def test_it_needs_the_data_step() -> None:
    rig = Rig()
    with pytest.raises(RuntimeError, match="data step"):
        rig.step(BarClose(BINANCE.key, H1, T0 + 50 * HOUR, rig.config))


def test_the_plan_instrument_is_an_fvg_instrument_too() -> None:
    rig = Rig()
    with rig.candles.session() as s:
        s.upsert(BYBIT.id, H1, minute_bars(T0, rig.rows, tf=H1))
    result = rig.run(40, key=BYBIT.key)
    assert result.changes is not None
    assert result.changes.inserted == 1
    assert [r.instrument_id for r in rig.fvg_rows()] == [BYBIT.id]


def test_it_inserts_the_fvgs_found_and_a_repeat_changes_nothing() -> None:
    rig = Rig()
    first = rig.run(40)
    assert first.changes is not None
    assert first.changes.inserted == 1
    (row,) = rig.fvg_rows()
    assert (row.direction, row.zone_low, row.zone_high, row.fill_target) == (
        Direction.UP, 101.0, 109.0, 101.0,
    )  # fmt: skip
    assert row.formed_at == formed(31)
    assert (row.tier.value, row.hidden, row.contract_symbol) == ("minor", False, None)
    again = rig.run(40)
    assert again.changes is not None
    assert not again.changes.changed


def test_only_fvgs_closed_in_the_last_seven_days_are_detected_live() -> None:
    rig = Rig([(100, 30), (110, 300)])  # one FVG at bar 31; 331 bars
    rig.run(331)  # bar 31 formed 299 hours before as_of: older than 7 days (168 h)
    assert rig.fvg_rows() == []
    rig.run(100)
    assert len(rig.fvg_rows()) == 1


def test_a_revised_candle_in_scope_revises_the_fvg_and_one_older_than_seven_days_is_left() -> None:
    rig = Rig()
    rig.run(100)
    (row,) = [r for r in rig.fvg_rows() if r.formed_at == formed(31)]
    first_id = row.id
    assert rig.fills.checkpoints  # tracked by the step
    with rig.candles.session() as s:  # candle 31 now opens higher: the zone is 101-108
        s.upsert(BINANCE.id, H1, minute_bars(T0 + 31 * HOUR, [(109.0, 110.0, 108.0, 109.0)], tf=H1))
    result = rig.run(101)
    assert result.changes is not None
    assert result.changes.revised == 1
    assert rig.fills.row(first_id).zone_high == 108.0
    # Reset, then tracked again from its formation in the same run: filled by the bridge bar.
    assert rig.fills.checkpoints[first_id].identity == rig.fills.row(first_id).identity()
    assert rig.fills.row(first_id).status is GapStatus.FILLED
    with rig.candles.session() as s:  # now it closes the gap no more
        s.upsert(BINANCE.id, H1, minute_bars(T0 + 31 * HOUR, [(100.0, 101.0, 99.0, 100.0)], tf=H1))
    deleted = rig.run(102)
    assert deleted.changes is not None
    assert deleted.changes.deleted == 1
    assert first_id not in rig.fills.gaps
    assert first_id not in rig.fills.checkpoints

    old = Rig([(100, 30), (110, 300)])
    old.run(100)
    (kept,) = old.fvg_rows()
    with old.candles.session() as s:
        s.upsert(BINANCE.id, H1, minute_bars(T0 + 31 * HOUR, [(100.0, 101.0, 99.0, 100.0)], tf=H1))
    old.run(331)
    assert old.fills.row(kept.id).zone_high == 109.0  # untouched: not in scope


def test_fvgs_are_hidden_after_the_age_limit_and_a_raised_limit_shows_them_again() -> None:
    rig = Rig(fvg_max_age_bars={"1h": 20})
    rig.run(60)  # bar 31 closed 29 bars before the newest: hidden
    (row,) = rig.fvg_rows()
    assert row.hidden
    rig.config = config(fvg_max_age_bars={"1h": 500})
    result = rig.run(60)
    assert result.changes is not None
    assert result.changes.shown == 1
    assert not rig.fills.row(row.id).hidden
    # A timeframe missing from the setting is never hidden.
    rig.config = config(fvg_max_age_bars={"4h": 1})
    rig.run(61)
    assert not rig.fills.row(row.id).hidden


def test_a_hidden_fvg_is_still_tracked() -> None:
    rig = Rig(fvg_max_age_bars={"1h": 5})
    rig.run(75)  # filled at bar 61 (the bridge) by the 1m bars
    (row,) = [r for r in rig.fvg_rows() if r.formed_at == formed(31)]
    assert row.hidden
    assert row.status is GapStatus.FILLED


def test_a_revision_run_reconciles_but_neither_tracks_nor_changes_hidden() -> None:
    rig = Rig(fvg_max_age_bars={"1h": 500})
    rig.run(100)
    saves = len(rig.fills.saves)
    older = rig.run(70)  # as_of before the watermark
    assert older.fills is None
    assert older.changes is not None
    assert older.changes.hidden == older.changes.shown == 0
    assert len(rig.fills.saves) == saves
    assert rig.fvgs.calls[-1][4] is None  # no Hide


def test_new_fvgs_are_tracked_from_the_1m_bars_with_an_exact_fill_time() -> None:
    rig = Rig()
    result = rig.run(80)
    assert result.fills is not None
    by_time = {r.formed_at: r for r in rig.fvg_rows()}
    up, down = by_time[formed(31)], by_time[formed(62)]
    # The 1m bars repeat the bridge bar (110 -> 100) in hour 61: its first minute reaches 101.
    assert (up.status, up.filled_at) == (GapStatus.FILLED, T0 + 61 * HOUR + MIN)
    assert (down.status, down.fill_pct) == (GapStatus.OPEN, 0.0)


def test_every_timeframe_of_the_instrument_is_tracked_by_any_fvg_step_run() -> None:
    rig = Rig()
    h4 = rig.fills.add_fvg(
        BINANCE, Timeframe.H4, formed(31), direction=Direction.UP, zone_low=101, zone_high=109
    )
    rig.run(100)
    assert h4 in rig.fills.checkpoints
    assert rig.fills.row(h4).status is GapStatus.FILLED


def test_a_failing_fill_tracker_does_not_fail_the_step(caplog: pytest.LogCaptureFixture) -> None:
    rig = Rig()

    class Failing:
        def watermark(self, instrument_id: int) -> datetime | None:
            return None

        def track(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("boom")

    rig.step = DetectFvgs(rig.fvgs, Failing(), rig.candles)  # type: ignore[arg-type]
    result = rig.run(40)
    assert result.fills is None
    assert result.changes is not None
    assert result.changes.inserted == 1
    assert any("gap fills for" in m for m in caplog.messages)


def snapshot(fills: MemoryFillStore) -> list[tuple[Any, ...]]:
    return sorted(
        (
            r.instrument_id,
            r.tf,
            r.formed_at,
            r.direction,
            r.zone_low,
            r.zone_high,
            r.fill_target,
            r.contract_symbol,
            r.hidden,
            r.status,
            r.fill_pct,
            r.filled_at,
            r.max_excursion,
        )
        for r in fills.gaps.values()
    )


def test_history_equals_live() -> None:
    live = Rig(fvg_max_age_bars={"1h": 30})
    n = len(live.rows)
    for closed in range(20, n + 1):
        live.run(closed)
    final = T0 + n * HOUR

    hist_fills = MemoryFillStore()
    hist_fvgs = MemoryFvgStore(hist_fills)
    found, hidden, changes = run_fvg_history(
        hist_fvgs, live.candles, BINANCE, H1, final, live.config, dry_run=False
    )
    assert found == 3
    assert hidden == 2  # bars 31 and 62 closed more than 30 bars before the newest
    assert changes is not None
    assert changes.inserted == 3
    track_history(
        hist_fills, MonthSplitter(live.candles), BINANCE, final, since=None, dry_run=False
    )
    assert snapshot(live.fills) == snapshot(hist_fills)
    statuses = [row[9] for row in snapshot(live.fills)]
    assert statuses.count(GapStatus.FILLED) == 2
    assert statuses.count(GapStatus.OPEN) == 1


def test_the_history_runner_dry_run_writes_nothing() -> None:
    rig = Rig()
    found, _, changes = run_fvg_history(
        rig.fvgs, rig.candles, BINANCE, H1, T0 + 124 * HOUR, rig.config, dry_run=True
    )
    assert (found, changes) == (3, None)
    assert rig.fvgs.calls == []


def test_the_bitstamp_history_spliced_before_the_wave_series_makes_no_fvgs() -> None:
    from tests.data_fakes import BITSTAMP

    rig = Rig([(100, 5)])
    day = timedelta(days=1)
    # Bitstamp: 27 daily bars ending at T0 (the overlap bar). The gap up to 110 closes on the bar
    # of T0 - 1 day, so it is formed at T0: inside the 7-day scope of a run at T0 + 6 days.
    bitstamp = level_rows([(100, 24), (110, 2)])
    # Binance: only 6 daily bars (too few for an ATR of its own), all at 110.
    binance = level_rows([(110, 6)])
    with rig.candles.session() as s:
        s.upsert(BITSTAMP.id, Timeframe.D1, minute_bars(T0 - 26 * day, bitstamp, tf=Timeframe.D1))
        s.upsert(BINANCE.id, Timeframe.D1, minute_bars(T0, binance, tf=Timeframe.D1))
    steps: list[Step] = [LoadBars(rig.candles), rig.step]
    bar = BarClose(BINANCE.key, Timeframe.D1, T0 + 6 * day, rig.config)
    spliced = LoadBars(rig.candles)(bar)
    assert spliced.bars.height > 20  # the data step did splice the Bitstamp history
    result = run_bar_close(bar, steps).results["fvgs"]
    assert result.changes is not None
    assert result.changes.inserted == 0  # without the cut, Bitstamp's gap would be inserted
    assert [r for r in rig.fvg_rows() if r.tf is Timeframe.D1] == []
