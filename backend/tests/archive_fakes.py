"""Fakes for the 1m archive tests: in-memory storage and archive store, and bar builders."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import polars as pl

from swellchart.data.archive import ArchivedMonth, covers, month_of
from swellchart.data.archive_store import DeleteOutcome
from swellchart.data.frame import CANDLE_SCHEMA, conform, empty_candles
from swellchart.data.storage import ObjectExists, ObjectNotFound, StorageError
from swellchart.domain import Timeframe
from tests.data_fakes import MemoryCandleStore

NOW = datetime(2026, 12, 21, 3, 30, tzinfo=UTC)


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def hourly_bars(
    start: datetime,
    end: datetime,
    *,
    price: float = 100.0,
    contract: str | None = None,
    step: timedelta = timedelta(hours=1),
) -> pl.DataFrame:
    """One 1m bar per `step` (sparse, so tests stay fast), prices rising a little each time."""
    rows = []
    ts, i = start, 0
    while ts < end:
        p = price + i * 0.01
        rows.append(
            {
                "ts_open": ts,
                "o": p,
                "h": p + 0.5,
                "l": p - 0.5,
                "c": p + 0.25,
                "v": 1.0 + i % 7,
                "contract_symbol": contract,
                "is_spike": False,
            }
        )
        ts += step
        i += 1
    return pl.DataFrame(rows, schema=CANDLE_SCHEMA) if rows else empty_candles()


class MemoryStorage:
    def __init__(self, *, public: bool = False) -> None:
        self.public = public
        self.objects: dict[str, bytes] = {}
        self.puts: list[str] = []
        self.gets: list[str] = []
        self.deleted: list[str] = []
        self.bucket_checks = 0
        self.corrupt: set[str] = set()
        self.corrupt_parts: set[str] = set()  # corrupt any path containing one of these
        self.lost: set[str] = set()
        self.fail_puts = 0
        self.fail_put_parts: set[str] = set()  # puts of paths containing one of these fail

    def check_bucket(self) -> None:
        self.bucket_checks += 1
        if self.public:
            raise StorageError("bucket candles-archive is public")

    def put(self, path: str, data: bytes, *, content_type: str) -> None:
        if self.fail_puts > 0:
            self.fail_puts -= 1
            raise StorageError("upload failed")
        if any(part in path for part in self.fail_put_parts):
            raise StorageError("upload failed")
        if path in self.objects:
            raise ObjectExists(path)
        self.puts.append(path)
        self.objects[path] = data

    def get(self, path: str) -> bytes:
        self.gets.append(path)
        if path in self.lost or path not in self.objects:
            raise ObjectNotFound(path)
        data = self.objects[path]
        if path in self.corrupt or any(part in path for part in self.corrupt_parts):
            data = data[:-1] + bytes([data[-1] ^ 0xFF])
        return data

    def delete(self, paths: Sequence[str]) -> None:
        for path in paths:
            self.deleted.append(path)
            self.objects.pop(path, None)
            self.corrupt.discard(path)
            self.lost.discard(path)


class MemoryArchiveStore:
    """ArchiveStore over a MemoryCandleStore, mirroring the SQL. It reads and writes the candle
    dict directly, not through upsert, so (like the SQL) a delete does not touch a data version."""

    def __init__(self, candles: MemoryCandleStore) -> None:
        self.candles = candles
        self.rows: dict[tuple[int, date], ArchivedMonth] = {}
        self.busy: set[int] = set()
        self.locks: list[int] = []
        self.reads: list[tuple[int, datetime, datetime]] = []
        self.before_delete: Callable[[date], None] | None = None
        self.run_lock_free = True
        self._tick = 0
        self.compaction: dict[date, tuple[int, int | None]] = {}
        self.compactions: list[date] = []
        self.busy_partitions: set[date] = set()
        self.continuous: dict[int, int] = {}
        self.size = 123_000_000

    @contextmanager
    def run_lock(self) -> Iterator[bool]:
        yield self.run_lock_free

    def database_bytes(self) -> int:
        return self.size

    def continuous_ids(self) -> dict[int, int]:
        return dict(self.continuous)

    def _frame(self, instrument_id: int) -> pl.DataFrame:
        return self.candles.bars.get((instrument_id, Timeframe.M1), empty_candles())

    def first_minute(self, instrument_id: int) -> datetime | None:
        frame = self._frame(instrument_id)
        return None if frame.is_empty() else frame["ts_open"].min()  # type: ignore[return-value]

    def count_minutes(self, instrument_id: int, start: datetime | None, end: datetime) -> int:
        frame = self._frame(instrument_id).filter(pl.col("ts_open") < end)
        if start is not None:
            frame = frame.filter(pl.col("ts_open") >= start)
        return frame.height

    def read_minutes(self, instrument_id: int, start: datetime, end: datetime) -> pl.DataFrame:
        self.reads.append((instrument_id, start, end))
        frame = self._frame(instrument_id)
        return frame.filter((pl.col("ts_open") >= start) & (pl.col("ts_open") < end))

    def archived(self, instrument_id: int) -> list[ArchivedMonth]:
        return sorted(
            (r for (i, _), r in self.rows.items() if i == instrument_id), key=lambda r: r.month
        )

    def archived_month(self, instrument_id: int, month: date) -> ArchivedMonth | None:
        return self.rows.get((instrument_id, month))

    def save_archive(self, row: ArchivedMonth, *, replaces: str | None) -> bool:
        key = (row.instrument_id, row.month)
        current = self.rows.get(key)
        if replaces is None:
            if current is not None:
                return False
            self.rows[key] = row
            return True
        if current is None or current.content_sha256 != replaces:
            return False
        self.rows[key] = replace(row, deleted_before=current.deleted_before)
        return True

    def delete_archived(
        self,
        instrument_id: int,
        month: date,
        *,
        content_sha256: str,
        content: pl.DataFrame,
        before: datetime,
        guard_ids: Sequence[int],
        quiet_minutes: int,
    ) -> DeleteOutcome:
        self.locks.append(instrument_id)
        if self.before_delete is not None:
            self.before_delete(month)
        if self.busy & set(guard_ids):
            return DeleteOutcome(0, "backfill running")
        current = self.rows.get((instrument_id, month))
        if current is None or current.content_sha256 != content_sha256:
            return DeleteOutcome(0, "archive changed")
        start = month_of(month)
        frame = self._frame(instrument_id)
        inside = (pl.col("ts_open") >= start) & (pl.col("ts_open") < before)
        rows = frame.filter(inside)
        if rows.is_empty():
            return DeleteOutcome(0)
        if not covers(content, rows):
            return DeleteOutcome(0, "rows differ from the archive")
        self.candles.bars[(instrument_id, Timeframe.M1)] = conform(frame.filter(~inside))
        was = current.deleted_before
        self.rows[(instrument_id, month)] = replace(
            current, deleted_before=before if was is None else max(was, before)
        )
        self._tick += 1
        old = self.compaction.get(month)
        self.compaction[month] = (self._tick, old[1] if old else None)
        return DeleteOutcome(rows.height)

    def months_to_compact(self, before: datetime) -> list[date]:
        out = []
        for month, (deleted_at, compacted_at) in sorted(self.compaction.items()):
            ends = month_of(month).replace(
                year=month.year + (month.month == 12), month=month.month % 12 + 1
            )
            if ends <= before and (compacted_at is None or compacted_at < deleted_at):
                out.append(month)
        return out

    def compact_month(self, month: date, *, lock_timeout_s: float) -> bool:
        if month in self.busy_partitions:
            return False
        self._tick += 1
        self.compactions.append(month)
        deleted_at, _ = self.compaction[month]
        self.compaction[month] = (deleted_at, self._tick)
        return True
