"""The backtest service against an in-memory store, with a fake chunk in threads."""

from __future__ import annotations

import json
import os
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import Any

import psycopg
import pytest

from swellchart import ENGINE_VERSION
from swellchart.backtest import service as service_module
from swellchart.backtest.__main__ import BacktestCliDeps, main
from swellchart.backtest.chunks import plan_chunks
from swellchart.backtest.coverage import SeriesCoverage
from swellchart.backtest.metrics import MixedEnginesError, build_report
from swellchart.backtest.model import ChunkJob, ChunkOutput, NewRun, RunRow
from swellchart.backtest.service import (
    BacktestService,
    InfrastructureError,
    RunStopped,
    _spawn_pool,
    cancel_check,
    chunk_jobs,
    replay_year,
)
from swellchart.calibration.features import FeatureFiles, FeatureRecorder
from swellchart.data.storage import StorageError
from swellchart.domain import BacktestStatus, ChunkStatus
from swellchart.settings import AnalysisSettings, BacktestSettings
from tests.archive_fakes import MemoryStorage
from tests.backtest_fakes import ALICE, MemoryBacktestStore, MemoryCoverageReader, month_spans
from tests.backtest_fakes import sources as replay_sources
from tests.data_fakes import BINANCE, BYBIT
from tests.test_backtest_replay import START, synthetic_store

BOB = uuid.UUID(int=2)
NO_DATA = (SeriesCoverage("wave", []), SeriesCoverage("perp", []))
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
COUNTED = {"covered_days": 0.0, "missing_minutes": {}}


SPANS = {
    key: month_spans(datetime(2020, 1, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC))
    for key in (BINANCE.key, BYBIT.key)
}


def new_run(start: date = date(2023, 6, 1), end: date = date(2026, 2, 1)) -> NewRun:
    return NewRun(BINANCE.id, BYBIT.id, start, end, 10_000, {}, {}, "old")


class Rig:
    def __init__(self) -> None:
        self.store = MemoryBacktestStore()
        self.jobs: list[ChunkJob] = []
        self.failing: set[tuple[int, int]] = set()  # (run_id, year)
        self.workers: list[int] = []
        self.env: list[tuple[str | None, str | None]] = []
        self.clock = NOW

    def chunk(self, job: ChunkJob) -> dict[str, Any]:
        self.jobs.append(job)
        if (job.run_id, job.chunk.year) in self.failing:
            raise ValueError("no bars")
        summary = {"bar_closes": 1, "year": job.chunk.year, **COUNTED}
        self.store.save_chunk(
            job.user_id,
            job.run_id,
            job.attempt,
            job.chunk.year,
            ChunkOutput((), (), summary),
            ENGINE_VERSION,
            self.clock,
        )
        return summary

    def executor(self, workers: int) -> Executor:
        self.workers.append(workers)
        self.env.append((os.environ.get("POLARS_MAX_THREADS"), os.environ.get("PYTHONHASHSEED")))
        return ThreadPoolExecutor(1)  # one at a time, in the order submitted

    def service(
        self, workers: int = 4, run_chunk: Callable[[ChunkJob], dict[str, Any]] | None = None
    ) -> BacktestService:
        return BacktestService(
            self.store,
            workers=workers,
            max_rss_mb=512,
            clock=lambda: self.clock,
            executor=self.executor,
            run_chunk=run_chunk or self.chunk,
            heartbeat=0.01,
            coverage=MemoryCoverageReader(spans=SPANS),
        )

    def run(self, run_id: int) -> RunRow:
        return self.store.runs[run_id]

    def kinds(self, user: uuid.UUID) -> list[str]:
        return [p["kind"] for u, p in self.store.events if u == user]


@pytest.fixture(autouse=True)
def child_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("POLARS_MAX_THREADS", "PYTHONHASHSEED"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 8)


def test_drain_runs_the_queue_in_order_and_reports() -> None:
    rig = Rig()
    first = rig.store.create(ALICE, new_run(), NOW)
    second = rig.store.create(BOB, new_run(date(2025, 1, 1)), NOW + timedelta(seconds=1))
    assert rig.service().drain() == 2
    assert [(j.run_id, j.chunk.year) for j in rig.jobs] == [
        *((first.id, y) for y in (2026, 2025, 2024, 2023)),
        *((second.id, y) for y in (2026, 2025)),
    ]
    for run_id, user in ((first.id, ALICE), (second.id, BOB)):
        run = rig.run(run_id)
        assert run.status is BacktestStatus.SUCCEEDED
        assert run.chunks_done == run.chunks_total > 0
        assert run.report is not None
        assert [c["year"] for c in run.report["chunks"]] == sorted(
            c.chunk.year for c in rig.jobs if c.run_id == run_id
        )
        assert rig.kinds(user) == [
            "queued",
            "started",
            *["chunk"] * run.chunks_total,
            "succeeded",
        ]
    job = rig.jobs[0]
    assert (job.user_id, job.analysis_settings, job.user_settings, job.max_rss_mb) == (
        ALICE,
        {},
        {},
        512,
    )
    assert {p["run_id"] for u, p in rig.store.events if u == ALICE} == {first.id}
    assert rig.workers == [4, 2]  # min(setting, cpu_count, pending)
    assert rig.env[0] == ("1", "0")


def test_a_failing_chunk_fails_its_run_and_the_next_still_runs() -> None:
    rig = Rig()
    first = rig.store.create(ALICE, new_run(), NOW)
    second = rig.store.create(BOB, new_run(date(2025, 1, 1)), NOW + timedelta(seconds=1))
    rig.failing.add((first.id, 2026))
    service = rig.service()
    assert service.drain() == 2
    assert service.failed == 1
    run = rig.run(first.id)
    assert run.status is BacktestStatus.FAILED
    assert run.error == "RuntimeError: chunk 2026 failed: no bars"
    assert rig.kinds(ALICE)[-1] == "failed"
    assert rig.run(second.id).status is BacktestStatus.SUCCEEDED


def test_a_stale_run_is_resumed_without_redoing_finished_years() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(), NOW)
    rig.store.claim(NOW, "old")
    rig.failing.add((run.id, 2024))
    with pytest.raises(RuntimeError, match="chunk 2024"):
        rig.service().execute(rig.run(run.id))  # the service "dies" before failing the run
    finished = {c.year for c in rig.store.chunks.values() if c.status is ChunkStatus.SUCCEEDED}
    assert {2026, 2025} <= finished
    rig.failing.clear()
    rig.jobs.clear()
    rig.clock = NOW + timedelta(minutes=11)
    assert rig.service().drain() == 1
    assert not finished & {j.chunk.year for j in rig.jobs}
    resumed = rig.run(run.id)
    assert (resumed.status, resumed.attempts) == (BacktestStatus.SUCCEEDED, 2)


def test_a_run_that_keeps_dying_fails() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(), NOW)
    for i in range(3):
        rig.store.claim(NOW + timedelta(hours=i), "old")
        if i < 2:
            rig.store.recover_stale(NOW + timedelta(hours=i + 1), timedelta(minutes=10), 3)
    rig.clock = NOW + timedelta(hours=4)
    assert rig.service().drain() == 0
    assert rig.run(run.id).status is BacktestStatus.FAILED


def test_each_chunk_gets_its_own_child_process() -> None:
    with _spawn_pool(1) as pool:
        first, second = (pool.submit(os.getpid) for _ in range(2))
        assert len({first.result(60), second.result(60), os.getpid()}) == 3


def test_once_stops_after_one_run() -> None:
    rig = Rig()
    rig.store.create(ALICE, new_run(), NOW)
    other = rig.store.create(BOB, new_run(), NOW + timedelta(seconds=1))
    assert rig.service().drain(once=True) == 1
    assert rig.run(other.id).status is BacktestStatus.QUEUED


def test_the_run_is_heartbeated_while_a_chunk_runs() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(date(2025, 1, 1), date(2025, 2, 1)), NOW)
    release = threading.Event()

    def slow(job: ChunkJob) -> dict[str, Any]:
        rig.clock = NOW + timedelta(minutes=3)
        release.wait(0.2)
        return rig.chunk(job)

    rig.service(run_chunk=slow).drain()
    assert rig.run(run.id).heartbeat_at == NOW + timedelta(minutes=3)


def test_the_command_line_drains_and_exits_1_when_a_run_failed() -> None:
    rig = Rig()
    deps = BacktestCliDeps(
        lambda: rig.store,
        lambda: pytest.fail("unused"),
        lambda: MemoryCoverageReader(spans=SPANS),
        dict,
    )
    assert main([], deps=lambda: deps) == 0
    # A snapshot that no longer validates fails before any child process starts.
    run = rig.store.create(ALICE, new_run(), NOW)
    rig.store.runs[run.id] = replace(run, analysis_settings={"backtest": {"warmup_days": -1}})
    assert main(["drain", "--once"], deps=lambda: deps) == 1
    assert rig.run(run.id).status is BacktestStatus.FAILED


def test_replay_refuses_a_bad_range_or_instrument(capsys: pytest.CaptureFixture[str]) -> None:
    deps = BacktestCliDeps(
        lambda: pytest.fail("replay writes nothing"),
        lambda: pytest.fail("unused"),
        lambda: MemoryCoverageReader(spans=SPANS),
        dict,
    )
    bad_range = ["replay", "--start", "2025-01-01", "--end", "2025-01-01"]
    assert main(bad_range, deps=lambda: deps) == 2
    unknown = ["replay", "--start", "2024-01-01", "--end", "2025-01-01", "--instrument", "X@y"]
    assert main(unknown, deps=lambda: deps) == 2
    assert "no plan instrument" in capsys.readouterr().err


def test_replay_prints_each_year_and_the_report_and_writes_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    deps = BacktestCliDeps(
        lambda: pytest.fail("replay writes nothing"),
        lambda: replay_sources(synthetic_store()),
        lambda: MemoryCoverageReader(synthetic_store()),
        lambda: {"data": {"timeframes": ["1h"]}, "waves": {"beam_width": 20}},
    )
    day = (START + timedelta(days=1)).date()
    args = ["replay", "--start", day.isoformat(), "--end", (day + timedelta(days=1)).isoformat()]
    assert main([*args, "--warmup-days", "1", "--runout-days", "1"], deps=lambda: deps) == 0
    first, report = capsys.readouterr().out.split("\n", 1)
    assert json.loads(first)["year"] == day.year
    covered = json.loads(report)["range"]
    assert (covered["start"], covered["end"]) == (args[2], args[4])


class Flaky:
    """Makes one store method raise a connection error the first `times` it is called."""

    def __init__(self, store: MemoryBacktestStore, name: str, times: int = 1) -> None:
        self.calls = 0
        original = getattr(store, name)

        def call(*args: Any, **kw: Any) -> Any:
            self.calls += 1
            if self.calls <= times:
                raise psycopg.OperationalError("the connection was lost")
            return original(*args, **kw)

        setattr(store, name, call)


def test_a_failed_heartbeat_does_not_fail_the_run() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(date(2025, 1, 1)), NOW)
    flaky = Flaky(rig.store, "heartbeat")

    def slow(job: ChunkJob) -> dict[str, Any]:
        threading.Event().wait(0.05)
        return rig.chunk(job)

    service = rig.service(run_chunk=slow)
    service.drain()
    assert flaky.calls > 1
    assert (rig.run(run.id).status, service.failed) == (BacktestStatus.SUCCEEDED, 0)


def test_a_failed_final_write_leaves_the_run_for_stale_recovery() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(date(2025, 1, 1)), NOW)
    Flaky(rig.store, "finish")
    service = rig.service()
    service.drain()
    assert (rig.run(run.id).status, service.failed, service.interrupted) == (
        BacktestStatus.RUNNING,
        0,
        1,
    )
    rig.jobs.clear()
    rig.clock = NOW + timedelta(minutes=11)
    rig.service().drain()
    assert rig.jobs == []  # every year was stored: only the report was left to write
    assert rig.run(run.id).status is BacktestStatus.SUCCEEDED


@pytest.mark.parametrize(
    "error",
    [
        InfrastructureError("OperationalError: gone"),
        BrokenProcessPool("a child was killed"),
    ],
)
def test_a_chunk_lost_to_the_machinery_is_replayed_later(error: Exception) -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(date(2025, 1, 1)), NOW)

    def lose(job: ChunkJob) -> dict[str, Any]:
        raise error

    rig.service(run_chunk=lose).drain()
    assert rig.run(run.id).status is BacktestStatus.RUNNING
    assert "failed" not in rig.kinds(ALICE)
    rig.clock = NOW + timedelta(minutes=11)
    rig.service().drain()
    assert rig.run(run.id).status is BacktestStatus.SUCCEEDED


def child(
    monkeypatch: pytest.MonkeyPatch, rig: Rig, run_chunk: Callable[..., ChunkOutput]
) -> ChunkJob:
    """A claimed one-year run and its job, with `run_chunk` standing in for the replay."""
    monkeypatch.setattr(service_module, "run_chunk", run_chunk)
    rig.store.create(ALICE, new_run(date(2025, 1, 1), date(2025, 2, 1)), NOW)
    claimed = rig.store.claim(NOW, ENGINE_VERSION)
    assert claimed is not None
    chunks = plan_chunks(claimed.start, claimed.end, BacktestSettings())
    rig.store.ensure_chunks(ALICE, claimed.id, claimed.attempts, chunks, ENGINE_VERSION)
    (job,) = chunk_jobs(claimed, chunks, 512)
    return job


def test_a_failed_progress_write_does_not_fail_the_chunk(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig()

    def replay(job: ChunkJob, sources: object, *, progress: Any, **_: Any) -> ChunkOutput:
        progress(0.5, NOW)
        return ChunkOutput((), (), COUNTED)

    job = child(monkeypatch, rig, replay)
    flaky = Flaky(rig.store, "chunk_progress", times=2)
    replay_year(job, rig.store, lambda: None)  # type: ignore[arg-type, return-value]
    assert flaky.calls == 2
    assert rig.store.chunks[(job.run_id, 2025)].status is ChunkStatus.SUCCEEDED


@pytest.mark.parametrize(
    ("error", "raised", "status"),
    [
        (psycopg.OperationalError("gone"), InfrastructureError, ChunkStatus.RUNNING),
        (ValueError("no bars"), ValueError, ChunkStatus.FAILED),
    ],
)
def test_a_child_tells_its_own_failure_from_the_machinerys(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    raised: type[Exception],
    status: ChunkStatus,
) -> None:
    rig = Rig()

    def replay(job: ChunkJob, sources: object, **_: Any) -> ChunkOutput:
        raise RuntimeError("replay as of then") from error  # as `replay_chunk` wraps it

    job = child(monkeypatch, rig, replay)
    expected: type[Exception] = raised if raised is InfrastructureError else RuntimeError
    with pytest.raises(expected):
        replay_year(job, rig.store, lambda: None)  # type: ignore[arg-type, return-value]
    assert rig.store.chunks[(job.run_id, 2025)].status is status


def test_a_new_engine_redoes_every_year(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(), NOW)
    rig.failing.add((run.id, 2023))
    rig.store.claim(NOW, ENGINE_VERSION)
    with pytest.raises(RuntimeError):
        rig.service().execute(rig.run(run.id))
    rig.failing.clear()
    rig.jobs.clear()
    monkeypatch.setattr(service_module, "ENGINE_VERSION", "next")

    def newer(job: ChunkJob) -> dict[str, Any]:
        rig.jobs.append(job)
        rig.store.save_chunk(
            job.user_id,
            job.run_id,
            job.attempt,
            job.chunk.year,
            ChunkOutput((), (), COUNTED),
            "next",
            NOW,
        )
        return {}

    rig.clock = NOW + timedelta(minutes=11)
    rig.service(run_chunk=newer).drain()
    assert sorted(j.chunk.year for j in rig.jobs) == [2023, 2024, 2025, 2026]
    report = rig.run(run.id).report
    assert report is not None
    assert report["engine_version"] == "next"
    assert {c["engine_version"] for c in report["chunks"]} == {"next"}


def test_a_report_never_combines_two_engines() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(date(2024, 1, 1)), NOW)
    rig.service().drain()
    found = rig.store.get(ALICE, run.id)
    assert found is not None
    mixed = [replace(found[1][0], engine_version="old"), *found[1][1:]]
    with pytest.raises(MixedEnginesError):
        build_report(
            run=found[0],
            trades=[],
            scenarios=[],
            chunks=mixed,
            settings=AnalysisSettings(),
            series=NO_DATA,
        )


def test_a_cancelled_run_stops_and_stays_cancelled() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(), NOW)
    started = threading.Event()

    def cancel_midway(job: ChunkJob) -> dict[str, Any]:
        rig.jobs.append(job)
        rig.store.cancel(ALICE, job.run_id, NOW)
        check = cancel_check(rig.store, job.user_id, job.run_id, job.attempt, every=0)
        started.set()
        check()
        raise AssertionError("the checkpoint let a cancelled run go on")

    service = rig.service(run_chunk=cancel_midway)
    service.drain()
    assert started.is_set()
    assert (service.failed, service.interrupted) == (0, 0)
    assert rig.run(run.id).status is BacktestStatus.CANCELLED
    assert rig.run(run.id).report is None
    assert {c.status for c in rig.store.chunks.values()} == {ChunkStatus.FAILED}
    assert rig.kinds(ALICE)[-1] == "cancelled"


def test_the_checkpoint_looks_every_so_often() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(), NOW)
    now = [0.0]
    check = cancel_check(rig.store, ALICE, run.id, 0, every=10, clock=lambda: now[0])
    check()  # queued, but not looked at yet
    now[0] = 10
    with pytest.raises(RunStopped):
        check()


def take_over(rig: Rig, run_id: int) -> None:
    """The run's heartbeat goes stale, it is requeued and another service claims it."""
    later = NOW + timedelta(minutes=30)
    rig.store.recover_stale(later, timedelta(minutes=10), 3)
    claimed = rig.store.claim(later, "other")
    assert claimed is not None
    assert claimed.id == run_id


@pytest.mark.parametrize("then", ["finishes", "stops", "fails", "loses the database"])
def test_a_runner_that_lost_its_run_leaves_it_alone(then: str) -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(), NOW)

    def overtaken(job: ChunkJob) -> dict[str, Any]:
        take_over(rig, job.run_id)
        if then == "fails":
            rig.jobs.append(job)
            raise ValueError("no bars")
        if then == "loses the database":
            rig.jobs.append(job)
            raise InfrastructureError("gone")
        if then == "stops":
            rig.jobs.append(job)
            cancel_check(rig.store, job.user_id, job.run_id, job.attempt, every=0)()
        return rig.chunk(job)  # its save is refused

    service = rig.service(workers=1, run_chunk=overtaken)
    service.drain()
    assert len(rig.jobs) == 1  # no further year
    assert (service.failed, service.interrupted) == (0, 0)
    now = rig.run(run.id)
    assert (now.status, now.attempts, now.engine_version) == (BacktestStatus.RUNNING, 2, "other")
    assert (now.chunks_done, now.report, rig.store.trades) == (0, None, {})
    assert rig.store.interruptions == {}


def test_the_parent_alone_notices_a_cancellation() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(), NOW)

    def never_looks(job: ChunkJob) -> dict[str, Any]:
        rig.jobs.append(job)
        rig.store.cancel(ALICE, job.run_id, NOW)
        return {}

    rig.service(workers=1, run_chunk=never_looks).drain()
    assert len(rig.jobs) == 1
    assert rig.run(run.id).status is BacktestStatus.CANCELLED


class Inline(Executor):
    """Runs a submitted chunk at once, on the caller's thread."""

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
        future: Future[Any] = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except Exception as exc:
            future.set_exception(exc)
        return future


def test_no_year_starts_after_one_has_failed() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(), NOW)
    rig.failing.add((run.id, 2026))  # the first one submitted
    service = BacktestService(
        rig.store,
        workers=1,
        max_rss_mb=512,
        clock=lambda: rig.clock,
        executor=lambda _: Inline(),
        run_chunk=rig.chunk,
        coverage=MemoryCoverageReader(spans=SPANS),
    )
    service.drain()
    assert [j.chunk.year for j in rig.jobs] == [2026]
    assert rig.run(run.id).status is BacktestStatus.FAILED


class BrokenAfterCancel(Executor):
    """The process pool once a child is killed: the running futures get the error, and a future
    that was cancelled while queued is never reported to `wait`."""

    def __init__(self, workers: int, kill: Callable[[], object]) -> None:
        self.workers, self.kill = workers, kill
        self.running: list[Future[Any]] = []

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
        future: Future[Any] = Future()
        if len(self.running) < self.workers:
            future.set_running_or_notify_cancel()
            self.running.append(future)
            if len(self.running) == self.workers:
                threading.Timer(0.1, self.die).start()
        return future

    def die(self) -> None:
        self.kill()
        threading.Event().wait(0.1)
        for future in self.running:
            future.set_exception(BrokenProcessPool("a child was killed"))

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:
        pass


def test_a_child_killed_after_a_cancellation_does_not_hang_the_service() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(), NOW)
    service = BacktestService(
        rig.store,
        workers=2,
        max_rss_mb=512,
        clock=lambda: rig.clock,
        executor=lambda n: BrokenAfterCancel(n, lambda: rig.store.cancel(ALICE, run.id, NOW)),
        heartbeat=0.01,
        coverage=MemoryCoverageReader(spans=SPANS),
    )
    drain = threading.Thread(target=service.drain, daemon=True)
    drain.start()
    drain.join(10)
    assert not drain.is_alive()
    assert rig.run(run.id).status is BacktestStatus.CANCELLED


def test_attempts_that_finish_a_year_do_not_count_against_the_run() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(date(2018, 1, 1), date(2026, 12, 1)), NOW)
    done: dict[int, int] = {}

    def two_years_then_killed(job: ChunkJob) -> dict[str, Any]:
        done[job.attempt] = done.get(job.attempt, 0) + 1
        if done[job.attempt] > 2:
            raise BrokenProcessPool("redeployed")
        return rig.chunk(job)

    for i in range(6):
        rig.clock = NOW + timedelta(minutes=11 * i)
        rig.service(workers=1, run_chunk=two_years_then_killed).drain()
    finished = rig.run(run.id)
    assert (finished.status, finished.attempts) == (BacktestStatus.SUCCEEDED, 5)


def test_a_permanent_failure_of_the_machinery_is_named() -> None:
    rig = Rig()
    run = rig.store.create(ALICE, new_run(date(2025, 1, 1)), NOW)

    def refused(job: ChunkJob) -> dict[str, Any]:
        raise InfrastructureError("StorageError: HTTP 403")

    for i in range(4):
        rig.clock = NOW + timedelta(minutes=11 * i)
        rig.service(run_chunk=refused).drain()
    failed = rig.run(run.id)
    assert failed.status is BacktestStatus.FAILED
    assert failed.error is not None
    assert "3 times in a row" in failed.error
    assert failed.error.endswith("HTTP 403")


def test_the_service_records_how_many_years_it_replays_at_once() -> None:
    rig = Rig()
    rig.service(workers=12).drain()
    assert rig.store.workers == 8  # the CPUs


def test_a_child_hands_its_replay_the_cancellation_check(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig()
    monkeypatch.setattr(service_module, "cancel_check", partial(cancel_check, every=0))
    rig.store.create(ALICE, new_run(START.date(), START.date() + timedelta(days=1)), NOW)
    claimed = rig.store.claim(NOW, ENGINE_VERSION)
    assert claimed is not None
    analysis = {"data": {"timeframes": ["1h"]}, "backtest": {"warmup_days": 1, "runout_days": 0}}
    claimed = replace(claimed, analysis_settings=analysis)
    chunks = plan_chunks(claimed.start, claimed.end, BacktestSettings(warmup_days=1))
    rig.store.ensure_chunks(ALICE, claimed.id, claimed.attempts, chunks, ENGINE_VERSION)
    (job,) = chunk_jobs(claimed, chunks, 4096)
    rig.store.cancel(ALICE, claimed.id, NOW)
    with pytest.raises(RunStopped):
        replay_year(job, rig.store, lambda: replay_sources(synthetic_store()))
    assert rig.store.trades == {}


class Scoring:
    """A replayed year with scoring data, and where it is kept."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.rig = Rig()
        self.storage = MemoryStorage()
        self.replays = 0

        def replay(job: ChunkJob, sources: object, **_: Any) -> ChunkOutput:
            self.replays += 1
            recorder = FeatureRecorder()
            return ChunkOutput((), (), COUNTED, recorder.finish())

        self.job = replace(child(monkeypatch, self.rig, replay), features=True)

    def files(self) -> FeatureFiles:
        return FeatureFiles(self.storage, self.rig.store)

    def run(self) -> None:
        replay_year(self.job, self.rig.store, lambda: None, self.files)  # type: ignore[arg-type, return-value]


def test_a_year_keeps_its_scoring_data(monkeypatch: pytest.MonkeyPatch) -> None:
    scoring = Scoring(monkeypatch)
    scoring.run()
    (row,) = scoring.rig.store.features.values()
    assert list(scoring.storage.objects) == [row.object_path]
    assert row.object_path.startswith(f"runs/{scoring.job.run_id}/2025.")


@pytest.mark.parametrize("broken", ["upload", "setup"])
def test_a_failed_upload_never_costs_a_replayed_year(
    monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    scoring = Scoring(monkeypatch)
    if broken == "upload":
        scoring.storage.fail_puts = 1
    else:

        def none() -> FeatureFiles:
            raise StorageError("SUPABASE_URL must be set")

        scoring.files = none  # type: ignore[method-assign]
    scoring.run()
    assert scoring.replays == 1
    assert scoring.rig.store.chunks[(scoring.job.run_id, 2025)].status is ChunkStatus.SUCCEEDED
    assert scoring.rig.store.features == {}


def test_a_redone_year_drops_the_old_scoring_data(monkeypatch: pytest.MonkeyPatch) -> None:
    scoring = Scoring(monkeypatch)
    scoring.run()
    scoring.storage.fail_puts = 1
    scoring.run()  # redone, and the new upload fails: the old file must not stand for it
    assert scoring.rig.store.features == {}
    assert scoring.storage.objects == {}


def test_a_finished_run_prunes_older_scoring_data() -> None:
    rig = Rig()
    pruned: list[uuid.UUID] = []

    class Pruner:
        def prune(self, user_id: uuid.UUID) -> None:
            pruned.append(user_id)
            raise StorageError("gone")  # costs nothing

    service = rig.service()
    service._features = Pruner  # type: ignore[assignment]
    kept = rig.store.create(ALICE, replace(new_run(), request={"features": True}), NOW)
    plain = rig.store.create(BOB, new_run(), NOW)
    service.drain()
    assert pruned == [ALICE]
    assert [rig.run(r.id).status for r in (kept, plain)] == [BacktestStatus.SUCCEEDED] * 2
    assert all(j.features == (j.run_id == kept.id) for j in rig.jobs)


def test_a_run_that_ends_badly_still_prunes_scoring_data(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig()
    pruned: list[uuid.UUID] = []

    class Pruner:
        def prune(self, user_id: uuid.UUID) -> None:
            pruned.append(user_id)

    service = rig.service()
    service._features = Pruner  # type: ignore[assignment]

    def broken(run: RunRow) -> None:
        raise ValueError("boom")

    monkeypatch.setattr(service, "execute", broken)
    run = rig.store.create(ALICE, replace(new_run(), request={"features": True}), NOW)
    service.drain()
    assert rig.run(run.id).status is BacktestStatus.FAILED
    assert pruned == [ALICE]
