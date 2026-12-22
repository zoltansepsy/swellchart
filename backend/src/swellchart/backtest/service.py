"""The backtest service: claims queued runs and replays each in yearly chunks, several at once in
child processes (spec: Walk-forward replay; Deployment).

The parent only queues, watches and reports; each chunk runs in a fresh process with its own
connections, so its memory goes back to the system when it ends.

A lost connection never fails a run: a heartbeat or a progress write that fails is logged and the
run goes on, and when the pool or a result write fails for infrastructure reasons the run is left
`running`, so stale recovery resumes it at its unfinished years. A cancelled run stops at its
workers' next checkpoint, and so does one another service has claimed since (its heartbeat went
stale): the old runner leaves it untouched.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import signal
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from concurrent.futures import (
    FIRST_COMPLETED,
    BrokenExecutor,
    Executor,
    Future,
    ProcessPoolExecutor,
    wait,
)
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any
from uuid import UUID

import psycopg
from psycopg_pool import PoolTimeout

from swellchart import ENGINE_VERSION
from swellchart.backtest.chunks import plan_chunks
from swellchart.backtest.coverage import CoverageReader, PostgresCoverageReader, series_coverage
from swellchart.backtest.metrics import build_report
from swellchart.backtest.model import ChunkJob, ChunkOutput, ChunkSpec, RunRow
from swellchart.backtest.replay import MemoryGuard, run_chunk
from swellchart.backtest.sources import ReplaySources
from swellchart.backtest.store import BacktestStore, PostgresBacktestStore
from swellchart.calibration.features import FEATURES_BUCKET, FeatureFiles
from swellchart.data.storage import ObjectNotFound, StorageError, supabase_storage_from_env
from swellchart.domain import BacktestStatus, ChunkStatus
from swellchart.env import get_env
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)

STALE_AFTER = timedelta(minutes=10)
MAX_ATTEMPTS = 3
HEARTBEAT = 10.0  # seconds between heartbeats, and looks for a cancellation, while chunks run
CHECK_CANCELLED = 10.0  # seconds between a worker's looks for a cancellation

# Set before the children start, so they have them from their first import: one Polars thread per
# process (the chunks are the parallelism), and the same hashing in every replay.
_CHILD_ENV = {"POLARS_MAX_THREADS": "1", "PYTHONHASHSEED": "0"}


class InfrastructureError(RuntimeError):
    """A worker lost the database or the storage. Raised by the child in the original's place."""


class RunStopped(Exception):  # noqa: N818
    """The run is no longer running (cancelled): the worker stops."""


_INFRASTRUCTURE = (
    InfrastructureError,
    BrokenExecutor,  # a child was killed
    psycopg.OperationalError,
    psycopg.InterfaceError,
    psycopg.errors.IdleInTransactionSessionTimeout,  # the runner froze mid-write
    PoolTimeout,
    ConnectionError,
    TimeoutError,
    StorageError,
)


def is_infrastructure(exc: BaseException | None) -> bool:
    """Whether the failure, or what caused it, is the machinery's and not the run's."""
    while exc is not None:
        if isinstance(exc, _INFRASTRUCTURE) and not isinstance(exc, ObjectNotFound):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def _quietly(what: str, write: Callable[[], object]) -> None:
    """A write whose loss costs nothing but a stale figure: log its failure and go on."""
    try:
        write()
    except Exception:
        log.warning("could not %s", what, exc_info=True)


def cancel_check(
    store: BacktestStore,
    user_id: UUID,
    run_id: int,
    attempt: int,
    *,
    every: float = CHECK_CANCELLED,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[], None]:
    """A replay checkpoint that raises `RunStopped` once the run is no longer running for this
    attempt."""
    looked = clock()

    def check() -> None:
        nonlocal looked
        if clock() - looked < every:
            return
        looked = clock()
        try:
            status = store.status(user_id, run_id, attempt)
        except Exception:
            log.warning("could not read the run's status", exc_info=True)
            return
        if status is not BacktestStatus.RUNNING:
            raise RunStopped(f"run {run_id} is {status}")

    return check


def chunk_jobs(run: RunRow, chunks: Sequence[ChunkSpec], max_rss_mb: int) -> list[ChunkJob]:
    return [
        ChunkJob(
            run.id,
            run.user_id,
            run.attempts,
            chunk,
            run.instrument,
            run.plan_instrument,
            run.analysis_settings,
            run.user_settings,
            max_rss_mb,
            features=bool(run.request.get("features", False)),
        )
        for chunk in chunks
    ]


def _exit_with_parent() -> None:
    """A killed parent cannot stop its children: each watches for that itself, or a busy one would
    replay on for hours and an idle one would never leave."""
    parent = multiprocessing.parent_process()
    if parent is None:
        return

    def watch() -> None:
        parent.join()
        os._exit(1)

    threading.Thread(target=watch, daemon=True).start()


def terminate_children_on_sigterm() -> None:
    """A stopped service takes its workers with it; the run is left for stale recovery."""

    def stop(signum: int, frame: object) -> None:
        for child in multiprocessing.active_children():
            child.terminate()
        os._exit(128 + signum)  # not through the pool's shutdown, which waits for the years

    signal.signal(signal.SIGTERM, stop)


def child_init() -> None:
    _exit_with_parent()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def feature_files(store: BacktestStore) -> FeatureFiles:
    """The scoring data in Supabase Storage."""
    return FeatureFiles(supabase_storage_from_env(get_env(), FEATURES_BUCKET), store)


def run_chunk_job(job: ChunkJob) -> dict[str, Any]:
    """One chunk in a child process: replay it, store its rows, return its summary."""
    store = PostgresBacktestStore()
    features = partial(feature_files, store) if job.features else None
    return replay_year(job, store, ReplaySources.from_env, features)


def _keep_features(
    files: Callable[[], FeatureFiles], job: ChunkJob, out: ChunkOutput, stale: str | None
) -> None:
    store = files()
    if stale is not None:
        store.delete([stale])
    if out.features is not None:
        store.save(job, out.features)


def replay_year(
    job: ChunkJob,
    store: BacktestStore,
    sources: Callable[[], ReplaySources],
    features: Callable[[], FeatureFiles] | None = None,
) -> dict[str, Any]:
    year = job.chunk.year

    def progress(fraction: float, as_of: datetime) -> None:
        _quietly(
            "write the progress",
            lambda: store.chunk_progress(
                job.user_id, job.run_id, job.attempt, year, fraction, datetime.now(UTC)
            ),
        )

    try:
        progress(0.0, job.chunk.warmup_start)
        out = run_chunk(
            job,
            sources(),
            progress=progress,
            guard=MemoryGuard(job.max_rss_mb),
            checkpoint=cancel_check(store, job.user_id, job.run_id, job.attempt),
        )
        stale = store.save_chunk(
            job.user_id, job.run_id, job.attempt, year, out, ENGINE_VERSION, datetime.now(UTC)
        )
        # A failed upload must not cost a replayed year: without the file the run can still be
        # read and fitted, only not tuned.
        if features is not None:
            files = features
            _quietly("keep the year's scoring data", lambda: _keep_features(files, job, out, stale))
    except RunStopped:
        raise
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        if is_infrastructure(exc):  # the year stays unfinished and is replayed again
            raise InfrastructureError(error) from exc
        _quietly(
            "record the year's failure",
            lambda: store.chunk_failed(
                job.user_id, job.run_id, job.attempt, year, error, datetime.now(UTC)
            ),
        )
        raise
    return out.summary


def _spawn_pool(workers: int) -> Executor:
    return ProcessPoolExecutor(
        max_workers=workers,
        mp_context=multiprocessing.get_context("spawn"),
        max_tasks_per_child=1,
        initializer=child_init,
    )


class BacktestService:
    def __init__(
        self,
        store: BacktestStore,
        *,
        workers: int,
        max_rss_mb: int,
        coverage: CoverageReader | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        executor: Callable[[int], Executor] | None = None,
        run_chunk: Callable[[ChunkJob], dict[str, Any]] = run_chunk_job,
        heartbeat: float = HEARTBEAT,
        features: Callable[[], FeatureFiles] | None = None,
        fits: Callable[[], object] | None = None,  # works off the queued calibration fits
    ) -> None:
        self._store = store
        self._coverage = coverage or PostgresCoverageReader()
        self._workers = workers
        self._max_rss_mb = max_rss_mb
        self._clock = clock
        self._executor = executor or _spawn_pool
        self._run_chunk = run_chunk
        self._heartbeat = heartbeat
        self._features = features or partial(feature_files, store)
        self._fits = fits
        self.failed = 0  # runs this service marked failed
        self.interrupted = 0  # runs it left for stale recovery

    def drain(self, *, once: bool = False) -> int:
        """Runs queued runs, oldest first, until none is left (or after one). Returns how many.
        Calibration fits are worked off before each: they take minutes, a run can take days."""
        _quietly(
            "record the service's workers",
            lambda: self._store.record_service(self._cpu_workers(), self._clock()),
        )
        done = 0
        while True:
            if self._fits is not None:
                _quietly("work off the calibration fits", self._fits)
            self._store.recover_stale(self._clock(), STALE_AFTER, MAX_ATTEMPTS)
            run = self._store.claim(self._clock(), ENGINE_VERSION)
            if run is None:
                break
            try:
                self.execute(run)
            except Exception as exc:  # one bad run must not stop the queue
                self._ended_badly(run, exc)
            if run.request.get("features"):  # however it ended
                _quietly("delete old scoring data", partial(self._prune, run.user_id))
            done += 1
            if once:
                break
        return done

    def _prune(self, user_id: UUID) -> None:
        self._features().prune(user_id)

    def _cpu_workers(self) -> int:
        return max(1, min(self._workers, os.cpu_count() or 1))

    def _ended_badly(self, run: RunRow, exc: Exception) -> None:
        if is_infrastructure(exc):
            log.error("backtest %d left for stale recovery", run.id, exc_info=exc)
            self.interrupted += 1
            _quietly(
                "keep why the run was interrupted",
                lambda: self._store.interrupted(
                    run.user_id, run.id, run.attempts, f"{type(exc).__name__}: {exc}"
                ),
            )
            return
        log.error("backtest %d failed", run.id, exc_info=exc)
        self.failed += 1
        _quietly(
            "mark the run failed",
            lambda: self._store.fail(
                run.user_id, run.id, run.attempts, f"{type(exc).__name__}: {exc}", self._clock()
            ),
        )

    def execute(self, run: RunRow) -> None:
        settings = AnalysisSettings.from_overrides(run.analysis_settings)
        chunks = plan_chunks(run.start, run.end, settings.backtest)
        rows = self._store.ensure_chunks(run.user_id, run.id, run.attempts, chunks, ENGINE_VERSION)
        if rows is None:  # cancelled or taken over since the claim
            return
        finished = {r.year for r in rows if r.status is ChunkStatus.SUCCEEDED}
        pending = [c for c in chunks if c.year not in finished]
        if pending and not self._replay(run, pending):
            return
        # None: cancelled or taken over meanwhile, or the user was removed.
        inputs = self._store.report_inputs(run.user_id, run.id, run.attempts)
        if inputs is None:
            return
        report = build_report(
            run=inputs.run,
            trades=inputs.trades,
            scenarios=inputs.scenarios,
            chunks=inputs.chunks,
            settings=settings,
            series=series_coverage(self._coverage, run.instrument, run.plan_instrument),
        )
        self._store.finish(run.user_id, run.id, run.attempts, report, self._clock())

    def _replay(self, run: RunRow, pending: Sequence[ChunkSpec]) -> bool:
        """Replays the years. False: the run is no longer this runner's to report or to end."""
        workers = min(self._cpu_workers(), len(pending))
        os.environ.update(_CHILD_ENV)
        # Newest first: the recent years are the ones a user looks at first. A year is submitted
        # only when a worker is free: the pool cannot withdraw one it has queued, and never
        # reports a cancelled future once a child has died.
        queue = deque(chunk_jobs(run, pending[::-1], self._max_rss_mb))
        error: str | None = None
        lost: str | None = None
        stopped = False
        with self._executor(workers) as pool:
            waiting: dict[Future[dict[str, Any]], int] = {}
            while True:
                while queue and len(waiting) < workers:
                    job = queue.popleft()
                    try:
                        waiting[pool.submit(self._run_chunk, job)] = job.chunk.year
                    except BrokenExecutor as exc:
                        lost = lost or f"chunk {job.chunk.year} was not started: {exc}"
                        queue.clear()
                if not waiting:
                    break
                done, _ = wait(waiting, timeout=self._heartbeat, return_when=FIRST_COMPLETED)
                _quietly(
                    "write the heartbeat",
                    lambda: self._store.heartbeat(run.user_id, run.id, run.attempts, self._clock()),
                )
                if not stopped and self._stopped(run):
                    stopped = True
                    queue.clear()
                for future in done:
                    year = waiting.pop(future)
                    failure = future.exception()
                    if failure is None or isinstance(failure, RunStopped):
                        continue
                    if is_infrastructure(failure):
                        lost = lost or f"chunk {year} was interrupted: {failure}"
                    else:
                        error = error or f"chunk {year} failed: {failure}"
                    # Years already running finish (and keep the heartbeat); no new ones.
                    queue.clear()
        if stopped or self._stopped(run):
            return False
        if error is not None:
            raise RuntimeError(error)
        if lost is not None:
            raise InfrastructureError(lost)
        return True

    def _stopped(self, run: RunRow) -> bool:
        try:
            status = self._store.status(run.user_id, run.id, run.attempts)
        except Exception:
            log.warning("could not read the run's status", exc_info=True)
            return False
        return status is not BacktestStatus.RUNNING
