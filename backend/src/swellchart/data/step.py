"""The pipeline's `data` step: the closed bars every later step analyses (spec: Core loop)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import polars as pl

from swellchart.data.frame import Instrument
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.data.timeframes import DURATION, POLARS_EVERY
from swellchart.domain import Timeframe

if TYPE_CHECKING:
    from swellchart.pipeline import BarClose


@dataclass(frozen=True, slots=True)
class BarData:
    instrument: Instrument
    timeframe: Timeframe
    # Closed bars only (bucket end <= as_of), oldest first, at most the lookback. Bars flagged
    # `is_spike` are kept: later steps must not build gaps, pivots or fills from them.
    bars: pl.DataFrame


def compose_history(primary: pl.DataFrame, history: pl.DataFrame) -> pl.DataFrame:
    """`history` bars up to the first `primary` bar, then `primary`. If history has a bar at that
    exact ts_open, primary's first bar (a partial bucket: Binance listed BTCUSDT mid-week) is
    dropped in its favour."""
    if primary.is_empty():
        return history
    first = primary["ts_open"][0]
    older = history.filter(pl.col("ts_open") <= first)
    if (older["ts_open"] == first).any():
        primary = primary.slice(1)
    return pl.concat([older, primary])


def _closed_tail(
    reader: MarketReader,
    instrument_id: int,
    tf: Timeframe,
    as_of: datetime,
    lookback: int,
    *,
    end: datetime | None = None,
) -> pl.DataFrame:
    rows = reader.read_candles(instrument_id, tf, start=None, end=end, limit=lookback + 2)
    bars = rows.reverse()
    closed = pl.col("ts_open").dt.truncate(POLARS_EVERY[tf]) + DURATION[tf] <= as_of
    return bars.filter(closed).tail(lookback)


class LoadBars:
    name: str = "data"

    def __init__(self, reader: MarketReader | None = None) -> None:
        self._reader = reader

    def __call__(self, bar: BarClose) -> BarData:
        reader = self._reader or get_market_reader()
        data = bar.settings.data
        lookback = data.analysis_lookback_bars
        by_key = {i.key: i for i in reader.instruments()}
        instrument = by_key.get(bar.instrument)
        if instrument is None:
            raise LookupError(f"Unknown instrument {bar.instrument!r}")
        # Every read stops at as_of, so a run as of T never sees (or is shifted by) later data.
        bars = _closed_tail(
            reader, instrument.id, bar.timeframe, bar.as_of, lookback, end=bar.as_of
        )
        # History only fills in before the series' first stored bar: a window that is already
        # full (reaches `lookback`) must not have its oldest bar replaced.
        if (
            bar.instrument == data.wave_series_btc
            and bar.timeframe in (Timeframe.D1, Timeframe.W1)
            and bars.height < lookback
        ):
            past = by_key.get(data.wave_series_btc_history)
            if past is None:
                raise LookupError(f"Unknown instrument {data.wave_series_btc_history!r}")
            first = bars["ts_open"][0] if not bars.is_empty() else None
            end = bar.as_of
            if first is not None:
                end = min(first + timedelta(microseconds=1), bar.as_of)
            history = _closed_tail(reader, past.id, bar.timeframe, bar.as_of, lookback, end=end)
            bars = compose_history(bars, history).tail(lookback)
        return BarData(instrument, bar.timeframe, bars)
