"""Integration tests for PostgresBacktestStore. They need a database with the migrations applied:
set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped. The pool holds one
connection, so a method that took a second one while holding the first would time out here."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg_pool import ConnectionPool

from swellchart.backtest import metrics
from swellchart.backtest import service as service_module
from swellchart.backtest import store as store_module
from swellchart.backtest.coverage import PostgresCoverageReader
from swellchart.backtest.model import (
    ChunkJob,
    ChunkOutput,
    ChunkSpec,
    NewRun,
    ScenarioOutcome,
    TradeResult,
)
from swellchart.backtest.service import BacktestService, is_infrastructure, replay_year
from swellchart.backtest.store import ActiveRunExists, PostgresBacktestStore
from swellchart.domain import (
    BacktestStatus,
    ChunkStatus,
    Degree,
    Direction,
    Pattern,
    ScenarioEnd,
    Timeframe,
    TradeOutcome,
)
from tests.test_backtest_simulate import trade

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
COUNTED = {"covered_days": 0.0, "missing_minutes": {}}
SPEC = ChunkSpec(
    2024,
    datetime(2024, 1, 1, tzinfo=UTC),
    datetime(2025, 1, 1, tzinfo=UTC),
    datetime(2023, 1, 1, tzinfo=UTC),
)


@dataclass
class Rig:
    pool: ConnectionPool
    store: PostgresBacktestStore
    alice: UUID
    bob: UUID
    spot: int
    perp: int

    def new(self) -> NewRun:
        return NewRun(
            self.spot,
            self.perp,
            date(2024, 1, 1),
            date(2025, 1, 1),
            10_000,
            {"a": 1},
            {"risk": {}},
            "test",
        )

    def events(self, user: UUID) -> list[tuple[str, str, dict[str, Any]]]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "select type, ref_id, payload from event where user_id = %s order by id", [user]
            ).fetchall()
        return [(r[0], r[1], r[2]) for r in rows]

    def kinds(self, user: UUID) -> list[str]:
        return [p["kind"] for _, _, p in self.events(user)]


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=5, open=True) as pool:
        yield pool


@pytest.fixture
def rig(pool: ConnectionPool) -> Iterator[Rig]:
    tag = uuid4().hex[:8]
    users = (uuid4(), uuid4())
    instruments: list[int] = []
    with pool.connection() as conn:
        # Another test's queued run would be claimed first.
        conn.execute("delete from backtest_run")
        for user_id in users:
            conn.execute(
                "insert into auth.users (id, instance_id, aud, role, email) "
                "values (%s, '00000000-0000-0000-0000-000000000000', 'authenticated', "
                "'authenticated', %s)",
                [user_id, f"{user_id}@example.test"],
            )
            conn.execute(
                "insert into private.app_user (user_id, role, must_change_password) "
                "values (%s, 'trader', false)",
                [user_id],
            )
        for kind in ("spot", "perp"):
            row = conn.execute(
                "insert into instrument (symbol, venue, kind, tick_size) "
                "values (%s, 'test', %s, 0.1) returning id",
                [f"BT{tag}", kind],
            ).fetchone()
            assert row is not None
            instruments.append(row[0])
    yield Rig(pool, PostgresBacktestStore(pool), *users, *instruments)
    with pool.connection() as conn:
        conn.execute("delete from auth.users where id = any(%s)", [list(users)])
        conn.execute("delete from instrument where id = any(%s)", [instruments])


def test_one_active_run_per_user_and_runs_are_private(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    assert run.status is BacktestStatus.QUEUED
    assert run.instrument.endswith("@test-spot")
    assert run.plan_instrument.endswith("@test-perp")
    with pytest.raises(ActiveRunExists):
        rig.store.create(rig.alice, rig.new(), NOW)
    other = rig.store.create(rig.bob, rig.new(), NOW + timedelta(seconds=1))
    assert rig.store.get(rig.bob, run.id) is None
    assert [r.id for r in rig.store.list_runs(rig.bob, 10)] == [other.id]
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert got[0] == run
    assert rig.kinds(rig.alice) == ["queued"]


def test_claim_is_fifo_and_skips_locked_rows(rig: Rig) -> None:
    first = rig.store.create(rig.alice, rig.new(), NOW)
    second = rig.store.create(rig.bob, rig.new(), NOW + timedelta(seconds=1))
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=5, open=True) as other:
        with rig.pool.connection() as conn, conn.transaction():
            conn.execute("select id from backtest_run where id = %s for update", [first.id])
            skipped = PostgresBacktestStore(other).claim(NOW, "v2")
        assert skipped is not None
        assert skipped.id == second.id
    claimed = rig.store.claim(NOW, "v2")
    assert claimed is not None
    assert (claimed.id, claimed.status, claimed.attempts) == (first.id, "running", 1)
    assert claimed.engine_version == "v2"
    assert rig.store.claim(NOW, "v2") is None
    assert rig.kinds(rig.alice) == ["queued", "started"]
    rig.store.heartbeat(rig.alice, first.id, 1, NOW + timedelta(minutes=1))
    got = rig.store.get(rig.alice, first.id)
    assert got is not None
    assert got[0].heartbeat_at == NOW + timedelta(minutes=1)


def results() -> tuple[tuple[TradeResult, ...], tuple[ScenarioOutcome, ...]]:
    at = datetime(2024, 3, 1, tzinfo=UTC)
    hour = timedelta(hours=1)
    closed = TradeResult(
        trade(plan_id=2, made_at=at, window_end=at + hour, entry=100.00000000000001),
        TradeOutcome.TARGET,
        at,
        at + hour,
        112.0,
        2.320261,
        0.1,
        23.7,
        None,
    )
    still = TradeResult(
        trade(plan_id=1, made_at=at, window_end=at + hour, scenario_rank=None),
        TradeOutcome.OPEN,
        at,
        None,
        None,
        None,
        0.0,
        None,
        0.5,
    )
    count = ScenarioOutcome(
        "s1",
        Timeframe.H1,
        Degree.MINOR,
        Pattern.IMPULSE,
        Direction.UP,
        at,
        at,
        0.4,
        1,
        at + hour,
        None,
        None,
        ScenarioEnd.DROPPED,
        at + hour,
        False,
    )
    return (still, closed), (count,)


def test_chunks_save_replace_and_report(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "test")
    (chunk,) = rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test") or []
    assert chunk.status is ChunkStatus.PENDING
    rig.store.chunk_failed(rig.alice, run.id, 1, 2024, "boom", NOW)
    (chunk,) = rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test") or []
    assert (chunk.status, chunk.error) == (ChunkStatus.PENDING, None)
    rig.store.chunk_progress(rig.alice, run.id, 1, 2024, 0.5, NOW)
    trades, scenarios = results()
    out = ChunkOutput(trades, scenarios, {"seconds": 1.0})
    rig.store.save_chunk(rig.alice, run.id, 1, 2024, out, "test", NOW)
    rig.store.save_chunk(
        rig.alice, run.id, 1, 2024, out, "test", NOW
    )  # redone: replaced, not added
    inputs = rig.store.report_inputs(rig.alice, run.id, 1)
    assert inputs is not None
    assert (inputs.trades, inputs.scenarios) == (list(trades), list(scenarios))
    assert rig.store.report_inputs(rig.bob, run.id, 1) is None
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert (got[0].chunks_total, got[0].chunks_done) == (1, 1)
    assert got[1][0].summary == {"seconds": 1.0}
    (kept,) = rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test") or []
    assert kept.status is ChunkStatus.SUCCEEDED
    rig.store.finish(rig.alice, run.id, 1, {"version": 1}, NOW)
    rig.store.fail(rig.alice, run.id, 1, "too late", NOW)  # compare-and-set from running only
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert (got[0].status, got[0].report) == (BacktestStatus.SUCCEEDED, {"version": 1})
    assert rig.kinds(rig.alice) == [
        "queued",
        "started",
        "progress",
        "chunk",
        "chunk",
        "succeeded",
    ]
    assert {(t, ref) for t, ref, _ in rig.events(rig.alice)} == {("backtest", str(run.id))}


def test_closed_trades_of_a_finished_run_in_exit_order(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "test")
    rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test")
    (closed, still), scenarios = results()
    assert closed.exit_at is not None
    later = replace(
        closed,
        trade=replace(closed.trade, plan_id=5),
        exit_at=closed.exit_at + timedelta(hours=1),
        r=-1.0,
        outcome=TradeOutcome.STOP,
    )
    tie = replace(closed, trade=replace(closed.trade, plan_id=3), r=1.0)
    expired = replace(
        still, trade=replace(still.trade, plan_id=4), outcome=TradeOutcome.EXPIRED, filled_at=None
    )
    out = ChunkOutput((later, tie, closed, still, expired), scenarios, {})
    rig.store.save_chunk(rig.alice, run.id, 1, 2024, out, "test", NOW)
    assert rig.store.closed_trades(rig.alice, run.id) is None  # not finished yet
    rig.store.finish(rig.alice, run.id, 1, {"version": 2}, NOW)
    found = rig.store.closed_trades(rig.alice, run.id)
    assert found is not None
    assert [(t.exit_at, t.r) for t in found] == [
        (closed.exit_at, pytest.approx(closed.r)),  # plan 2
        (closed.exit_at, 1.0),  # plan 3
        (later.exit_at, -1.0),
    ]
    assert (found[0].setup_type, found[0].timeframe, found[0].proxy) == (
        closed.trade.setup_type,
        closed.trade.timeframe,
        closed.trade.proxy,
    )
    assert rig.store.closed_trades(rig.bob, run.id) is None
    assert rig.store.closed_trades(rig.alice, run.id + 1000) is None


def test_a_long_error_is_cut(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "test")
    rig.store.fail(rig.alice, run.id, 1, "x" * 3000, NOW)
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert got[0].error is not None
    assert len(got[0].error) == 2000


def test_stale_runs_are_requeued_then_failed(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "test")
    rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test")
    rig.store.chunk_progress(rig.alice, run.id, 1, 2024, 0.5, NOW)
    stale = timedelta(minutes=10)
    assert rig.store.recover_stale(NOW + timedelta(minutes=5), stale, 2) == 0
    assert rig.store.recover_stale(NOW + timedelta(minutes=11), stale, 2) == 1
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert (got[0].status, got[1][0].status) == (BacktestStatus.QUEUED, ChunkStatus.PENDING)
    rig.store.claim(NOW + timedelta(minutes=12), "test")
    assert rig.store.recover_stale(NOW + timedelta(minutes=30), stale, 2) == 1
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert got[0].status is BacktestStatus.FAILED
    assert rig.kinds(rig.alice)[-1] == "failed"


def test_removing_the_user_removes_everything(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "test")
    rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test")
    trades, scenarios = results()
    rig.store.save_chunk(
        rig.alice, run.id, 1, 2024, ChunkOutput(trades, scenarios, {}), "test", NOW
    )
    with rig.pool.connection() as conn:
        conn.execute("delete from auth.users where id = %s", [rig.alice])
        for table in ("backtest_run", "backtest_chunk", "backtest_trade", "backtest_scenario"):
            row = conn.execute(
                f"select count(*) from {table} where user_id = %s",  # noqa: S608
                [rig.alice],
            ).fetchone()
            assert row == (0,), table


def test_cancelling_is_for_the_owner_or_an_admin(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "test")
    rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test")
    assert rig.store.cancel(rig.bob, run.id, NOW) is None
    assert rig.store.status(rig.bob, run.id, 1) is None
    assert rig.store.cancel(rig.bob, run.id, NOW, any_user=True) == (
        True,
        BacktestStatus.CANCELLED,
    )
    assert rig.store.cancel(rig.alice, run.id, NOW) == (False, BacktestStatus.CANCELLED)
    assert rig.store.status(rig.alice, run.id, 1) is BacktestStatus.CANCELLED
    # A worker that is still running can no longer change the run or its years.
    trades, scenarios = results()
    rig.store.chunk_progress(rig.alice, run.id, 1, 2024, 0.5, NOW)
    rig.store.save_chunk(
        rig.alice, run.id, 1, 2024, ChunkOutput(trades, scenarios, {}), "test", NOW
    )
    rig.store.fail(rig.alice, run.id, 1, "late", NOW)
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert (got[0].status, got[1][0].status) == (BacktestStatus.CANCELLED, ChunkStatus.FAILED)
    with rig.pool.connection() as conn:
        rows = conn.execute("select count(*) from backtest_trade where run_id = %s", [run.id])
        assert rows.fetchone() == (0,)
    assert rig.kinds(rig.alice)[-1] == "cancelled"
    # The member may queue again.
    rig.store.create(rig.alice, rig.new(), NOW)


def test_another_engines_years_are_redone(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "old")
    rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "old")
    rig.store.save_chunk(rig.alice, run.id, 1, 2024, ChunkOutput((), (), {}), "old", NOW)
    (kept,) = rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "old") or []
    assert (kept.status, kept.engine_version) == (ChunkStatus.SUCCEEDED, "old")
    (redo,) = rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "new") or []
    assert (redo.status, redo.engine_version, redo.summary) == (ChunkStatus.PENDING, None, None)
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert got[0].chunks_done == 0


def test_a_failed_run_leaves_no_year_running_and_the_list_is_light(rig: Rig) -> None:
    new = replace(rig.new(), request={"requested_start": "2018-01-01"})
    run = rig.store.create(rig.alice, new, NOW)
    rig.store.claim(NOW, "test")
    rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test")
    rig.store.chunk_progress(rig.alice, run.id, 1, 2024, 0.5, NOW)
    rig.store.fail(rig.alice, run.id, 1, "boom", NOW)
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert got[1][0].status is ChunkStatus.FAILED
    assert got[0].analysis_settings == {"a": 1}
    (listed,) = rig.store.list_runs(rig.alice, 10)
    assert (listed.analysis_settings, listed.user_settings, listed.report) == ({}, {}, None)
    assert listed.request == {"requested_start": "2018-01-01"}


def test_coverage_reads_postgres_and_the_archive(rig: Rig) -> None:
    with rig.pool.connection() as conn:
        key = conn.execute("select key from instrument where id = %s", [rig.spot]).fetchone()
        assert key is not None
        for at in ("2025-01-31 23:59+00", "2025-03-01 00:00+00", "2025-03-05 12:00+00"):
            conn.execute(
                "insert into candle (instrument_id, tf, ts_open, o, h, l, c, v) "
                "values (%s, '1m', %s, 1, 1, 1, 1, 1)",
                [rig.spot, at],
            )
    spans = PostgresCoverageReader(rig.pool).minute_spans(key[0])
    assert [(s.month, s.first.day, s.last) for s in spans] == [
        (date(2025, 1, 1), 31, datetime(2025, 2, 1, tzinfo=UTC)),
        (date(2025, 3, 1), 1, datetime(2025, 3, 5, 12, 1, tzinfo=UTC)),
    ]
    assert PostgresCoverageReader(rig.pool).minute_spans("NOPE@x-spot") == []
    with rig.pool.connection() as conn:
        conn.execute("delete from candle where instrument_id = %s", [rig.spot])


def taken_over(rig: Rig, run_id: int) -> None:
    later = NOW + timedelta(minutes=30)
    assert rig.store.recover_stale(later, timedelta(minutes=10), 3) == 1
    claimed = rig.store.claim(later, "new")
    assert claimed is not None
    assert (claimed.id, claimed.attempts) == (run_id, 2)


def test_every_write_of_an_overtaken_runner_is_refused(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "old")
    rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "old")
    taken_over(rig, run.id)
    trades, scenarios = results()
    out = ChunkOutput(trades, scenarios, {})
    assert rig.store.status(rig.alice, run.id, 1) is None
    assert rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "old") is None
    assert rig.store.report_inputs(rig.alice, run.id, 1) is None
    rig.store.heartbeat(rig.alice, run.id, 1, NOW + timedelta(days=1))
    rig.store.chunk_progress(rig.alice, run.id, 1, 2024, 0.5, NOW)
    rig.store.chunk_failed(rig.alice, run.id, 1, 2024, "boom", NOW)
    rig.store.save_chunk(rig.alice, run.id, 1, 2024, out, "old", NOW)
    rig.store.interrupted(rig.alice, run.id, 1, "mine")
    rig.store.finish(rig.alice, run.id, 1, {"version": 1}, NOW)
    rig.store.fail(rig.alice, run.id, 1, "late", NOW)
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert got[0].status is BacktestStatus.RUNNING
    assert got[0].heartbeat_at == NOW + timedelta(minutes=30)
    assert (got[1][0].status, got[1][0].error) == (ChunkStatus.PENDING, None)
    inputs = rig.store.report_inputs(rig.alice, run.id, 2)
    assert inputs is not None
    assert inputs.trades == []
    with rig.pool.connection() as conn:
        row = conn.execute(
            "select last_interruption from backtest_run where id = %s", [run.id]
        ).fetchone()
        assert row == (None,)


def test_two_runners_on_one_run(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """A sleeps past the stale limit; B takes the run over. A's year arrives while B replays and
    again while B writes its report."""
    assert URL is not None
    new = replace(rig.new(), start=date(2024, 6, 1), end=date(2025, 2, 1), analysis_settings={})
    run = rig.store.create(rig.alice, new, NOW)
    a_started, a_may_finish = threading.Event(), threading.Event()
    trades, scenarios = results()

    def replay(job: ChunkJob, sources: object, **_: Any) -> ChunkOutput:
        if job.attempt == 1:
            a_started.set()
            assert a_may_finish.wait(20)
            return ChunkOutput(trades, scenarios, {"by": "A", **COUNTED})
        return ChunkOutput((), (), {"by": "B", **COUNTED})

    monkeypatch.setattr(service_module, "run_chunk", replay)
    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    with ConnectionPool(URL, min_size=1, max_size=2, timeout=10, open=True) as other:
        stores = PostgresBacktestStore(other), PostgresBacktestStore(rig.pool)
        jobs: list[ChunkJob] = []

        def runner(store: PostgresBacktestStore, clock: datetime) -> BacktestService:
            def chunk(job: ChunkJob) -> dict[str, Any]:
                jobs.append(job)
                return replay_year(job, store, lambda: None)  # type: ignore[arg-type, return-value]

            return BacktestService(
                store,
                workers=1,
                max_rss_mb=512,
                clock=lambda: clock,
                executor=lambda n: ThreadPoolExecutor(n),
                run_chunk=chunk,
                coverage=PostgresCoverageReader(store._pool()),
            )

        a = runner(stores[0], NOW)
        sleeping = threading.Thread(target=a.drain, daemon=True)
        sleeping.start()
        assert a_started.wait(20)

        build = metrics.build_report

        def while_b_reports(**kw: Any) -> dict[str, Any]:
            a_may_finish.set()  # between B's read and B's write
            sleeping.join(20)
            assert not sleeping.is_alive()
            return build(**kw)

        monkeypatch.setattr(service_module, "build_report", while_b_reports)
        b = runner(stores[1], NOW + timedelta(minutes=30))
        b.drain()

    assert (a.failed, a.interrupted, b.failed, b.interrupted) == (0, 0, 0, 0)
    assert [(j.attempt, j.chunk.year) for j in jobs] == [(1, 2025), (2, 2025), (2, 2024)]
    inputs = rig.store.get(rig.alice, run.id)
    assert inputs is not None
    finished, chunks = inputs
    assert finished.status is BacktestStatus.SUCCEEDED
    assert [c.summary["by"] for c in chunks if c.summary is not None] == ["B", "B"]
    assert finished.report is not None
    assert finished.report["plans"]["all"]["plans"] == 0
    with rig.pool.connection() as conn:
        row = conn.execute("select count(*) from backtest_trade where run_id = %s", [run.id])
        assert row.fetchone() == (0,)


def test_a_late_progress_write_cannot_reopen_a_cancelled_year(rig: Rig) -> None:
    assert URL is not None
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "test")
    rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test")
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=10, open=True) as other:
        late = threading.Thread(
            target=PostgresBacktestStore(other).chunk_progress,
            args=(rig.alice, run.id, 1, 2024, 0.5, NOW),
        )
        with rig.pool.connection() as conn, conn.transaction():
            # A cancellation, not yet committed, as the progress write arrives.
            conn.execute(
                "update backtest_run set status = 'cancelled', finished_at = now() where id = %s",
                [run.id],
            )
            conn.execute("update backtest_chunk set status = 'failed' where run_id = %s", [run.id])
            late.start()
            time.sleep(0.5)
        late.join(10)
    assert rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test") is None
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert got[1][0].status is ChunkStatus.FAILED


def test_a_finished_year_restarts_the_count_and_the_last_error_is_kept(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    stale = timedelta(minutes=10)
    for attempt in range(1, 5):
        at = NOW + timedelta(hours=attempt)
        rig.store.claim(at, "test")
        rig.store.ensure_chunks(rig.alice, run.id, attempt, [SPEC], "test")
        if attempt == 2:  # this attempt finishes a year before it dies
            rig.store.save_chunk(
                rig.alice, run.id, attempt, 2024, ChunkOutput((), (), {}), "test", at
            )
        rig.store.interrupted(rig.alice, run.id, attempt, "StorageError: HTTP 403")
        assert rig.store.recover_stale(at + timedelta(minutes=30), stale, 3) == 1
        got = rig.store.get(rig.alice, run.id)
        assert got is not None
        assert got[0].status is BacktestStatus.QUEUED
    rig.store.claim(NOW + timedelta(hours=9), "test")
    assert rig.store.recover_stale(NOW + timedelta(hours=10), stale, 3) == 1
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert got[0].error == (
        "The backtest service stopped 3 times in a row without finishing a year"
        ". Last recorded error, from attempt 4 of 5: StorageError: HTTP 403"
    )


def test_the_service_row_is_one(rig: Rig) -> None:
    rig.store.record_service(4, NOW)
    rig.store.record_service(2, NOW + timedelta(minutes=5))
    assert rig.store.service_workers() == 2


def test_a_month_partly_archived_is_one_span(rig: Rig) -> None:
    """A month partly archived, with those rows not yet all deleted from Postgres."""
    with rig.pool.connection() as conn:
        key = conn.execute("select key from instrument where id = %s", [rig.spot]).fetchone()
        assert key is not None
        for minute in (0, 1, 5, 9):
            conn.execute(
                "insert into candle (instrument_id, tf, ts_open, o, h, l, c, v) "
                "values (%s, '1m', %s, 1, 1, 1, 1, 1)",
                [rig.spot, datetime(2025, 4, 1, 0, minute, tzinfo=UTC)],
            )
        conn.execute(
            "insert into candle_archive (instrument_id, month, object_path, row_count, first_ts, "
            "last_ts, byte_size, file_sha256, content_sha256, verified_at) values "
            "(%s, '2025-04-01', %s, 3, '2025-04-01 00:00+00', '2025-04-01 00:05+00', 1, "
            "%s, %s, now())",
            [rig.spot, f"1m/t{rig.spot}/2025/2025-04.{'b' * 16}.parquet", "a" * 64, "b" * 64],
        )
    (span,) = PostgresCoverageReader(rig.pool).minute_spans(key[0])
    april = datetime(2025, 4, 1, tzinfo=UTC)
    assert (span.first, span.last) == (april, april + timedelta(minutes=10))
    with rig.pool.connection() as conn:
        conn.execute("delete from candle_archive where instrument_id = %s", [rig.spot])
        conn.execute("delete from candle where instrument_id = %s", [rig.spot])


def test_the_last_error_names_the_attempt_it_came_from(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    stale = timedelta(minutes=10)
    for attempt in (1, 2, 3):
        rig.store.claim(NOW + timedelta(hours=attempt), "test")
        if attempt == 1:
            rig.store.interrupted(rig.alice, run.id, 1, "StorageError: HTTP 403")
        rig.store.recover_stale(NOW + timedelta(hours=attempt, minutes=30), stale, 3)
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert got[0].error is not None
    assert got[0].error.endswith(
        ". Last recorded error, from attempt 1 of 3: StorageError: HTTP 403"
    )


@pytest.fixture
def other() -> Iterator[psycopg.Connection[Any]]:
    """A second connection, to hold locks or to look at them."""
    assert URL is not None
    with psycopg.connect(URL) as conn:
        yield conn


LOCK_RUN = "select 1 from backtest_run where id = %s for update"


@pytest.mark.parametrize("held", ["run", "member"])
def test_a_locked_run_does_not_hold_up_the_queue(
    rig: Rig, other: psycopg.Connection[Any], held: str
) -> None:
    stale = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "test")
    waiting = rig.store.create(rig.bob, rig.new(), NOW + timedelta(seconds=1))
    if held == "run":  # a runner that froze in the middle of a write
        other.execute(LOCK_RUN, [stale.id])
    else:  # the member is being removed
        other.execute("select 1 from private.app_user where user_id = %s for update", [rig.alice])
    with rig.pool.connection() as conn:
        conn.execute("set lock_timeout = '3s'")  # so a wait fails rather than hangs
    try:
        later = NOW + timedelta(hours=1)
        assert rig.store.recover_stale(later, timedelta(minutes=10), 3) == 0
        claimed = rig.store.claim(later, "test")
        assert claimed is not None
        assert claimed.id == waiting.id
        other.rollback()
        assert rig.store.recover_stale(later, timedelta(minutes=10), 3) == 1
    finally:
        with rig.pool.connection() as conn:
            conn.execute("reset lock_timeout")


def lockable(other: psycopg.Connection[Any], run_id: int) -> bool:
    try:
        other.execute(f"{LOCK_RUN} nowait", [run_id])
    except psycopg.errors.LockNotAvailable:
        return False
    finally:
        other.rollback()
    return True


def test_a_runner_that_freezes_between_statements_loses_its_lock(
    rig: Rig, other: psycopg.Connection[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "test")
    rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test")
    monkeypatch.setattr(store_module, "IDLE_TIMEOUT", "200ms")
    own = store_module._own
    held: list[bool] = []

    def freeze(*args: Any) -> bool:
        owned = own(*args)
        held.append(lockable(other, run.id))
        time.sleep(1)
        held.append(lockable(other, run.id))
        return owned

    monkeypatch.setattr(store_module, "_own", freeze)
    with pytest.raises(psycopg.Error) as raised:
        rig.store.save_chunk(rig.alice, run.id, 1, 2024, ChunkOutput((), (), {}), "test", NOW)
    assert held == [False, True]
    assert is_infrastructure(raised.value)  # the year is replayed again, the run does not fail


def test_a_freeze_while_the_rows_are_sent_holds_no_lock(
    rig: Rig, other: psycopg.Connection[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """In the middle of a COPY the server does not count a silent runner as idle."""
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "test")
    rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test")
    write_row = psycopg.Copy.write_row
    free: list[bool] = []

    def freeze(copy: psycopg.Copy, row: Any) -> None:
        free.append(lockable(other, run.id))
        write_row(copy, row)

    monkeypatch.setattr(psycopg.Copy, "write_row", freeze)
    trades, scenarios = results()
    rig.store.save_chunk(
        rig.alice, run.id, 1, 2024, ChunkOutput(trades, scenarios, {}), "test", NOW
    )
    assert set(free) == {True}
    inputs = rig.store.report_inputs(rig.alice, run.id, 1)
    assert inputs is not None
    assert (len(inputs.trades), len(inputs.scenarios)) == (len(trades), len(scenarios))


@pytest.mark.parametrize(
    "write", ["claim", "recover", "cancel", "progress", "save", "finish", "fail"]
)
def test_removing_the_member_during_a_write_does_not_deadlock(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, write: str
) -> None:
    assert URL is not None
    run = rig.store.create(rig.alice, rig.new(), NOW)
    if write != "claim":
        rig.store.claim(NOW, "test")
        rig.store.ensure_chunks(rig.alice, run.id, 1, [SPEC], "test")
    later = NOW + timedelta(hours=1)
    writes: dict[str, Callable[[], object]] = {
        "claim": lambda: rig.store.claim(later, "test"),
        "recover": lambda: rig.store.recover_stale(later, timedelta(minutes=10), 1),
        "cancel": lambda: rig.store.cancel(rig.alice, run.id, later),
        "progress": lambda: rig.store.chunk_progress(rig.alice, run.id, 1, 2024, 0.5, later),
        "save": lambda: rig.store.save_chunk(
            rig.alice, run.id, 1, 2024, ChunkOutput((), (), {}), "test", later
        ),
        "finish": lambda: rig.store.finish(rig.alice, run.id, 1, {}, later),
        "fail": lambda: rig.store.fail(rig.alice, run.id, 1, "broke", later),
    }
    event = store_module._event
    locked = threading.Event()

    def slow_event(*args: Any, **payload: Any) -> None:
        locked.set()
        time.sleep(0.3)  # the removal arrives while the write holds its locks
        event(*args, **payload)

    monkeypatch.setattr(store_module, "_event", slow_event)

    def remove() -> None:
        assert locked.wait(5)
        with psycopg.connect(URL) as conn:
            conn.execute("delete from auth.users where id = %s", [rig.alice])

    with ThreadPoolExecutor(2) as threads:
        both: list[Future[object]] = [threads.submit(writes[write]), threads.submit(remove)]
        for done in both:
            done.result(timeout=20)
