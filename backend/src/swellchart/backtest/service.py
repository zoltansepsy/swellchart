"""The backtest service: claims queued runs and replays each in yearly chunks, several at once in
child processes (spec: Walk-forward replay; Deployment).

The parent only queues, watches and reports; each chunk runs in a fresh process with its own
connections, so its memory goes back to the system when it ends.

A lost connection never fails a run: a heartbeat or a progress write that fails is logged and the
run goes on, and when the pool or a result write fails for infrastructure reasons the run is left
`running`, so stale recovery resumes it at its unfinished years. A cancelled run stops at its
workers' next checkpoint.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import time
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
from typing import Any
from uuid import UUID

import psycopg
from psycopg_pool import PoolTimeout

from swellchart import ENGINE_VERSION
from swellchart.backtest.chunks import plan_chunks
from swellchart.backtest.coverage import CoverageReader, PostgresCoverageReader, covered
from swellchart.backtest.metrics import build_report
from swellchart.backtest.model import ChunkJob, ChunkSpec, RunRow
from swellchart.backtest.replay import MemoryGuard, run_chunk
from swellchart.backtest.sources import ReplaySources
from swellchart.backtest.store import BacktestStore, PostgresBacktestStore
from swellchart.data.storage import ObjectNotFound, StorageError
from swellchart.domain import BacktestStatus, ChunkStatus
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
    *,
    every: float = CHECK_CANCELLED,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[], None]:
    """A replay checkpoint that raises `RunStopped` once the run is no longer running."""
    looked = clock()

    def check() -> None:
        nonlocal looked
        if clock() - looked < every:
            return
        looked = clock()
        try:
            status = store.status(user_id, run_id)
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
            chunk,
            run.instrument,
            run.plan_instrument,
            run.analysis_settings,
            run.user_settings,
            max_rss_mb,
        )
        for chunk in chunks
    ]


def child_init() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def run_chunk_job(job: ChunkJob) -> dict[str, Any]:
    """One chunk in a child process: replay it, store its rows, return its summary."""
    return replay_year(job, PostgresBacktestStore(), ReplaySources.from_env)


def replay_year(
    job: ChunkJob, store: BacktestStore, sources: Callable[[], ReplaySources]
) -> dict[str, Any]:
    year = job.chunk.year

    def progress(fraction: float, as_of: datetime) -> None:
        _quietly(
            "write the progress",
            lambda: store.chunk_progress(
                job.user_id, job.run_id, year, fraction, datetime.now(UTC)
            ),
        )

    try:
        progress(0.0, job.chunk.warmup_start)
        out = run_chunk(
            job,
            sources(),
            progress=progress,
            guard=MemoryGuard(job.max_rss_mb),
            checkpoint=cancel_check(store, job.user_id, job.run_id),
        )
        store.save_chunk(job.user_id, job.run_id, year, out, ENGINE_VERSION, datetime.now(UTC))
    except RunStopped:
        raise
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        if is_infrastructure(exc):  # the year stays unfinished and is replayed again
            raise InfrastructureError(error) from exc
        _quietly(
            "record the year's failure",
            lambda: store.chunk_failed(job.user_id, job.run_id, year, error, datetime.now(UTC)),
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
    ) -> None:
        self._store = store
        self._coverage = coverage or PostgresCoverageReader()
        self._workers = workers
        self._max_rss_mb = max_rss_mb
        self._clock = clock
        self._executor = executor or _spawn_pool
        self._run_chunk = run_chunk
        self._heartbeat = heartbeat
        self.failed = 0  # runs this service marked failed
        self.interrupted = 0  # runs it left for stale recovery

    def drain(self, *, once: bool = False) -> int:
        """Runs queued runs, oldest first, until none is left (or after one). Returns how many."""
        done = 0
        while True:
            self._store.recover_stale(self._clock(), STALE_AFTER, MAX_ATTEMPTS)
            run = self._store.claim(self._clock(), ENGINE_VERSION)
            if run is None:
                break
            try:
                self.execute(run)
            except Exception as exc:  # one bad run must not stop the queue
                self._ended_badly(run, exc)
            done += 1
            if once:
                break
        return done

    def _ended_badly(self, run: RunRow, exc: Exception) -> None:
        if is_infrastructure(exc):
            log.error("backtest %d left for stale recovery", run.id, exc_info=exc)
            self.interrupted += 1
            return
        log.error("backtest %d failed", run.id, exc_info=exc)
        self.failed += 1
        _quietly(
            "mark the run failed",
            lambda: self._store.fail(
                run.user_id, run.id, f"{type(exc).__name__}: {exc}", self._clock()
            ),
        )

    def execute(self, run: RunRow) -> None:
        settings = AnalysisSettings.from_overrides(run.analysis_settings)
        chunks = plan_chunks(run.start, run.end, settings.backtest)
        rows = self._store.ensure_chunks(run.user_id, run.id, chunks, ENGINE_VERSION)
        finished = {r.year for r in rows if r.status is ChunkStatus.SUCCEEDED}
        pending = [c for c in chunks if c.year not in finished]
        if pending:
            self._replay(run, pending)
        stored = self._store.get(run.user_id, run.id)
        # None: the user was removed; not running: cancelled meanwhile.
        if stored is None or stored[0].status is not BacktestStatus.RUNNING:
            return
        trades, scenarios = self._store.results(run.user_id, run.id)
        report = build_report(
            run=stored[0],
            trades=trades,
            scenarios=scenarios,
            chunks=stored[1],
            settings=settings,
            spans=covered(
                self._coverage.minute_spans(run.instrument),
                self._coverage.minute_spans(run.plan_instrument),
            ),
        )
        self._store.finish(run.user_id, run.id, report, self._clock())

    def _replay(self, run: RunRow, pending: Sequence[ChunkSpec]) -> None:
        workers = max(1, min(self._workers, os.cpu_count() or 1, len(pending)))
        os.environ.update(_CHILD_ENV)
        # Newest first: the recent years are the ones a user looks at first.
        jobs = chunk_jobs(run, pending[::-1], self._max_rss_mb)
        error: str | None = None
        lost: str | None = None
        stopped = False
        with self._executor(workers) as pool:
            years: dict[Future[dict[str, Any]], int] = {
                pool.submit(self._run_chunk, job): job.chunk.year for job in jobs
            }
            waiting = set(years)
            while waiting:
                done, waiting = wait(waiting, timeout=self._heartbeat, return_when=FIRST_COMPLETED)
                _quietly(
                    "write the heartbeat",
                    lambda: self._store.heartbeat(run.user_id, run.id, self._clock()),
                )
                if not stopped and self._stopped(run):
                    stopped = True
                    for other in waiting:
                        other.cancel()
                for future in done:
                    if future.cancelled() or (exc := future.exception()) is None:
                        continue
                    if isinstance(exc, RunStopped):
                        continue
                    if is_infrastructure(exc):
                        lost = lost or f"chunk {years[future]} was interrupted: {exc}"
                    else:
                        error = error or f"chunk {years[future]} failed: {exc}"
                    # Chunks already running finish (and keep the heartbeat); no new ones.
                    for other in waiting:
                        other.cancel()
        if error is not None:
            raise RuntimeError(error)
        if lost is not None:
            raise InfrastructureError(lost)

    def _stopped(self, run: RunRow) -> bool:
        try:
            return self._store.status(run.user_id, run.id) is not BacktestStatus.RUNNING
        except Exception:
            log.warning("could not read the run's status", exc_info=True)
            return False
