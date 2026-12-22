"""The `MarketReader` of a replay: history up to the bar being analysed and nothing after it.

`advance` sets the horizon (the bar's as_of) and every read returns only bars closed by it, the 1m
bars included. That is stricter than live, where a forming bar can be seen: a replay's stored
"forming" bar already holds its final, future values.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta

import numpy as np
import numpy.typing as npt
import polars as pl

from swellchart.backtest.coverage import opens_of
from swellchart.backtest.sources import ReplaySources
from swellchart.data.archive import month_of, next_month
from swellchart.data.frame import Candle, Instrument, empty_candles
from swellchart.data.health import FeedRow
from swellchart.data.step import history_series
from swellchart.data.timeframes import DURATION
from swellchart.domain import Timeframe
from swellchart.settings import AnalysisSettings

_MINUTE = timedelta(minutes=1)
_TICK = timedelta(microseconds=1)

# (instrument, start, end) -> its stored 1m frames for that range, oldest first
Minutes = Callable[[Instrument, datetime, datetime], Iterator[pl.DataFrame]]


class _Bars:
    """A frame, oldest first, with its open times as a numpy array: the data step reads on every
    close, and numpy finds a slice far faster than a filter or a Polars search."""

    __slots__ = ("frame", "ts")

    def __init__(self, frame: pl.DataFrame) -> None:
        self.frame = frame
        self.ts: npt.NDArray[np.datetime64] = frame["ts_open"].dt.replace_time_zone(None).to_numpy()

    def window(self, start: datetime | None, upper: datetime, limit: int) -> pl.DataFrame:
        """The last `limit` rows with start <= ts_open < upper, oldest first."""
        lo = 0 if start is None else int(np.searchsorted(self.ts, _np(start)))
        hi = int(np.searchsorted(self.ts, _np(upper)))
        lo = max(lo, hi - limit)
        return self.frame.slice(lo, max(hi - lo, 0))


def _np(at: datetime) -> np.datetime64:
    return np.datetime64(at.astimezone(UTC).replace(tzinfo=None), "us")


@dataclass(frozen=True, slots=True)
class Proxy:
    source_id: int  # the instrument whose 1m bars stand in
    until: datetime | None  # stand in for minutes before this (None: always)


class ReplayMarket:
    """`MarketReader` over preloaded bars of 15m and above and 1m months read on demand."""

    def __init__(
        self,
        instruments: Sequence[Instrument],
        frames: Mapping[tuple[int, Timeframe], pl.DataFrame],
        minutes: Minutes,
        *,
        minute_ids: Collection[int],
        minute_start: datetime,
        proxies: Mapping[int, Proxy] | None = None,
        watched: Collection[int] = (),
        months_kept: int = 4,
    ) -> None:
        self._instruments = sorted(
            (replace(i, watched=True) if i.id in watched else i for i in instruments),
            key=lambda i: i.id,
        )
        self._by_id = {i.id: i for i in self._instruments}
        self._frames = {key: _Bars(f) for key, f in frames.items()}
        self._minutes = minutes
        self._minute_ids = frozenset(minute_ids)
        self._minute_start = minute_start
        self._proxies = dict(proxies or {})
        self._months_kept = months_kept
        # The open times of every stored month loaded, for the coverage count.
        self._opens: dict[tuple[int, datetime], npt.NDArray[np.datetime64]] = {}
        # Per instrument, its latest used months, oldest use first.
        self.cache: dict[int, OrderedDict[datetime, _Bars]] = {}
        self.horizon: datetime | None = None

    @classmethod
    def load(
        cls,
        sources: ReplaySources,
        settings: AnalysisSettings,
        wave: Instrument,
        perp: Instrument,
        cme: Sequence[Instrument],
        *,
        minute_start: datetime,
        end: datetime,
    ) -> ReplayMarket:
        instruments = sources.instruments()
        by_key = {i.key: i for i in instruments}
        frames: dict[tuple[int, Timeframe], pl.DataFrame] = {}
        for tf in settings.data.timeframes:
            frames[(wave.id, tf)] = sources.bars(wave, tf, end)
        watched = {wave.id, perp.id, *(c.id for c in cme)}
        for tf in [t for t in settings.data.timeframes if t in (Timeframe.D1, Timeframe.W1)]:
            key = history_series(wave.key, tf, settings.data)
            past = by_key.get(key) if key is not None else None
            if past is not None:
                frames[(past.id, tf)] = sources.bars(past, tf, end)
                watched.add(past.id)
        return cls(
            instruments,
            frames,
            sources.minute_months,
            minute_ids={wave.id, perp.id, *(c.id for c in cme)},
            minute_start=minute_start,
            # Before the perpetual's history begins the wave series stands in for it (basis 0).
            proxies={perp.id: Proxy(wave.id, sources.first_minute(perp))},
            watched=watched,
        )

    def advance(self, as_of: datetime) -> None:
        if self.horizon is not None and as_of < self.horizon:
            raise ValueError(f"the replay cannot go back from {self.horizon} to {as_of}")
        self.horizon = as_of

    def frame(self, instrument_id: int, tf: Timeframe) -> pl.DataFrame:
        """Every stored bar of the series, horizon or not: for the list of bar closes."""
        bars = self._frames.get((instrument_id, tf))
        return empty_candles() if bars is None else bars.frame

    # MarketReader -----------------------------------------------------------------------------

    def instruments(self) -> list[Instrument]:
        return list(self._instruments)

    def feed_states(self) -> dict[int, FeedRow]:
        return {}

    def read_candles(
        self,
        instrument_id: int,
        tf: Timeframe,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> pl.DataFrame:
        if self.horizon is None or limit <= 0:
            return empty_candles()
        # ts_open + length <= horizon, as an exclusive upper bound on ts_open.
        upper = self.horizon - DURATION[tf] + _TICK
        upper = upper if end is None else min(upper, end)
        if tf is Timeframe.M1:
            return self._read_minutes(instrument_id, start, upper, limit)
        bars = self._frames.get((instrument_id, tf))
        if bars is None:
            return empty_candles()
        return bars.window(start, upper, limit).reverse()

    def latest_bar(self, instrument_id: int, tf: Timeframe) -> Candle | None:
        rows = self.read_candles(instrument_id, tf, start=None, end=None, limit=1)
        return None if rows.is_empty() else Candle(**rows.row(0, named=True))

    def data_version(self, instrument_id: int, tf: Timeframe) -> int:
        return 0  # replayed data never changes

    def changes_since(
        self, instrument_id: int, tf: Timeframe, version: int
    ) -> list[datetime] | None:
        return [] if version == 0 else None

    def first_ts(self, instrument_id: int, tf: Timeframe) -> datetime | None:
        if tf is Timeframe.M1:
            return self._minute_start if instrument_id in self._minute_ids else None
        frame = self.frame(instrument_id, tf)
        if frame.is_empty():
            return None
        first: datetime = frame["ts_open"][0]
        return first

    # 1m ---------------------------------------------------------------------------------------

    def _read_minutes(
        self, instrument_id: int, start: datetime | None, upper: datetime, limit: int
    ) -> pl.DataFrame:
        lo = self._minute_start if start is None else max(start, self._minute_start)
        if instrument_id not in self._minute_ids or upper <= lo:
            return empty_candles()
        # Newest month first, stopping once there are `limit` rows.
        month = month_of((upper - _TICK).astimezone(UTC).date().replace(day=1))
        parts: list[pl.DataFrame] = []
        rows = 0
        while rows < limit and next_month(month) > lo:
            part = self._month(instrument_id, month).window(lo, upper, limit - rows)
            if not part.is_empty():
                parts.append(part)
                rows += part.height
            month = month_of((month - _TICK).date().replace(day=1))
        if not parts:
            return empty_candles()
        return pl.concat(parts[::-1]).reverse()

    def _month(self, instrument_id: int, month: datetime) -> _Bars:
        kept = self.cache.setdefault(instrument_id, OrderedDict())
        bars = kept.get(month)
        if bars is None:
            bars = _Bars(self._load_month(instrument_id, month))
            kept[month] = bars
            while len(kept) > self._months_kept:
                kept.popitem(last=False)
        else:
            kept.move_to_end(month)
        return bars

    def stored_opens(
        self, instrument_id: int, months: Sequence[date]
    ) -> Iterator[npt.NDArray[np.datetime64]]:
        """The open times of the instrument's own 1m bars (no stand-in), a month at a time, horizon
        or not. A month the replay has loaded is not read again."""
        for day in months:
            month = month_of(day)
            if (instrument_id, month) not in self._opens:
                self._stored_month(instrument_id, month)
            yield self._opens[(instrument_id, month)]

    def _stored_month(self, instrument_id: int, month: datetime) -> pl.DataFrame:
        parts = list(self._minutes(self._by_id[instrument_id], month, next_month(month)))
        frame = pl.concat(parts) if parts else empty_candles()
        self._opens[(instrument_id, month)] = opens_of(frame)
        return frame

    def _load_month(self, instrument_id: int, month: datetime) -> pl.DataFrame:
        proxy = self._proxies.get(instrument_id)
        if proxy is None:
            return self._stored_month(instrument_id, month)
        until = proxy.until
        if until is None or next_month(month) <= until:
            return self._month(proxy.source_id, month).frame
        own = self._stored_month(instrument_id, month)
        if month >= until:
            return own
        stand_in = self._month(proxy.source_id, month).frame
        return pl.concat(
            [stand_in.filter(pl.col("ts_open") < until), own.filter(pl.col("ts_open") >= until)]
        )
