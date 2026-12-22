"""1m bars for any range, read from Postgres and the Parquet archive (spec: Data layer › Storage).

For the backtester and gap backfills. `read` returns a range in one frame; `iter_months` gives one
calendar month at a time, so a multi-year read never holds more than a month (and a small cache).
Postgres wins for a minute that is in both. A damaged or missing archive file raises: it never
returns partial data silently.

It opens its own pool connections (and, for the archive's manifest, takes no lock), so it must not
be called while the caller holds a pool connection in a transaction (a `CandleSession`, or the swing
session of #12, which holds lock namespace 7): that would need a second connection from the same
pool. An advisory lock on a dedicated connection (`hold_backfill_locks`) is fine. Read before
opening the session, or add a variant that takes the caller's connection.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Iterator
from datetime import datetime

import polars as pl

from swellchart.data.archive import (
    ArchiveCorrupt,
    ArchivedMonth,
    ArchiveError,
    content_digest,
    decode_parquet,
    merge_month,
    month_of,
    months_between,
    next_month,
    sha256_hex,
)
from swellchart.data.archive_store import ArchiveStore, PostgresArchiveStore
from swellchart.data.frame import CANDLE_SCHEMA, Candle, Instrument, empty_candles
from swellchart.data.storage import ObjectNotFound, ObjectStorage, supabase_storage_from_env
from swellchart.env import Env, get_env


class OneMinuteHistory:
    def __init__(
        self, store: ArchiveStore, storage: ObjectStorage, *, cached_months: int = 3
    ) -> None:
        self._store = store
        self._storage = storage
        self._cached_months = cached_months
        self._cache: OrderedDict[str, pl.DataFrame] = OrderedDict()
        self._lock = threading.Lock()

    def read(
        self, instrument: Instrument, start: datetime, end: datetime, *, contract: str | None = None
    ) -> pl.DataFrame:
        """start <= ts_open < end, oldest first, in the candle schema."""
        frames = list(self.iter_months(instrument, start, end, contract=contract))
        return pl.concat(frames) if frames else empty_candles()

    def iter_months(
        self, instrument: Instrument, start: datetime, end: datetime, *, contract: str | None = None
    ) -> Iterator[pl.DataFrame]:
        """One non-empty frame per calendar month, oldest first."""
        if start.tzinfo is None or end.tzinfo is None:
            raise ValueError("naive datetime: pass aware UTC datetimes")
        for m in months_between(start, end):
            lo, hi = max(start, m), min(end, next_month(m))
            # Postgres first, the manifest second: a delete committed in between is then covered,
            # because the row names a version that holds the deleted rows.
            live = self._store.read_minutes(instrument.id, lo, hi)
            row = self._store.archived_month(instrument.id, m.date())
            frame = live
            if row is not None:
                month_frame = self._month(instrument, row)
                inside = month_frame.filter((pl.col("ts_open") >= lo) & (pl.col("ts_open") < hi))
                frame = merge_month(inside, live)
            if contract is not None:
                frame = frame.filter(pl.col("contract_symbol") == contract)
            if not frame.is_empty():
                yield frame.cast(CANDLE_SCHEMA)  # type: ignore[arg-type]

    def last_before(self, instrument: Instrument, ts: datetime) -> Candle | None:
        """The newest 1m bar before `ts` that is in the archive, or None. For callers that found
        none in Postgres (a window older than the 1m retention)."""
        for row in reversed(self._store.archived(instrument.id)):
            lo = month_of(row.month)
            if lo >= ts:
                continue
            frame = self.read(instrument, lo, min(ts, next_month(lo)))
            if not frame.is_empty():
                return Candle(**frame.row(-1, named=True))
        return None

    # Archive files ----------------------------------------------------------------------------

    def _month(self, instrument: Instrument, row: ArchivedMonth) -> pl.DataFrame:
        try:
            return self._load(row)
        except ObjectNotFound:
            # The month may have moved to a new version (old object deleted) since we read it.
            again = self._store.archived_month(instrument.id, row.month)
            if again is not None and again.object_path != row.object_path:
                return self._load(again)
            raise ArchiveError(f"archived object missing: {row.object_path}") from None

    def _load(self, row: ArchivedMonth) -> pl.DataFrame:
        with self._lock:
            cached = self._cache.get(row.content_sha256)
            if cached is not None:
                self._cache.move_to_end(row.content_sha256)
                return cached
        data = self._storage.get(row.object_path)
        if sha256_hex(data) != row.file_sha256:
            raise ArchiveCorrupt(f"{row.object_path}: stored bytes do not match their checksum")
        frame = decode_parquet(data, row.month)
        if frame.height != row.row_count or content_digest(frame) != row.content_sha256:
            raise ArchiveCorrupt(f"{row.object_path}: rows do not match their checksum")
        with self._lock:
            self._cache[row.content_sha256] = frame
            while len(self._cache) > self._cached_months:
                self._cache.popitem(last=False)
        return frame


def history_from_env(env: Env | None = None) -> OneMinuteHistory:
    env = env or get_env()
    return OneMinuteHistory(PostgresArchiveStore(), supabase_storage_from_env(env))
