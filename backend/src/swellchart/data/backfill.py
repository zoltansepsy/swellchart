"""The resumable bars backfill (spec: Data layer › Sources). Crypto uses it through
`swellchart-data backfill`; the CME backfill (#10) reuses it with its own `ChunkFetch`.

Each step stores one chunk without resampling, re-fetches missing minutes once, rebuilds the
higher bars of the chunk (and of any peer whose spike flags changed) and only then records
progress, so higher bars are complete up to `done_until` and a resume is safe. Every write is an
upsert: a step repeated after a crash adds no duplicates.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import polars as pl
from psycopg_pool import ConnectionPool

from swellchart.data.frame import Instrument
from swellchart.data.service import CandleService, Refetch
from swellchart.data.timeframes import bucket_start
from swellchart.db import exact_connection, get_pool
from swellchart.domain import Timeframe

log = logging.getLogger(__name__)

_MINUTE = timedelta(minutes=1)


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Progress:
    instrument_id: int
    tf: Timeframe
    start_at: datetime
    done_until: datetime
    updated_at: datetime


class ProgressStore(Protocol):
    def progress(self, instrument_id: int, tf: Timeframe) -> Progress | None: ...

    def save_progress(
        self,
        instrument_id: int,
        tf: Timeframe,
        start_at: datetime,
        done_until: datetime,
        now: datetime,
    ) -> None:
        """Upsert on (instrument_id, tf)."""
        ...

    def all_progress(self) -> list[Progress]: ...


class PostgresProgressStore:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def progress(self, instrument_id: int, tf: Timeframe) -> Progress | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select start_at, done_until, updated_at from backfill_progress "
                "where instrument_id = %s and tf = %s",
                [instrument_id, tf.value],
            ).fetchone()
        return None if row is None else Progress(instrument_id, tf, row[0], row[1], row[2])

    def save_progress(
        self,
        instrument_id: int,
        tf: Timeframe,
        start_at: datetime,
        done_until: datetime,
        now: datetime,
    ) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into backfill_progress (instrument_id, tf, start_at, done_until, "
                "updated_at) values (%s, %s, %s, %s, %s) "
                "on conflict (instrument_id, tf) do update set start_at = excluded.start_at, "
                "done_until = excluded.done_until, updated_at = excluded.updated_at",
                [instrument_id, tf.value, start_at, done_until, now],
            )

    def all_progress(self) -> list[Progress]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select instrument_id, tf, start_at, done_until, updated_at "
                "from backfill_progress order by instrument_id, tf"
            ).fetchall()
        return [Progress(r[0], Timeframe(r[1]), r[2], r[3], r[4]) for r in rows]


def resume_point(row: Progress | None, start: datetime, *, restart: bool) -> datetime:
    """Where a run starting at `start` continues."""
    if restart or row is None:
        return start
    if row.start_at <= start < row.done_until:
        return row.done_until
    return start


def merged_progress(
    row: Progress | None, run_start: datetime, done: datetime
) -> tuple[datetime, datetime] | None:
    """The progress to store after a step that completed [run_start, done); None keeps the row.
    Progress never shrinks."""
    if row is None:
        return (run_start, done)
    if run_start <= row.done_until and done >= row.start_at:
        return (min(run_start, row.start_at), max(done, row.done_until))
    if run_start < row.start_at:
        return (run_start, done)
    return None


# Closed bars, start <= ts_open < end.
ChunkFetch = Callable[[datetime, datetime], pl.DataFrame]


@dataclass(frozen=True, slots=True)
class ChunkReport:
    start: datetime
    end: datetime
    stored: int
    rejected: int
    spikes: int
    holes: int
    rebuilt_peers: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BackfillReport:
    instrument: str
    tf: Timeframe
    start: datetime
    end: datetime
    resumed_at: datetime | None
    chunks: tuple[ChunkReport, ...]

    @property
    def stored(self) -> int:
        return sum(c.stored for c in self.chunks)


class BarBackfill:
    def __init__(
        self,
        service: CandleService,
        progress: ProgressStore,
        instruments: Sequence[Instrument],
        *,
        clock: Callable[[], datetime] = utcnow,
        guard: Callable[[Instrument], AbstractContextManager[object]] | None = None,
    ) -> None:
        self._service = service
        self._progress = progress
        self._by_key = {i.key: i for i in instruments}
        self._clock = clock
        # Held around each step (ingest, hole repair, rebuilds): the 1m archive's retention delete
        # skips an instrument while it is held (swellchart.data.archive_store.hold_backfill_locks).
        self._guard = guard or (lambda instrument: nullcontext())

    def run(
        self,
        instrument: Instrument,
        tf: Timeframe,
        fetch: ChunkFetch,
        *,
        start: datetime,
        end: datetime | None = None,
        chunk: timedelta,
        restart: bool = False,
        refetch: Refetch | None = None,
    ) -> BackfillReport:
        now = self._clock()
        end = min(end or now, bucket_start(now, tf))
        row = self._progress.progress(instrument.id, tf)
        lo = resume_point(row, start, restart=restart)
        first = lo
        resumed = lo if lo > start else None
        if resumed is not None:
            log.info("%s %s: resuming at %s", instrument.key, tf.value, lo.isoformat())
        if lo >= end:
            log.info("%s %s: up to date until %s", instrument.key, tf.value, end.isoformat())
            return BackfillReport(instrument.key, tf, start, end, resumed, ())
        began = now
        chunks: list[ChunkReport] = []
        while lo < end:
            hi = min(bucket_start(lo, Timeframe.W1) + chunk, end)
            report, row = self._step(instrument, tf, fetch, lo, hi, start, row, refetch, now)
            chunks.append(report)
            lo = hi
            share = (lo - first) / (end - first)
            elapsed = self._clock() - began
            left = elapsed * (1 / share - 1) if share > 0 else timedelta(0)
            log.info(
                "%s %s %s → %s: %d stored, %d rejected, %d spikes, %d holes; %.1f%% done, "
                "about %s left",
                instrument.key,
                tf.value,
                report.start.date(),
                report.end.date(),
                report.stored,
                report.rejected,
                report.spikes,
                report.holes,
                100 * share,
                timedelta(seconds=int(left.total_seconds())),
            )
        done = BackfillReport(instrument.key, tf, start, end, resumed, tuple(chunks))
        log.info(
            "%s %s: done, %d bars stored in %d steps",
            instrument.key,
            tf.value,
            done.stored,
            len(chunks),
        )
        return done

    def _step(
        self,
        instrument: Instrument,
        tf: Timeframe,
        fetch: ChunkFetch,
        lo: datetime,
        hi: datetime,
        run_start: datetime,
        row: Progress | None,
        refetch: Refetch | None,
        now: datetime,
    ) -> tuple[ChunkReport, Progress | None]:
        with self._guard(instrument):
            return self._locked_step(instrument, tf, fetch, lo, hi, run_start, row, refetch, now)

    def _locked_step(
        self,
        instrument: Instrument,
        tf: Timeframe,
        fetch: ChunkFetch,
        lo: datetime,
        hi: datetime,
        run_start: datetime,
        row: Progress | None,
        refetch: Refetch | None,
        now: datetime,
    ) -> tuple[ChunkReport, Progress | None]:
        bars = fetch(lo, hi)
        stored = rejected = spikes = 0
        peers: dict[str, list[datetime]] = {}
        if not bars.is_empty():
            result = self._service.ingest(instrument, bars, tf=tf, now=now, resample=False)
            stored, rejected, spikes = result.stored, len(result.rejected), len(result.spikes)
            for update in result.rechecked:
                peers.setdefault(update.instrument, []).extend(update.minutes)
        holes = 0
        if refetch is not None and tf is Timeframe.M1:
            repaired = self._service.repair_holes(instrument, lo, hi, refetch, now=now)
            holes = len(repaired.holes)
            for ingest in repaired.ingests:
                stored += ingest.stored
                for update in ingest.rechecked:
                    peers.setdefault(update.instrument, []).extend(update.minutes)
        self._service.rebuild(instrument, lo, hi, tf=tf)
        rebuilt: list[str] = []
        for key, minutes in sorted(peers.items()):
            peer = self._by_key.get(key)
            if peer is None:
                continue
            self._service.rebuild(peer, min(minutes), max(minutes) + _MINUTE)
            rebuilt.append(key)
        merged = merged_progress(row, run_start, hi)
        if merged is not None:
            # The time of this step, not of the run's start: the archive's retention delete reads it
            # as a sign that the backfill is still going.
            stepped = self._clock()
            self._progress.save_progress(instrument.id, tf, merged[0], merged[1], stepped)
            row = Progress(instrument.id, tf, merged[0], merged[1], stepped)
        return ChunkReport(lo, hi, stored, rejected, spikes, holes, tuple(rebuilt)), row
