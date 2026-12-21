"""The bar-close dispatcher (spec: System architecture). Shared by the crypto feeds (#9) and the
CME feed (#10)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from swellchart.data.resample import BarChanges
from swellchart.data.service import IngestResult
from swellchart.data.store import MarketReader
from swellchart.data.timeframes import ORDER, Bucket
from swellchart.domain import Timeframe
from swellchart.pipeline import BarClose, run_bar_close
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)


@dataclass(slots=True)
class _Pending:
    bucket: Bucket
    ready_at: datetime
    revised: bool  # False: the bar closed; True: an already dispatched bar changed


class BarCloseDispatcher:
    """Runs the analysis pipeline once for each closed bar, and again for a bar only when it was
    revised (a late minute, a changed spike flag). Unchanged bars are never submitted.

    One lane per instrument; feeds submit what their ingest closed or revised, and a lane runs its
    instrument's bars in time order, lower timeframe first, after a settle delay so the other
    venue's same minute (and the spike recheck it triggers) is stored before analysis reads the
    bars. Bars of one timeframe that wait together collapse into the newest: its run reads every
    bar up to its end, including the older ones."""

    def __init__(
        self,
        reader: MarketReader,
        *,
        settings: Callable[[], AnalysisSettings],
        run: Callable[[BarClose], object] = run_bar_close,
        settle: timedelta = timedelta(seconds=10),
    ) -> None:
        self._reader = reader
        self._settings = settings
        self._run = run
        self._settle = settle
        self._guard = threading.Lock()
        self._queues: dict[str, dict[Timeframe, _Pending]] = {}
        self._lane_locks: dict[str, threading.Lock] = {}

    def add_lane(self, key: str) -> None:
        with self._guard:
            self._queues.setdefault(key, {})
            self._lane_locks.setdefault(key, threading.Lock())

    @property
    def lanes(self) -> frozenset[str]:
        with self._guard:
            return frozenset(self._queues)

    def submit(
        self,
        key: str,
        closes: Iterable[tuple[Timeframe, Bucket]],
        now: datetime,
        *,
        revised: Iterable[tuple[Timeframe, Bucket]] = (),
    ) -> int:
        """Queue closed bars and revised bars; returns how many were queued."""
        with self._guard:
            queue = self._queues.get(key)
            if queue is None:
                log.debug("No dispatch lane for %s: bars dropped", key)
                return 0
            added = 0
            for is_revision, items in ((False, closes), (True, revised)):
                for tf, bucket in items:
                    added += self._add(key, queue, tf, bucket, is_revision, now)
            return added

    def _add(
        self,
        key: str,
        queue: dict[Timeframe, _Pending],
        tf: Timeframe,
        bucket: Bucket,
        revised: bool,
        now: datetime,
    ) -> int:
        old = queue.get(tf)
        if old is None:
            queue[tf] = _Pending(bucket, now + self._settle, revised)
            return 1
        if bucket.end < old.bucket.end:
            return 0  # the newer bar's run reads this one too
        if bucket.end == old.bucket.end:
            if old.revised and not revised:
                old.revised = False
                return 1
            return 0
        log.info(
            "%s %s at %s for %s superseded by %s",
            tf.value,
            "revision" if old.revised else "close",
            old.bucket.end.isoformat(),
            key,
            bucket.end.isoformat(),
        )
        queue[tf] = _Pending(bucket, now + self._settle, revised)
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
            queue = self._queues.get(key, {})
            return sorted(
                ((tf, p.bucket) for tf, p in queue.items()),
                key=lambda item: (item[1].end, ORDER.index(item[0])),
            )

    def run_due(self, key: str, now: datetime) -> list[BarClose]:
        """Run the lane's bars whose settle delay has passed; returns the runs made."""
        with self._guard:
            lane_lock = self._lane_locks.get(key)
        if lane_lock is None or not lane_lock.acquire(blocking=False):
            return []  # a lane never runs twice at once
        try:
            with self._guard:
                queue = self._queues[key]
                due = [(tf, p.bucket) for tf, p in queue.items() if p.ready_at <= now]
                for tf, _ in due:
                    del queue[tf]
            if not due:
                return []
            settings = self._settings()
            instrument = next((i for i in self._reader.instruments() if i.key == key), None)
            if instrument is None or not instrument.watched:
                log.debug("%s is unknown or not watched: %d bars dropped", key, len(due))
                return []
            ran: list[BarClose] = []
            for tf, bucket in sorted(due, key=lambda item: (item[1].end, ORDER.index(item[0]))):
                if tf not in settings.data.timeframes:
                    continue
                bar = BarClose(key, tf, bucket.end, settings)
                try:
                    self._run(bar)
                except Exception:
                    log.exception("Pipeline failed for %s %s as of %s", key, tf.value, bucket.end)
                    continue
                ran.append(bar)
            return ran
        finally:
            lane_lock.release()
