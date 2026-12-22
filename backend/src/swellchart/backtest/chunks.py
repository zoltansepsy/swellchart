"""The yearly chunks of a run and the bar closes each one replays (spec: Walk-forward replay).
Pure."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol

import polars as pl

from swellchart.backtest.model import ChunkSpec
from swellchart.data.timeframes import DURATION, ORDER
from swellchart.domain import Timeframe
from swellchart.settings import BacktestSettings


class StoredBars(Protocol):
    def frame(self, instrument_id: int, tf: Timeframe) -> pl.DataFrame:
        """Every stored bar of the series, oldest first."""
        ...


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time(), UTC)


def plan_chunks(start: date, end: date, settings: BacktestSettings) -> list[ChunkSpec]:
    """One chunk per calendar year intersecting [start, end), oldest first, never an empty one."""
    out = []
    for year in range(start.year, end.year + 1):
        lo = _midnight(max(start, date(year, 1, 1)))
        hi = _midnight(min(end, date(year + 1, 1, 1)))
        if hi <= lo:
            continue
        out.append(ChunkSpec(year, lo, hi, lo - timedelta(days=settings.warmup_days)))
    return out


def bar_closes(
    market: StoredBars,
    instrument_id: int,
    timeframes: Sequence[Timeframe],
    start: datetime,
    end: datetime,
) -> list[tuple[datetime, Timeframe]]:
    """When each of the instrument's own stored bars closed, start < as_of <= end, sorted by
    (as_of, ORDER), the dispatcher's order. Bars before the wave series' first bar (Bitstamp
    history on 1d and 1w) give no closes: the series' first call rebuilds from all of them."""
    out: list[tuple[datetime, Timeframe]] = []
    for tf in timeframes:
        opens = market.frame(instrument_id, tf)["ts_open"]
        duration = DURATION[tf]
        out.extend(
            (ts + duration, tf) for ts in opens.to_list() if start < ts + duration <= end
        )
    return sorted(out, key=lambda c: (c[0], ORDER.index(c[1])))
