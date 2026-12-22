"""The backtest service: claims queued runs and replays each in yearly chunks, several at once in
child processes (spec: Walk-forward replay; Deployment).

The parent only queues, watches and reports; each chunk runs in a fresh process with its own
connections, so its memory goes back to the system when it ends.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
from collections.abc import Callable, Sequence
from concurrent.futures import (
    FIRST_COMPLETED,
    Executor,
    Future,
    ProcessPoolExecutor,
    wait,
)
from datetime import UTC, datetime, timedelta
from typing import Any

from swellchart import ENGINE_VERSION
from swellchart.backtest.chunks import plan_chunks
from swellchart.backtest.metrics import build_report
from swellchart.backtest.model import ChunkJob, ChunkSpec, RunRow
from swellchart.backtest.replay import MemoryGuard, run_chunk
from swellchart.backtest.sources import ReplaySources
from swellchart.backtest.store import BacktestStore, PostgresBacktestStore
from swellchart.domain import ChunkStatus
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)

STALE_AFTER = timedelta(minutes=10)
MAX_ATTEMPTS = 3
HEARTBEAT = 60.0  # seconds between heartbeats while chunks run

# Set before the children start, so they have them from their first import: one Polars thread per
# process (the chunks are the parallelism), and the same hashing in every replay.
_CHILD_ENV = {"POLARS_MAX_THREADS": "1", "PYTHONHASHSEED": "0"}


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
    store = PostgresBacktestStore()
    year = job.chunk.year

    def progress(fraction: float, as_of: datetime) -> None:
        store.chunk_progress(job.user_id, job.run_id, year, fraction, datetime.now(UTC))

    try:
        store.chunk_progress(job.user_id, job.run_id, year, 0.0, datetime.now(UTC))
        out = run_chunk(
            job,
            ReplaySources.from_env(),
            progress=progress,
            guard=MemoryGuard(job.max_rss_mb),
        )
        store.save_chunk(job.user_id, job.run_id, year, out, datetime.now(UTC))
    except Exception as exc:
        store.chunk_failed(
            job.user_id, job.run_id, year, f"{type(exc).__name__}: {exc}", datetime.now(UTC)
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
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        executor: Callable[[int], Executor] | None = None,
        run_chunk: Callable[[ChunkJob], dict[str, Any]] = run_chunk_job,
        heartbeat: float = HEARTBEAT,
    ) -> None:
        self._store = store
        self._workers = workers
        self._max_rss_mb = max_rss_mb
        self._clock = clock
        self._executor = executor or _spawn_pool
        self._run_chunk = run_chunk
        self._heartbeat = heartbeat
        self.failed = 0  # runs this service marked failed

    def drain(self, *, once: bool = False) -> int:
        """Runs queued runs, oldest first, until none is left (or after one). Returns how many."""
        self._store.recover_stale(self._clock(), STALE_AFTER, MAX_ATTEMPTS)
        done = 0
        while (run := self._store.claim(self._clock(), ENGINE_VERSION)) is not None:
            try:
                self.execute(run)
            except Exception as exc:  # one bad run must not stop the queue
                log.exception("backtest %d failed", run.id)
                self.failed += 1
                self._store.fail(run.user_id, run.id, f"{type(exc).__name__}: {exc}", self._clock())
            done += 1
            if once:
                break
        return done

    def execute(self, run: RunRow) -> None:
        settings = AnalysisSettings.from_overrides(run.analysis_settings)
        chunks = plan_chunks(run.start, run.end, settings.backtest)
        rows = self._store.ensure_chunks(run.user_id, run.id, chunks)
        finished = {r.year for r in rows if r.status is ChunkStatus.SUCCEEDED}
        pending = [c for c in chunks if c.year not in finished]
        if pending:
            self._replay(run, pending)
        trades, scenarios = self._store.results(run.user_id, run.id)
        stored = self._store.get(run.user_id, run.id)
        if stored is None:  # the user was removed while the run ran
            return
        report = build_report(
            run=stored[0],
            trades=trades,
            scenarios=scenarios,
            chunks=stored[1],
            settings=settings,
        )
        self._store.finish(run.user_id, run.id, report, self._clock())

    def _replay(self, run: RunRow, pending: Sequence[ChunkSpec]) -> None:
        workers = max(1, min(self._workers, os.cpu_count() or 1, len(pending)))
        os.environ.update(_CHILD_ENV)
        # Newest first: the recent years are the ones a user looks at first.
        jobs = chunk_jobs(run, pending[::-1], self._max_rss_mb)
        error: str | None = None
        with self._executor(workers) as pool:
            years: dict[Future[dict[str, Any]], int] = {
                pool.submit(self._run_chunk, job): job.chunk.year for job in jobs
            }
            waiting = set(years)
            while waiting:
                done, waiting = wait(waiting, timeout=self._heartbeat, return_when=FIRST_COMPLETED)
                self._store.heartbeat(run.user_id, run.id, self._clock())
                for future in done:
                    if future.cancelled() or (exc := future.exception()) is None:
                        continue
                    if error is None:
                        error = f"chunk {years[future]} failed: {exc}"
                        # Chunks already running finish (and keep the heartbeat); no new ones.
                        for other in waiting:
                            other.cancel()
        if error is not None:
            raise RuntimeError(error)
