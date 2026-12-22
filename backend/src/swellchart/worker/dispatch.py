"""The bar-close dispatcher (spec: System architecture). Shared by the crypto feeds (#9) and the
CME feed (#10)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from psycopg_pool import ConnectionPool

from swellchart.data.resample import BarChanges
from swellchart.data.service import IngestResult
from swellchart.data.store import MarketReader
from swellchart.data.timeframes import DURATION, ORDER, Bucket, bucket_start
from swellchart.db import exact_connection, get_pool
from swellchart.domain import Timeframe
from swellchart.pipeline import BarClose, run_bar_close
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)

_RETRY_DELAY = timedelta(seconds=60)  # a caught-up bar waits this long, like a settle delay
# Waits before a failed bar is tried again; the last one repeats.
BACKOFF = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15), timedelta(minutes=60))


class WatermarkStore(Protocol):
    """What the pipeline last ran for, per instrument and timeframe: the newest `as_of`, and the
    oldest revision still waiting to run."""

    def load(self) -> dict[tuple[int, Timeframe], datetime]: ...

    def save(self, instrument_id: int, tf: Timeframe, as_of: datetime, now: datetime) -> None:
        """Keeps the greater of the stored and the given `as_of`."""
        ...

    def load_revisions(self) -> dict[tuple[int, Timeframe], datetime]: ...

    def save_revision(
        self, instrument_id: int, tf: Timeframe, revised_from: datetime, now: datetime
    ) -> None:
        """Sets the `as_of` of the oldest pending revision; an older stored value is kept."""
        ...

    def clear_revision(
        self, instrument_id: int, tf: Timeframe, ran: datetime, now: datetime
    ) -> None:
        """Clears the pending revision only if it is the one that ran (`revised_from == ran`)."""
        ...


class PostgresWatermarkStore:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def load(self) -> dict[tuple[int, Timeframe], datetime]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select instrument_id, tf, as_of from dispatch_watermark where as_of is not null"
            ).fetchall()
        return {(r[0], Timeframe(r[1])): r[2] for r in rows}

    def save(self, instrument_id: int, tf: Timeframe, as_of: datetime, now: datetime) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into dispatch_watermark (instrument_id, tf, as_of, updated_at) "
                "values (%s, %s, %s, %s) on conflict (instrument_id, tf) do update set "
                "as_of = greatest(dispatch_watermark.as_of, excluded.as_of), "
                "updated_at = excluded.updated_at",
                [instrument_id, tf.value, as_of, now],
            )

    def load_revisions(self) -> dict[tuple[int, Timeframe], datetime]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select instrument_id, tf, revised_from from dispatch_watermark "
                "where revised_from is not null"
            ).fetchall()
        return {(r[0], Timeframe(r[1])): r[2] for r in rows}

    def save_revision(
        self, instrument_id: int, tf: Timeframe, revised_from: datetime, now: datetime
    ) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into dispatch_watermark (instrument_id, tf, revised_from, updated_at) "
                "values (%s, %s, %s, %s) on conflict (instrument_id, tf) do update set "
                "revised_from = least(coalesce(dispatch_watermark.revised_from, "
                "excluded.revised_from), excluded.revised_from), updated_at = excluded.updated_at",
                [instrument_id, tf.value, revised_from, now],
            )

    def clear_revision(
        self, instrument_id: int, tf: Timeframe, ran: datetime, now: datetime
    ) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "update dispatch_watermark set revised_from = null, updated_at = %s "
                "where instrument_id = %s and tf = %s and revised_from = %s",
                [now, instrument_id, tf.value, ran],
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
    # Bars taken off the queue and not finished: a catch-up must not queue them again.
    running: set[tuple[Timeframe, datetime]] = field(default_factory=set)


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
        # A bar whose run failed: (failures so far, not before, backoff already reset by a success).
        # Never given up.
        self._failures: dict[tuple[str, Timeframe, datetime], tuple[int, datetime, bool]] = {}
        self._revs: dict[tuple[int, Timeframe], datetime] | None = None
        self._ids: dict[str, int] = {}
        # The `as_of` of the last successful run per timeframe (not persisted).
        self._last: dict[tuple[int, Timeframe], datetime] = {}

    def add_lane(self, key: str) -> None:
        with self._guard:
            self._lanes.setdefault(key, _Lane(threading.Lock(), {}, {}, set()))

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
        persist: bool = True,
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
            queued_revisions = []
            for tf, bucket in revised:
                if self._add_revision(lane, tf, bucket, ready_at, self._older_persisted(key, tf)):
                    added += 1
                    queued_revisions.append(tf)
            pending = {tf: lane.revisions[tf].bucket.end for tf in set(queued_revisions)}
        if persist:
            for tf, end in pending.items():
                self._persist_revision(key, tf, end, now)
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

    def _older_persisted(self, key: str, tf: Timeframe) -> datetime | None:
        """The pending revision remembered for a restart, if any (it may be waiting out a backoff
        and so be in no queue)."""
        instrument_id = self._ids.get(key)
        if instrument_id is None or self._revs is None:
            return None
        return self._revs.get((instrument_id, tf))

    @staticmethod
    def _add_revision(
        lane: _Lane,
        tf: Timeframe,
        bucket: Bucket,
        ready_at: datetime,
        persisted: datetime | None = None,
    ) -> int:
        if persisted is not None and persisted < bucket.end and (tf, persisted) not in lane.running:
            return 0  # an older revision is still pending: it runs first, and covers this one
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
        """Queue what the pipeline has not run for: the newest closed bar of each timeframe that
        is newer than the last successful run (all of them for a fresh watermark table), and the
        oldest revision that never ran. Bars that failed wait out their backoff. Returns how many
        were queued."""
        if self._watermarks is None:
            return 0
        instrument = next((i for i in self._reader.instruments() if i.key == key), None)
        if instrument is None or not instrument.watched:
            return 0
        self._ids[key] = instrument.id
        base = self._reader.latest_bar(instrument.id, Timeframe.M1)
        if base is None:
            return 0
        horizon = base.ts_open + DURATION[Timeframe.M1]
        marks, revs = self._load_marks(), self._load_revs()
        queued = 0
        for tf in self._settings().data.timeframes:
            end = bucket_start(horizon, tf)
            start = end - DURATION[tf]
            have = self._reader.read_candles(instrument.id, tf, start=start, end=end, limit=1)
            mark = marks.get((instrument.id, tf))
            if not have.is_empty() and (mark is None or mark < end):
                queued += self._catch_up_bar(key, tf, Bucket(start, end), now, revised=False)
            last = self._last.get((instrument.id, tf))
            if mark is not None and last is not None and last < mark and mark >= end:
                # The lane's last run was an older bar (a revision, or the re-run of the newest
                # bar failed): run the newest bar again.
                queued += self._catch_up_bar(
                    key, tf, Bucket(mark - DURATION[tf], mark), now, revised=False
                )
            rev = revs.get((instrument.id, tf))
            if rev is not None:
                queued += self._catch_up_bar(
                    key, tf, Bucket(rev - DURATION[tf], rev), now, revised=True
                )
        if queued:
            log.info("Catching up %d bar runs of %s after the last successful run", queued, key)
        return queued

    def _catch_up_bar(
        self, key: str, tf: Timeframe, bucket: Bucket, now: datetime, *, revised: bool
    ) -> int:
        with self._guard:
            lane = self._lanes.get(key)
            if lane is not None and (tf, bucket.end) in lane.running:
                return 0  # being run right now
        failure = self._failures.get((key, tf, bucket.end))
        if failure is not None and now < failure[1]:
            return 0  # waiting out its backoff
        delay = timedelta(0) if failure is not None else _RETRY_DELAY
        if revised:
            return self.submit(key, [], now, revised=[(tf, bucket)], delay=delay, persist=False)
        return self.submit(key, [(tf, bucket)], now, delay=delay)

    def catch_up_all(self, now: datetime) -> int:
        """`catch_up` for every lane; a lane that fails is logged and the others go on."""
        queued = 0
        for key in sorted(self.lanes):
            try:
                queued += self.catch_up(key, now)
            except Exception:
                log.exception("Could not catch up the bar closes of %s", key)
        return queued

    def _load_marks(self) -> dict[tuple[int, Timeframe], datetime]:
        if self._marks is None:
            self._marks = {} if self._watermarks is None else self._watermarks.load()
        return self._marks

    def _load_revs(self) -> dict[tuple[int, Timeframe], datetime]:
        if self._revs is None:
            self._revs = {} if self._watermarks is None else self._watermarks.load_revisions()
        return self._revs

    def _instrument_id(self, key: str) -> int | None:
        instrument_id = self._ids.get(key)
        if instrument_id is None:
            found = next((i for i in self._reader.instruments() if i.key == key), None)
            if found is None:
                return None
            instrument_id = self._ids[key] = found.id
        return instrument_id

    def _persist_revision(
        self, key: str, tf: Timeframe, revised_from: datetime, now: datetime
    ) -> None:
        """Remember the oldest revision that has not run, for a restart (an older one is kept)."""
        if self._watermarks is None:
            return
        try:
            instrument_id = self._instrument_id(key)
            if instrument_id is None:
                return
            revs = self._load_revs()
            old = revs.get((instrument_id, tf))
            revs[(instrument_id, tf)] = revised_from if old is None else min(old, revised_from)
            self._watermarks.save_revision(instrument_id, tf, revised_from, now)
        except Exception:
            log.exception("Could not save the pending revision of %s %s", key, tf.value)

    def _clear_revision(self, key: str, tf: Timeframe, ran: datetime, now: datetime) -> None:
        """Forget the pending revision, but only if it is the one that just ran."""
        if self._watermarks is None:
            return
        try:
            instrument_id = self._instrument_id(key)
            if instrument_id is None:
                return
            revs = self._load_revs()
            if revs.get((instrument_id, tf)) == ran:
                del revs[(instrument_id, tf)]
            self._watermarks.clear_revision(instrument_id, tf, ran, now)
        except Exception:
            log.exception("Could not clear the pending revision of %s %s", key, tf.value)

    def _record(self, instrument_id: int, tf: Timeframe, as_of: datetime, now: datetime) -> None:
        marks = self._load_marks() if self._watermarks is not None else self._memory_marks()
        if marks.get((instrument_id, tf), as_of) <= as_of:
            marks[(instrument_id, tf)] = as_of
        if self._watermarks is None:
            return
        try:
            self._watermarks.save(instrument_id, tf, as_of, now)
        except Exception:
            log.exception("Could not save the dispatch watermark of %s %s", instrument_id, tf.value)

    def _memory_marks(self) -> dict[tuple[int, Timeframe], datetime]:
        if self._marks is None:
            self._marks = {}
        return self._marks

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
                for tf, bucket, queue in due:
                    del queue[tf]
                    lane.running.add((tf, bucket.end))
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
                self._finish(lane, due)
                return []
            self._ids[key] = instrument.id
            ran: list[BarClose] = []
            try:
                for tf, bucket, queue in sorted(
                    due, key=lambda item: (item[1].end, ORDER.index(item[0]))
                ):
                    if tf in settings.data.timeframes:
                        revised = queue is lane.revisions
                        self._run_one(
                            lane, key, instrument.id, settings, tf, bucket, revised, now, ran
                        )
            finally:
                self._finish(lane, due)
            self._end_at_newest(key, lane, instrument.id, {tf for tf, _, _ in due}, now)
            return ran
        finally:
            lane.lock.release()

    @staticmethod
    def _finish(
        lane: _Lane, due: list[tuple[Timeframe, Bucket, dict[Timeframe, _Pending]]]
    ) -> None:
        for tf, bucket, _ in due:
            lane.running.discard((tf, bucket.end))

    def _run_one(
        self,
        lane: _Lane,
        key: str,
        instrument_id: int,
        settings: AnalysisSettings,
        tf: Timeframe,
        bucket: Bucket,
        revised: bool,
        now: datetime,
        ran: list[BarClose],
    ) -> None:
        bar = BarClose(key, tf, bucket.end, settings)
        try:
            self._run(bar)
        except Exception:
            log.exception("Pipeline failed for %s %s as of %s", key, tf.value, bucket.end)
            self._failed(key, tf, bucket, revised, now)
            return
        self._record(instrument_id, tf, bucket.end, now)
        self._last[(instrument_id, tf)] = bucket.end
        self._succeeded(key, tf, bucket.end, now)
        if revised or self._load_revs().get((instrument_id, tf)) == bucket.end:
            self._clear_revision(key, tf, bucket.end, now)
            with self._guard:
                waiting = lane.revisions.get(tf)
            if waiting is not None:
                # A newer revision queued during this run: the cleared column forgot it.
                self._persist_revision(key, tf, waiting.bucket.end, now)
        ran.append(bar)

    def _succeeded(self, key: str, tf: Timeframe, as_of: datetime, now: datetime) -> None:
        """The database is evidently back: the lane's other failed bars need not wait out their
        backoff. Failures of this timeframe's older bars are obsolete."""
        for fail_key in list(self._failures):
            fkey, ftf, fend = fail_key
            if fkey != key:
                continue
            if ftf is tf and fend < as_of:
                del self._failures[fail_key]
            elif fail_key != (key, tf, as_of):
                count, _, reset = self._failures[fail_key]
                if not reset:  # once: a bar that keeps failing keeps its backoff
                    self._failures[fail_key] = (count, now, True)
        self._failures.pop((key, tf, as_of), None)

    def _failed(
        self, key: str, tf: Timeframe, bucket: Bucket, revised: bool, now: datetime
    ) -> None:
        """Remember the failure: the scheduled catch-up queues the bar again after a backoff,
        for as long as it is still the newest bar that did not run."""
        fail_key = (key, tf, bucket.end)
        count, _, reset = self._failures.get(fail_key, (0, now, False))
        count += 1
        self._failures[fail_key] = (count, now + BACKOFF[min(count, len(BACKOFF)) - 1], reset)
        if revised:
            self._persist_revision(key, tf, bucket.end, now)

    def _end_at_newest(
        self, key: str, lane: _Lane, instrument_id: int, tfs: set[Timeframe], now: datetime
    ) -> None:
        """After a batch: a timeframe whose last run was an older bar than its newest (a revision
        ran last) runs the newest bar again, so a burst of runs ends at the newest `as_of`."""
        marks = self._load_marks()
        for tf in sorted(tfs, key=ORDER.index):
            newest, last = marks.get((instrument_id, tf)), self._last.get((instrument_id, tf))
            if newest is None or last is None or last >= newest:
                continue
            with self._guard:
                pending = lane.closes.get(tf)
                if pending is not None and pending.bucket.end >= newest:
                    continue
            if (key, tf, newest) in self._failures:
                continue  # a failed re-run waits for the catch-up and its backoff
            self.submit(key, [(tf, Bucket(newest - DURATION[tf], newest))], now, delay=timedelta(0))

    def _requeue(
        self,
        key: str,
        lane: _Lane,
        due: list[tuple[Timeframe, Bucket, dict[Timeframe, _Pending]]],
        now: datetime,
    ) -> None:
        with self._guard:
            for tf, bucket, queue in due:
                lane.running.discard((tf, bucket.end))
                if queue is lane.closes:
                    self._add_close(key, lane, tf, bucket, now + _RETRY_DELAY)
                else:
                    self._add_revision(lane, tf, bucket, now + _RETRY_DELAY)
