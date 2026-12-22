"""The 1m archive's file format and month arithmetic (spec: Data layer › Storage).

Pure functions, no I/O. One Parquet file holds one instrument's 1m bars of one UTC calendar month.
Two checksums describe a file: the sha256 of its bytes (is the object intact) and the sha256 of its
rows in a fixed canonical form (is it the same data), so a library upgrade that writes different
bytes for the same rows changes nothing.
"""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import numpy as np
import polars as pl
from polars.exceptions import PolarsError

from swellchart.data.frame import CANDLE_COLUMNS, CANDLE_SCHEMA, conform
from swellchart.data.timeframes import bucket_start
from swellchart.domain import Timeframe

ARCHIVE_BUCKET = "candles-archive"
DIGEST_TAG = b"swellchart-1m-v1\n"
_KEY = re.compile(r"^[A-Za-z0-9._@-]+$")
_NO_CONTRACT = b"\xff\xff\xff\xff"


class ArchiveError(Exception):
    """The archive cannot be written or read as asked."""


class ArchiveCorrupt(ArchiveError):  # noqa: N818
    """A stored file does not match what was recorded about it."""


def _aware(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        raise ValueError("naive datetime: pass an aware UTC datetime")
    return ts.astimezone(UTC)


def month_start(ts: datetime) -> datetime:
    ts = _aware(ts)
    return datetime(ts.year, ts.month, 1, tzinfo=UTC)


def next_month(month: datetime) -> datetime:
    month = _aware(month)
    year, number = (month.year + 1, 1) if month.month == 12 else (month.year, month.month + 1)
    return datetime(year, number, 1, tzinfo=UTC)


def month_of(day: date) -> datetime:
    return datetime(day.year, day.month, 1, tzinfo=UTC)


def months_between(start: datetime, end: datetime) -> list[datetime]:
    """The months holding any minute of [start, end): m < end and next_month(m) > start."""
    start, end = _aware(start), _aware(end)
    months: list[datetime] = []
    if end <= start:
        return months
    m = month_start(start)
    while m < end:
        months.append(m)
        m = next_month(m)
    return months


def retention_cutoff(now: datetime, days: int) -> datetime:
    """Monday 00:00 UTC of the week holding `days` days before now: 1m bars before it are deleted
    from Postgres. Whole weeks only, so a week's higher bars can always be rebuilt from its 1m
    bars (and it is at or before the resampler's own cutoff)."""
    now = _aware(now)
    day = datetime(now.year, now.month, now.day, tzinfo=UTC) - timedelta(days=days)
    return bucket_start(day, Timeframe.W1)


def settled_before(now: datetime, after_days: int) -> datetime:
    """Months starting before this are complete and settled enough to archive."""
    return month_start(_aware(now) - timedelta(days=after_days))


def object_path(instrument_key: str, month: date, content_sha256: str) -> str:
    if not _KEY.fullmatch(instrument_key):
        raise ArchiveError(f"instrument key {instrument_key!r} cannot be used in a storage path")
    return (
        f"1m/{instrument_key}/{month.year:04d}/{month.year:04d}-{month.month:02d}"
        f".{content_sha256[:16]}.parquet"
    )


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def content_digest(frame: pl.DataFrame) -> str:
    """sha256 of the rows in canonical form (see the module docstring and the decisions log)."""
    rows = conform(frame)
    h = hashlib.sha256(DIGEST_TAG)
    h.update(rows["ts_open"].dt.epoch("us").to_numpy().astype("<i8").tobytes())
    for name in ("o", "h", "l", "c", "v"):
        # + 0.0 turns -0.0 into 0.0.
        h.update((rows[name].to_numpy().astype("<f8") + 0.0).tobytes())
    h.update(rows["is_spike"].cast(pl.UInt8).to_numpy().astype(np.uint8).tobytes())
    for symbol in rows["contract_symbol"].to_list():
        if symbol is None:
            h.update(_NO_CONTRACT)
        else:
            raw = symbol.encode("utf-8")
            h.update(len(raw).to_bytes(4, "little") + raw)
    h.update(rows.height.to_bytes(8, "little"))
    return h.hexdigest()


def encode_parquet(frame: pl.DataFrame) -> bytes:
    buf = io.BytesIO()
    conform(frame).write_parquet(buf, compression="zstd", statistics=True)
    return buf.getvalue()


def decode_parquet(data: bytes, month: date) -> pl.DataFrame:
    """The month's frame, or ArchiveCorrupt when the file is not a valid archive of that month."""
    try:
        frame = pl.read_parquet(io.BytesIO(data))
    except (PolarsError, OSError, ValueError) as exc:
        raise ArchiveCorrupt(f"not a readable Parquet file: {exc}") from exc
    if tuple(frame.columns) != CANDLE_COLUMNS:
        raise ArchiveCorrupt(f"columns {frame.columns} are not {list(CANDLE_COLUMNS)}")
    if frame.schema["ts_open"] != CANDLE_SCHEMA["ts_open"]:
        raise ArchiveCorrupt(f"ts_open is {frame.schema['ts_open']}, not a UTC microsecond time")
    try:
        frame = frame.cast(CANDLE_SCHEMA)  # type: ignore[arg-type]
    except PolarsError as exc:
        raise ArchiveCorrupt(f"column types do not fit: {exc}") from exc
    if frame.is_empty():
        return frame
    ts = frame["ts_open"]
    if not ts.is_sorted(descending=False) or ts.n_unique() != frame.height:
        raise ArchiveCorrupt("minutes are not sorted and unique")
    lo, hi = month_of(month), next_month(month_of(month))
    first, last = ts.min(), ts.max()
    if first < lo or last >= hi:  # type: ignore[operator]
        raise ArchiveCorrupt("a minute lies outside the month")
    return frame


def merge_month(archived: pl.DataFrame | None, live: pl.DataFrame) -> pl.DataFrame:
    """Postgres (live) wins; archived rows whose minute is no longer in Postgres are kept."""
    if archived is None or archived.is_empty():
        return conform(live)
    kept = archived.join(live.select("ts_open"), on="ts_open", how="anti")
    return conform(pl.concat([kept, conform(live)]))


def covers(archive: pl.DataFrame, rows: pl.DataFrame) -> bool:
    """True when every row of `rows` is in `archive` with all columns equal (floats exactly)."""
    if rows.is_empty():
        return True
    joined = rows.join(archive, on="ts_open", how="left", suffix="_a", nulls_equal=True)
    same = pl.all_horizontal(pl.col(c).eq_missing(pl.col(c + "_a")) for c in CANDLE_COLUMNS[1:])
    return bool(joined.select(same.all()).item())


@dataclass(frozen=True, slots=True)
class ArchivedMonth:
    instrument_id: int
    month: date
    object_path: str
    row_count: int
    first_ts: datetime
    last_ts: datetime
    byte_size: int
    file_sha256: str
    content_sha256: str
    verified_at: datetime
    deleted_before: datetime | None = None
