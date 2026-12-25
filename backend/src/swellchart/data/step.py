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
from swellchart.settings import DataSettings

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


# "Every bar" for `read_candles`, whose limit is a plain integer.
_ALL_BARS = 2**31 - 1


def _closed_tail(
    reader: MarketReader,
    instrument_id: int,
    tf: Timeframe,
    as_of: datetime,
    lookback: int | None,
    *,
    end: datetime | None = None,
    start: datetime | None = None,
) -> pl.DataFrame:
    limit = _ALL_BARS if lookback is None else lookback + 2
    rows = reader.read_candles(instrument_id, tf, start=start, end=end, limit=limit)
    bars = rows.reverse()
    closed = pl.col("ts_open").dt.truncate(POLARS_EVERY[tf]) + DURATION[tf] <= as_of
    bars = bars.filter(closed)
    return bars if lookback is None else bars.tail(lookback)


def history_series(instrument_key: str, tf: Timeframe, data: DataSettings) -> str | None:
    """The older series that precedes `instrument_key` on `tf`: Bitstamp before the BTC wave series
    on 1d and 1w; otherwise None."""
    if instrument_key == data.wave_series_btc and tf in (Timeframe.D1, Timeframe.W1):
        return data.wave_series_btc_history
    return None


def load_closed_bars(
    reader: MarketReader,
    instrument_key: str,
    tf: Timeframe,
    as_of: datetime,
    data: DataSettings,
    *,
    lookback: int | None,
    after: datetime | None = None,
) -> BarData:
    """What LoadBars returns. With lookback=None it returns every closed bar up to as_of: swings
    need it for full recomputation. With `after`, only the bars whose ts_open is later than it
    (and the lookback, if any, counts from the end): a resume from a checkpoint reads no more.
    Those bars are the same as in a read without `after`."""
    start = None if after is None else after + timedelta(microseconds=1)
    by_key = {i.key: i for i in reader.instruments()}
    instrument = by_key.get(instrument_key)
    if instrument is None:
        raise LookupError(f"Unknown instrument {instrument_key!r}")
    # Every read stops at as_of, so a run as of T never sees (or is shifted by) later data.
    bars = _closed_tail(reader, instrument.id, tf, as_of, lookback, end=as_of, start=start)
    # History only fills in before the series' first stored bar: a window that is already
    # full (reaches `lookback`) must not have its oldest bar replaced.
    history_key = history_series(instrument_key, tf, data)
    if history_key is not None and after is not None:
        # A window after `after` does not show the series' first bar: one stored at or before
        # `after` means the window lies wholly past it.
        stored = reader.read_candles(
            instrument.id, tf, start=None, end=min(start or as_of, as_of), limit=1
        )
        if not stored.is_empty():
            history_key = None
    if history_key is not None and (lookback is None or bars.height < lookback):
        past = by_key.get(history_key)
        if past is None:
            raise LookupError(f"Unknown instrument {history_key!r}")
        first = bars["ts_open"][0] if not bars.is_empty() else None
        end = as_of
        if first is not None:
            end = min(first + timedelta(microseconds=1), as_of)
        history = _closed_tail(reader, past.id, tf, as_of, lookback, end=end, start=start)
        bars = compose_history(bars, history)
        if lookback is not None:
            bars = bars.tail(lookback)
    return BarData(instrument, tf, bars)


class LoadBars:
    name: str = "data"

    def __init__(self, reader: MarketReader | None = None) -> None:
        self._reader = reader

    def __call__(self, bar: BarClose) -> BarData:
        reader = self._reader or get_market_reader()
        data = bar.settings.data
        return load_closed_bars(
            reader,
            bar.instrument,
            bar.timeframe,
            bar.as_of,
            data,
            lookback=data.analysis_lookback_bars,
        )
