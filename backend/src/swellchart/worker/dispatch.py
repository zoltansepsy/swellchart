"""The bar-close dispatcher (spec: System architecture). Shared by the crypto feeds (#9) and the
CME feed (#10)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from psycopg_pool import ConnectionPool

from swellchart.data.resample import BarChanges
from swellchart.data.service import IngestResult
from swellchart.data.store import MarketReader
from swellchart.data.timeframes import DURATION, ORDER, Bucket, bucket_start
from swellchart.db import get_pool
from swellchart.domain import Timeframe
from swellchart.pipeline import BarClose, run_bar_close
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)

MAX_RETRIES = 3  # runs of one failing bar the catch-up queues again
_RETRY_DELAY = timedelta(seconds=60)


class WatermarkStore(Protocol):
    """The newest `as_of` the pipeline ran for, per instrument and timeframe."""

    def load(self) -> dict[tuple[int, Timeframe], datetime]: ...

    def save(self, instrument_id: int, tf: Timeframe, as_of: datetime, now: datetime) -> None:
        """Keeps the greater of the stored and the given `as_of`."""
        ...


class PostgresWatermarkStore:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def load(self) -> dict[tuple[int, Timeframe], datetime]:
        with self._pool().connection() as conn:
            rows = conn.execute(
                "select instrument_id, tf, as_of from dispatch_watermark"
            ).fetchall()
        return {(r[0], Timeframe(r[1])): r[2] for r in rows}

    def save(self, instrument_id: int, tf: Timeframe, as_of: datetime, now: datetime) -> None:
        with self._pool().connection() as conn:
            conn.execute(
                "insert into dispatch_watermark (instrument_id, tf, as_of, updated_at) "
                "values (%s, %s, %s, %s) on conflict (instrument_id, tf) do update set "
                "as_of = greatest(dispatch_watermark.as_of, excluded.as_of), "
                "updated_at = excluded.updated_at",
                [instrument_id, tf.value, as_of, now],
            )


@dataclass(slots=True)
class _Pending:
    bucket: Bucket
    ready_at: datetime


@dataclass(slots=True)
class _Lane:
    lock: threading.Lock
    # Per timeframe: the newest pending close, and the oldest pending revision of an older bucket.
    closes: dict[Timeframe, _Pending]
    revisions: dict[Timeframe, _Pending]


class BarCloseDispatcher:
    """Runs the analysis pipeline once for each closed bar, and again for a bar when it was
    revised (a late minute, a changed spike flag). Unchanged bars are never submitted.

    One lane per instrument; feeds submit what their ingest closed or revised, and a lane runs its
    instrument's bars in time order, lower timeframe first, after a settle delay so the other
    venue's same minute (and the spike recheck it triggers) is stored before analysis reads the
    bars. Closes of one timeframe that wait together collapse into the newest. A revision of an
    older bucket is never folded into a newer bar: it keeps its own run, with its own `as_of`,
    before the close (steps that work incrementally need to see it). Of several waiting revisions
    of one timeframe the oldest runs: a step rebuilds from there on.

    With a watermark store, the `as_of` of every successful run is persisted, and `catch_up`
    queues the newest closed bar of each timeframe that is newer than it (after a restart, or a
    failed run)."""

    def __init__(
        self,
        reader: MarketReader,
        *,
        settings: Callable[[], AnalysisSettings],
        run: Callable[[BarClose], object] = run_bar_close,
        settle: timedelta = timedelta(seconds=10),
        watermarks: WatermarkStore | None = None,
    ) -> None:
        self._reader = reader
        self._settings = settings
        self._run = run
        self._settle = settle
        self._watermarks = watermarks
        self._guard = threading.Lock()
        self._lanes: dict[str, _Lane] = {}
        self._marks: dict[tuple[int, Timeframe], datetime] | None = None
        self._failures: dict[tuple[str, Timeframe, datetime], int] = {}

    def add_lane(self, key: str) -> None:
        with self._guard:
            self._lanes.setdefault(key, _Lane(threading.Lock(), {}, {}))

    @property
    def lanes(self) -> frozenset[str]:
        with self._guard:
            return frozenset(self._lanes)

    def submit(
        self,
        key: str,
        closes: Iterable[tuple[Timeframe, Bucket]],
        now: datetime,
        *,
        revised: Iterable[tuple[Timeframe, Bucket]] = (),
        delay: timedelta | None = None,
    ) -> int:
        """Queue closed bars and revised bars; returns how many were queued."""
        ready_at = now + (self._settle if delay is None else delay)
        with self._guard:
            lane = self._lanes.get(key)
            if lane is None:
                log.debug("No dispatch lane for %s: bars dropped", key)
                return 0
            added = 0
            for tf, bucket in closes:
                added += self._add_close(key, lane, tf, bucket, ready_at)
            for tf, bucket in revised:
                added += self._add_revision(lane, tf, bucket, ready_at)
            return added

    @staticmethod
    def _add_close(key: str, lane: _Lane, tf: Timeframe, bucket: Bucket, ready_at: datetime) -> int:
        old = lane.closes.get(tf)
        if old is not None:
            if bucket.end <= old.bucket.end:
                return 0
            log.info(
                "%s close at %s for %s superseded by %s",
                tf.value,
                old.bucket.end.isoformat(),
                key,
                bucket.end.isoformat(),
            )
        lane.closes[tf] = _Pending(bucket, ready_at)
        revision = lane.revisions.get(tf)
        if revision is not None and revision.bucket.end >= bucket.end:
            del lane.revisions[tf]  # the close runs as of the same bucket
        return 1

    @staticmethod
    def _add_revision(lane: _Lane, tf: Timeframe, bucket: Bucket, ready_at: datetime) -> int:
        close = lane.closes.get(tf)
        if close is not None and bucket.end >= close.bucket.end:
            return 0  # the pending close runs as of this bucket or a newer one
        old = lane.revisions.get(tf)
        if old is not None and old.bucket.end <= bucket.end:
            return 0  # the oldest revision runs first
        lane.revisions[tf] = _Pending(bucket, ready_at)
        return 1

    def submit_result(self, result: IngestResult, now: datetime) -> int:
        """The closed and revised bars of one ingest, its instrument's and its rechecked peers'."""
        added = self._submit_changes(result.instrument, result.changes, now)
        for update in result.rechecked:
            added += self._submit_changes(update.instrument, update.changes, now)
        return added

    def _submit_changes(
        self, key: str, changes: Mapping[Timeframe, BarChanges], now: datetime
    ) -> int:
        closed = [(tf, b) for tf, c in changes.items() for b in c.closed]
        revised = [(tf, b) for tf, c in changes.items() for b in c.revised]
        if not closed and not revised:
            return 0
        return self.submit(key, closed, now, revised=revised)

    def pending(self, key: str) -> list[tuple[Timeframe, Bucket]]:
        with self._guard:
            lane = self._lanes.get(key)
            if lane is None:
                return []
            items = [
                (tf, p.bucket) for queue in (lane.closes, lane.revisions) for tf, p in queue.items()
            ]
        return sorted(items, key=lambda item: (item[1].end, ORDER.index(item[0])))

    # Catching up --------------------------------------------------------------------------

    def catch_up(self, key: str, now: datetime) -> int:
        """Queue the newest closed bar of each timeframe that is newer than the last successful
        run (all of them for a fresh watermark table); returns how many were queued."""
        if self._watermarks is None:
            return 0
        instrument = next((i for i in self._reader.instruments() if i.key == key), None)
        if instrument is None or not instrument.watched:
            return 0
        base = self._reader.latest_bar(instrument.id, Timeframe.M1)
        if base is None:
            return 0
        horizon = base.ts_open + DURATION[Timeframe.M1]
        marks = self._load_marks()
        queued = 0
        for tf in self._settings().data.timeframes:
            end = bucket_start(horizon, tf)
            start = end - DURATION[tf]
            have = self._reader.read_candles(instrument.id, tf, start=start, end=end, limit=1)
            if have.is_empty():
                continue
            mark = marks.get((instrument.id, tf))
            if mark is not None and mark >= end:
                continue
            if self._failures.get((key, tf, end), 0) >= MAX_RETRIES:
                continue
            queued += self.submit(key, [(tf, Bucket(start, end))], now, delay=_RETRY_DELAY)
        if queued:
            log.info("Catching up %d bar closes of %s after the last successful run", queued, key)
        return queued

    def catch_up_all(self, now: datetime) -> int:
        return sum(self.catch_up(key, now) for key in sorted(self.lanes))

    def _load_marks(self) -> dict[tuple[int, Timeframe], datetime]:
        if self._marks is None:
            self._marks = {} if self._watermarks is None else self._watermarks.load()
        return self._marks

    def _record(self, instrument_id: int, tf: Timeframe, as_of: datetime, now: datetime) -> None:
        if self._watermarks is None:
            return
        marks = self._load_marks()
        if marks.get((instrument_id, tf), as_of) <= as_of:
            marks[(instrument_id, tf)] = as_of
        try:
            self._watermarks.save(instrument_id, tf, as_of, now)
        except Exception:
            log.exception("Could not save the dispatch watermark of %s %s", instrument_id, tf.value)

    # Running ------------------------------------------------------------------------------

    def run_due(self, key: str, now: datetime) -> list[BarClose]:
        """Run the lane's bars whose settle delay has passed; returns the runs made."""
        with self._guard:
            lane = self._lanes.get(key)
        if lane is None or not lane.lock.acquire(blocking=False):
            return []  # a lane never runs twice at once
        try:
            with self._guard:
                due = [
                    (tf, p.bucket, queue)
                    for queue in (lane.revisions, lane.closes)
                    for tf, p in queue.items()
                    if p.ready_at <= now
                ]
                for tf, _, queue in due:
                    del queue[tf]
            if not due:
                return []
            try:
                settings = self._settings()
                instrument = next((i for i in self._reader.instruments() if i.key == key), None)
            except Exception:
                log.exception("Could not load settings or instruments: %d bars kept", len(due))
                self._requeue(key, lane, due, now)
                return []
            if instrument is None or not instrument.watched:
                log.debug("%s is unknown or not watched: %d bars dropped", key, len(due))
                return []
            ran: list[BarClose] = []
            failed = False
            for tf, bucket, _ in sorted(due, key=lambda item: (item[1].end, ORDER.index(item[0]))):
                if tf not in settings.data.timeframes:
                    continue
                bar = BarClose(key, tf, bucket.end, settings)
                try:
                    self._run(bar)
                except Exception:
                    log.exception("Pipeline failed for %s %s as of %s", key, tf.value, bucket.end)
                    fail_key = (key, tf, bucket.end)
                    self._failures[fail_key] = self._failures.get(fail_key, 0) + 1
                    failed = True
                    continue
                self._record(instrument.id, tf, bucket.end, now)
                ran.append(bar)
            if failed:
                try:
                    self.catch_up(key, now)
                except Exception:
                    log.exception("Could not queue the failed bars of %s again", key)
            return ran
        finally:
            lane.lock.release()

    def _requeue(
        self,
        key: str,
        lane: _Lane,
        due: list[tuple[Timeframe, Bucket, dict[Timeframe, _Pending]]],
        now: datetime,
    ) -> None:
        with self._guard:
            for tf, bucket, queue in due:
                if queue is lane.closes:
                    self._add_close(key, lane, tf, bucket, now + _RETRY_DELAY)
                else:
                    self._add_revision(lane, tf, bucket, now + _RETRY_DELAY)
