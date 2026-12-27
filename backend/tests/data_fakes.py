"""Helpers shared by the data tests: bar builders, instruments and an in-memory candle store."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl

from swellchart.data.frame import (
    CANDLE_COLUMNS,
    CANDLE_SCHEMA,
    Candle,
    Instrument,
    conform,
    empty_candles,
)
from swellchart.data.health import FeedRow
from swellchart.data.resample import resample
from swellchart.data.timeframes import DURATION
from swellchart.domain import FeedState, InstrumentKind, Timeframe

T0 = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)  # a Monday


def minute_bars(
    start: datetime,
    ohlc_rows: Sequence[tuple[float, ...]],
    *,
    contract: str | Sequence[str | None] | None = None,
    spikes: Iterable[int] = (),
    tf: Timeframe = Timeframe.M1,
) -> pl.DataFrame:
    """Consecutive bars from `start`. A row is (o, h, l, c) or (o, h, l, c, v); `spikes` lists
    row indexes flagged as spikes; `contract` is one symbol or one per row."""
    spike_set = set(spikes)
    contracts = [contract] * len(ohlc_rows) if isinstance(contract, str | None) else list(contract)
    rows = []
    for i, row in enumerate(ohlc_rows):
        o, h, low, c = row[:4]
        v = row[4] if len(row) > 4 else 1.0
        rows.append(
            {
                "ts_open": start + i * DURATION[tf],
                "o": o,
                "h": h,
                "l": low,
                "c": c,
                "v": v,
                "contract_symbol": contracts[i],
                "is_spike": i in spike_set,
            }
        )
    if not rows:
        return pl.DataFrame(schema=CANDLE_SCHEMA)
    return pl.DataFrame(rows, schema=CANDLE_SCHEMA)


def flat_bars(
    start: datetime, n: int, price: float = 100.0, half_range: float = 0.5, **kwargs: object
) -> pl.DataFrame:
    row = (price, price + half_range, price - half_range, price)
    return minute_bars(start, [row] * n, **kwargs)  # type: ignore[arg-type]


def ins(
    id_: int,
    key: str,
    kind: InstrumentKind,
    *,
    watched: bool = True,
    tick: float = 0.01,
    multiplier: float = 1,
) -> Instrument:
    symbol, rest = key.split("@")
    venue = rest.rsplit("-", 1)[0]
    return Instrument(id_, key, symbol, venue, kind, tick, multiplier, None, watched)


BINANCE = ins(1, "BTCUSDT@binance-spot", InstrumentKind.SPOT)
BYBIT = ins(2, "BTCUSDT@bybit-perp", InstrumentKind.PERP, tick=0.1)
BITSTAMP = ins(3, "BTCUSD@bitstamp-spot", InstrumentKind.SPOT, watched=False)
CME_BTC = ins(4, "BTC@cme-continuous", InstrumentKind.CONTINUOUS, tick=5, multiplier=5)
CME_ES = ins(5, "ES@cme-continuous", InstrumentKind.CONTINUOUS, tick=0.25, multiplier=50)
INSTRUMENTS = [BINANCE, BYBIT, BITSTAMP, CME_BTC, CME_ES]
# Ether, watched here (the migration leaves it hidden): what must still not happen once it is shown.
ETH_BINANCE = ins(6, "ETHUSDT@binance-spot", InstrumentKind.SPOT)
ETH_BYBIT = ins(7, "ETHUSDT@bybit-perp", InstrumentKind.PERP)


def minutes(start: datetime, n: int) -> list[datetime]:
    return [start + timedelta(minutes=i) for i in range(n)]


class MemoryCandleStore:
    """CandleStore and FeedStore on Polars frames, mirroring the SQL of PostgresCandleStore."""

    def __init__(self, instruments: Sequence[Instrument] = tuple(INSTRUMENTS)) -> None:
        self._instruments = list(instruments)
        self.bars: dict[tuple[int, Timeframe], pl.DataFrame] = {}
        self.holes: dict[int, set[datetime]] = {}
        self.feeds: dict[int, FeedRow] = {}
        self.events: list[dict[str, Any]] = []
        self.fetch_log: list[tuple[str, datetime, datetime]] = []
        self.locks: list[list[int]] = []
        # What was read and written, for tests that bound the work: (instrument id, start, end).
        self.range_reads: list[tuple[int, datetime, datetime]] = []
        self.head_reads: list[tuple[int, datetime]] = []
        self.writes: list[tuple[int, list[datetime]]] = []
        self.versions: dict[tuple[int, Timeframe], int] = {}
        # The first changed bar of each bump, oldest bump first (the `candle_change` log).
        self.change_log: dict[tuple[int, Timeframe], list[datetime]] = {}
        # Rows `read_candles` returned, per timeframe: tests that bound the work read it.
        self.rows_read: dict[Timeframe, int] = {}
        # All candle rows returned by any read: what the database would send.
        self.sent = 0

    def add_instrument(self, inst: Instrument) -> None:
        self._instruments.append(inst)

    def frame(self, instrument: Instrument, tf: Timeframe) -> pl.DataFrame:
        return self.bars.get((instrument.id, tf), empty_candles())

    # MarketReader --------------------------------------------------------------------------

    def instruments(self) -> list[Instrument]:
        return sorted(self._instruments, key=lambda i: i.id)

    def feed_states(self) -> dict[int, FeedRow]:
        return dict(self.feeds)

    def read_candles(
        self,
        instrument_id: int,
        tf: Timeframe,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
    ) -> pl.DataFrame:
        frame = self.bars.get((instrument_id, tf), empty_candles())
        if start is not None:
            frame = frame.filter(pl.col("ts_open") >= start)
        if end is not None:
            frame = frame.filter(pl.col("ts_open") < end)
        out = frame.sort("ts_open", descending=True).head(limit)
        self.rows_read[tf] = self.rows_read.get(tf, 0) + out.height
        return self._send(out)

    def _send(self, frame: pl.DataFrame) -> pl.DataFrame:
        self.sent += frame.height
        return frame

    def latest_bar(self, instrument_id: int, tf: Timeframe) -> Candle | None:
        frame = self.read_candles(instrument_id, tf, start=None, end=None, limit=1)
        return None if frame.is_empty() else Candle(**frame.row(0, named=True))

    def data_version(self, instrument_id: int, tf: Timeframe) -> int:
        return self.versions.get((instrument_id, tf), 0)

    def changes_since(
        self, instrument_id: int, tf: Timeframe, version: int
    ) -> list[datetime] | None:
        log = self.change_log.get((instrument_id, tf), [])
        if not 0 <= version <= len(log):
            return None
        return log[version:]

    def _rows(self, frame: pl.DataFrame) -> dict[datetime, tuple[Any, ...]]:
        # Volume does not count as a change.
        return {
            row[0]: row
            for row in frame.select(*[c for c in CANDLE_COLUMNS if c != "v"]).iter_rows()
        }

    def _note_changes(
        self,
        instrument_id: int,
        tf: Timeframe,
        new: pl.DataFrame,
        window: tuple[datetime, datetime] | None,
    ) -> None:
        """Bump the version when a write changes bars behind the newest stored one (the rule of
        PostgresCandleStore): `window` is the replaced range, or None for an upsert."""
        old = self.bars.get((instrument_id, tf), empty_candles())
        if old.is_empty():
            return
        newest = old["ts_open"].max()
        before, after = self._rows(old), self._rows(conform(new)) if not new.is_empty() else {}
        changed = [
            ts
            for ts, row in after.items()
            if ts < newest and before.get(ts) != row  # type: ignore[operator]
        ]
        if window is not None:
            changed += [
                ts
                for ts in before
                if ts < newest and window[0] <= ts < window[1] and ts not in after  # type: ignore[operator]
            ]
        if changed:
            key = (instrument_id, tf)
            self.versions[key] = self.versions.get(key, 0) + 1
            self.change_log.setdefault(key, []).append(min(changed))

    # CandleStore / CandleSession -----------------------------------------------------------

    @contextmanager
    def session(self) -> Iterator[MemoryCandleStore]:
        yield self

    def lock_instruments(self, ids: Iterable[int]) -> None:
        self.locks.append(sorted(set(ids)))

    def first_ts(self, instrument_id: int, tf: Timeframe) -> datetime | None:
        frame = self.bars.get((instrument_id, tf), empty_candles())
        return None if frame.is_empty() else frame["ts_open"].min()  # type: ignore[return-value]

    def latest_ts(self, instrument_id: int, tf: Timeframe) -> datetime | None:
        frame = self.bars.get((instrument_id, tf), empty_candles())
        return None if frame.is_empty() else frame["ts_open"].max()  # type: ignore[return-value]

    def read_range(
        self, instrument_id: int, tf: Timeframe, start: datetime, end: datetime
    ) -> pl.DataFrame:
        if tf is Timeframe.M1:
            self.range_reads.append((instrument_id, start, end))
        frame = self.bars.get((instrument_id, tf), empty_candles())
        return self._send(frame.filter((pl.col("ts_open") >= start) & (pl.col("ts_open") < end)))

    def read_head(self, instrument_id: int, tf: Timeframe, start: datetime, n: int) -> pl.DataFrame:
        if tf is Timeframe.M1:
            self.head_reads.append((instrument_id, start))
        frame = self.bars.get((instrument_id, tf), empty_candles())
        return self._send(frame.filter(pl.col("ts_open") >= start).head(n))

    def read_tail(
        self, instrument_id: int, tf: Timeframe, before: datetime, n: int
    ) -> pl.DataFrame:
        frame = self.bars.get((instrument_id, tf), empty_candles())
        return self._send(frame.filter(pl.col("ts_open") < before).tail(n))

    def resampled(
        self,
        instrument_id: int,
        base: Timeframe,
        tf: Timeframe,
        start: datetime,
        end: datetime,
    ) -> pl.DataFrame:
        frame = self.bars.get((instrument_id, base), empty_candles())
        part = frame.filter((pl.col("ts_open") >= start) & (pl.col("ts_open") < end))
        return self._send(resample(part, tf))

    def bar_bounds(
        self, instrument_id: int, tf: Timeframe, start: datetime, end: datetime
    ) -> tuple[datetime, datetime] | None:
        frame = self.bars.get((instrument_id, tf), empty_candles())
        part = frame.filter((pl.col("ts_open") >= start) & (pl.col("ts_open") < end))
        if part.is_empty():
            return None
        return part["ts_open"].min(), part["ts_open"].max()  # type: ignore[return-value]

    def missing_minutes(self, instrument_id: int, start: datetime, end: datetime) -> list[datetime]:
        frame = self.bars.get((instrument_id, Timeframe.M1), empty_candles())
        present = set(frame["ts_open"].to_list())
        span = max(0, (end - start) // timedelta(minutes=1))
        missing = [m for m in minutes(start, span) if m not in present]
        self.sent += len(missing)
        return missing

    def upsert(self, instrument_id: int, tf: Timeframe, bars: pl.DataFrame) -> int:
        self._note_changes(instrument_id, tf, bars, None)
        old = self.bars.get((instrument_id, tf), empty_candles())
        if tf is Timeframe.M1:
            self.writes.append((instrument_id, bars["ts_open"].to_list()))
        self.bars[(instrument_id, tf)] = conform(pl.concat([old, conform(bars)]))
        return bars.height

    def replace_range(
        self, instrument_id: int, tf: Timeframe, start: datetime, end: datetime, bars: pl.DataFrame
    ) -> None:
        self._note_changes(instrument_id, tf, bars, (start, end))
        old = self.bars.get((instrument_id, tf), empty_candles())
        keep = old.filter((pl.col("ts_open") < start) | (pl.col("ts_open") >= end))
        self.bars[(instrument_id, tf)] = conform(pl.concat([keep, conform(bars)]))

    def clear_holes(self, instrument_id: int, minutes: Sequence[datetime]) -> None:
        self.holes.setdefault(instrument_id, set()).difference_update(minutes)

    def recorded_holes(self, instrument_id: int, start: datetime, end: datetime) -> list[datetime]:
        return sorted(m for m in self.holes.get(instrument_id, set()) if start <= m < end)

    def record_holes(self, instrument_id: int, minutes: Sequence[datetime]) -> None:
        # As the check constraint on candle_hole: whole minutes only.
        assert all(m.second == 0 and m.microsecond == 0 for m in minutes), "hole off the minute"
        self.holes.setdefault(instrument_id, set()).update(minutes)

    # FeedStore -----------------------------------------------------------------------------

    def record_bar(
        self,
        instrument_id: int,
        last_bar_close: datetime,
        cadence: timedelta,
        received_at: datetime,
        source_delay: timedelta | None = None,
    ) -> FeedRow:
        old = self.feeds.get(instrument_id)
        if old is None:
            row = FeedRow(
                instrument_id,
                cadence,
                last_bar_close,
                received_at,
                FeedState.LIVE,
                received_at,
                source_delay,
            )
        else:
            row = replace(
                old,
                cadence=cadence,
                last_bar_close=max(old.last_bar_close, last_bar_close),
                last_received_at=received_at,
                source_delay=source_delay,
            )
        self.feeds[instrument_id] = row
        return row

    def forget_feeds(self, instrument_ids: Collection[int]) -> int:
        return sum(self.feeds.pop(i, None) is not None for i in instrument_ids)

    def set_feed_state(
        self,
        instrument_id: int,
        state: FeedState,
        at: datetime,
        ref_id: str,
        payload: dict[str, Any],
    ) -> bool:
        row = self.feeds[instrument_id]
        if row.status is state:
            return False
        self.feeds[instrument_id] = replace(row, status=state, status_since=at)
        self.events.append(
            {"type": "health", "ref_id": ref_id, "payload": payload, "user_id": None}
        )
        return True
