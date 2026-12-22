"""Helpers for the wave search tests: pivot sequences, levels cut from synthetic waves."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import polars as pl

from swellchart.data.timeframes import DURATION, bucket_end
from swellchart.domain import Degree, PivotKind, Sensitivity, Timeframe
from swellchart.settings import PriceScale
from swellchart.swings.levels import degree_for
from swellchart.swings.model import Pivot
from swellchart.swings.zigzag import detect_pivots
from swellchart.waves.search import LevelInput, SearchInput
from swellchart.waves.synthetic import SyntheticWave
from tests.data_fakes import BINANCE
from tests.swing_fakes import OhlcOrder, spec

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


__all__ = ["DURATION", "Degree", "INSTRUMENT", "T0", "level", "pivots", "search_input"]
