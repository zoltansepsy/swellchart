"""Helpers for the wave search tests: pivot sequences, levels cut from synthetic waves."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta

import polars as pl

from swellchart.data.step import LoadBars
from swellchart.data.timeframes import DURATION, bucket_end
from swellchart.domain import Degree, PivotKind, Sensitivity, Timeframe
from swellchart.pipeline import BarClose, Step, run_bar_close
from swellchart.settings import AnalysisSettings, PriceScale
from swellchart.swings.levels import degree_for
from swellchart.swings.model import Pivot
from swellchart.swings.step import DetectSwings
from swellchart.swings.store import MemoryPivotStore
from swellchart.swings.zigzag import detect_pivots
from swellchart.waves.search import LevelInput, SearchInput
from swellchart.waves.step import SearchWaves, WaveResult
from swellchart.waves.store import MemoryScenarioStore
from swellchart.waves.synthetic import SyntheticWave
from tests.data_fakes import BINANCE, MemoryCandleStore, minute_bars
from tests.data_fakes import T0 as RIG_T0
from tests.swing_fakes import OhlcOrder, at, close, spec
from tests.wave_fakes import ALL_FAMILIES

T0 = datetime(2025, 1, 6, tzinfo=UTC)

INSTRUMENT = BINANCE


def pivots(
    prices: Sequence[float],
    *,
    start: datetime = T0,
    step: timedelta = timedelta(hours=4),
    first: PivotKind = PivotKind.LOW,
    lag: int = 1,
) -> tuple[Pivot, ...]:
    """Alternating pivots one `step` apart, each confirmed `lag` steps later."""
    kind = first
    out: list[Pivot] = []
    for i, price in enumerate(prices):
        ts = start + i * step
        out.append(Pivot(ts, float(price), kind, ts + lag * step))
        kind = PivotKind.HIGH if kind is PivotKind.LOW else PivotKind.LOW
    return tuple(out)


def level(
    sensitivity: Sensitivity,
    pivs: Sequence[Pivot],
    provisional: Pivot | None = None,
    *,
    tf: Timeframe = Timeframe.H4,
    scale: PriceScale = "linear",
) -> LevelInput:
    return LevelInput(sensitivity, degree_for(tf, sensitivity), scale, tuple(pivs), provisional)


EMPTY_BARS = pl.DataFrame(
    schema={
        "ts_open": pl.Datetime("us", "UTC"),
        "o": pl.Float64,
        "h": pl.Float64,
        "l": pl.Float64,
        "c": pl.Float64,
        "v": pl.Float64,
        "is_spike": pl.Boolean,
    }
)


def search_input(
    levels: dict[Sensitivity, LevelInput],
    as_of: datetime,
    bars: pl.DataFrame = EMPTY_BARS,
    tf: Timeframe = Timeframe.H4,
) -> SearchInput:
    return SearchInput(INSTRUMENT, tf, as_of, levels, bars)


def synthetic_levels(
    sw: SyntheticWave,
    thresholds: dict[Sensitivity, str],
    cut_ts: datetime,
    *,
    tf: Timeframe = Timeframe.H4,
) -> SearchInput:
    """The wave's bars up to and including the bar opening at `cut_ts`, ZigZag levels at the given
    percent thresholds, as of that bar's close."""
    bars = sw.bars.filter(pl.col("ts_open") <= cut_ts)
    as_of = bucket_end(cut_ts, tf)
    levels: dict[Sensitivity, LevelInput] = {}
    for sens, threshold in thresholds.items():
        run = detect_pivots(bars, spec(threshold, tf=tf, sensitivity=sens), OhlcOrder())
        confirmed = tuple(
            p for p in run.pivots if p.confirmed_at is not None and p.confirmed_at <= as_of
        )
        levels[sens] = LevelInput(
            sens,
            degree_for(tf, sens),
            sw.spec.scale,
            confirmed,
            run.provisional,
        )
    return SearchInput(INSTRUMENT, tf, as_of, levels, bars)


__all__ = ["DURATION", "INSTRUMENT", "T0", "Degree", "level", "pivots", "search_input"]


# ---- the pipeline rig ----


H1 = Timeframe.H1
HOUR = timedelta(hours=1)
# Percent thresholds that suit synthetic data on 1h bars.
PERCENT = ("2%", "0.8%", "0.25%")


def wave_settings(lookback: int = 400, **waves: object) -> AnalysisSettings:
    overrides: dict[str, object] = {
        "data": {"analysis_lookback_bars": lookback},
        "swings": {"sensitivity": {"1h": list(PERCENT)}},
    }
    # The rigs search every family; some are off by default.
    overrides["waves"] = {**ALL_FAMILIES.model_dump(), **waves}
    return AnalysisSettings.from_overrides(overrides)


class WaveRig:
    """Candles, pivots, scenarios and the three steps, as the worker wires them: dispatch the close
    of bar i with `run(i)`."""

    def __init__(
        self,
        rows: list[tuple[float, ...]],
        *,
        config: AnalysisSettings | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.candles = MemoryCandleStore()
        self.pivots = MemoryPivotStore()
        self.scenarios = MemoryScenarioStore()
        self.config = config or wave_settings()
        self.rows = list(rows)
        self.stored = 0
        self.add(len(rows))
        self.waves = (
            SearchWaves(self.scenarios) if clock is None else SearchWaves(self.scenarios, clock)
        )
        self.steps: list[Step] = [
            LoadBars(self.candles),
            DetectSwings(self.pivots, self.candles, order_factory=lambda *_: OhlcOrder()),
            self.waves,
        ]

    origin = RIG_T0

    def add(self, n: int) -> None:
        bars = minute_bars(
            RIG_T0 + self.stored * HOUR, self.rows[self.stored : self.stored + n], tf=H1
        )
        with self.candles.session() as s:
            s.upsert(INSTRUMENT.id, H1, bars)
        self.stored += n

    def revise(self, i: int, *, high_by: float) -> None:
        o, h, low, c = self.rows[i]
        self.rows[i] = (o, h + high_by, low, c)
        with self.candles.session() as s:
            s.upsert(INSTRUMENT.id, H1, minute_bars(at(i), [self.rows[i]], tf=H1))

    def run(self, last: int, config: AnalysisSettings | None = None) -> WaveResult:
        bar = BarClose(INSTRUMENT.key, H1, close(last), config or self.config)
        result = run_bar_close(bar, self.steps).results["waves"]
        assert isinstance(result, WaveResult)
        return result


def impulse_rows(sw: SyntheticWave) -> list[tuple[float, ...]]:
    """The synthetic wave's bars as (o, h, l, c) rows."""
    frame: pl.DataFrame = sw.bars
    return [tuple(r) for r in frame.select("o", "h", "l", "c").rows()]
