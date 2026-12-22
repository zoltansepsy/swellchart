"""The backtest service against an in-memory store, with a fake chunk in threads."""

from __future__ import annotations

import json
import os
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from swellchart.backtest.__main__ import BacktestCliDeps, main
from swellchart.backtest.model import ChunkJob, ChunkOutput, NewRun, RunRow
from swellchart.backtest.service import BacktestService, _spawn_pool
from swellchart.domain import BacktestStatus, ChunkStatus
from tests.backtest_fakes import ALICE, MemoryBacktestStore
from tests.backtest_fakes import sources as replay_sources
from tests.data_fakes import BINANCE, BYBIT
from tests.test_backtest_replay import START, synthetic_store

BOB = uuid.UUID(int=2)
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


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
        summary = {"bar_closes": 1, "year": job.chunk.year}
        self.store.save_chunk(
            job.user_id, job.run_id, job.chunk.year, ChunkOutput((), (), summary), self.clock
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
    deps = BacktestCliDeps(lambda: rig.store, lambda: pytest.fail("unused"), dict)
    assert main([], deps=lambda: deps) == 0
    # A snapshot that no longer validates fails before any child process starts.
    run = rig.store.create(ALICE, new_run(), NOW)
    rig.store.runs[run.id] = replace(run, analysis_settings={"backtest": {"warmup_days": -1}})
    assert main(["drain", "--once"], deps=lambda: deps) == 1
    assert rig.run(run.id).status is BacktestStatus.FAILED


def test_replay_refuses_a_bad_range_or_instrument(capsys: pytest.CaptureFixture[str]) -> None:
    deps = BacktestCliDeps(
        lambda: pytest.fail("replay writes nothing"), lambda: pytest.fail("unused"), dict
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
        lambda: {"data": {"timeframes": ["1h"]}, "waves": {"beam_width": 20}},
    )
    day = (START + timedelta(days=1)).date()
    args = ["replay", "--start", day.isoformat(), "--end", (day + timedelta(days=1)).isoformat()]
    assert main([*args, "--warmup-days", "1", "--runout-days", "1"], deps=lambda: deps) == 0
    first, report = capsys.readouterr().out.split("\n", 1)
    assert json.loads(first)["year"] == day.year
    covered = json.loads(report)["range"]
    assert (covered["start"], covered["end"]) == (args[2], args[4])
