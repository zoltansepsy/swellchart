"""Integration tests for PostgresBacktestStore. They need a database with the migrations applied:
set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped. The pool holds one
connection, so a method that took a second one while holding the first would time out here."""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.backtest.coverage import PostgresCoverageReader
from swellchart.backtest.model import ChunkOutput, ChunkSpec, NewRun, ScenarioOutcome, TradeResult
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
    rig.store.heartbeat(rig.alice, first.id, NOW + timedelta(minutes=1))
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
    (chunk,) = rig.store.ensure_chunks(rig.alice, run.id, [SPEC], "test")
    assert chunk.status is ChunkStatus.PENDING
    rig.store.chunk_failed(rig.alice, run.id, 2024, "boom", NOW)
    (chunk,) = rig.store.ensure_chunks(rig.alice, run.id, [SPEC], "test")
    assert (chunk.status, chunk.error) == (ChunkStatus.PENDING, None)
    rig.store.chunk_progress(rig.alice, run.id, 2024, 0.5, NOW)
    trades, scenarios = results()
    out = ChunkOutput(trades, scenarios, {"seconds": 1.0})
    rig.store.save_chunk(rig.alice, run.id, 2024, out, "test", NOW)
    rig.store.save_chunk(rig.alice, run.id, 2024, out, "test", NOW)  # redone: replaced, not added
    assert rig.store.results(rig.alice, run.id) == (list(trades), list(scenarios))
    assert rig.store.results(rig.bob, run.id) == ([], [])
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert (got[0].chunks_total, got[0].chunks_done) == (1, 1)
    assert got[1][0].summary == {"seconds": 1.0}
    (kept,) = rig.store.ensure_chunks(rig.alice, run.id, [SPEC], "test")
    assert kept.status is ChunkStatus.SUCCEEDED
    rig.store.finish(rig.alice, run.id, {"version": 1}, NOW)
    rig.store.fail(rig.alice, run.id, "too late", NOW)  # compare-and-set from running only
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


def test_a_long_error_is_cut(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "test")
    rig.store.fail(rig.alice, run.id, "x" * 3000, NOW)
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert got[0].error is not None
    assert len(got[0].error) == 2000


def test_stale_runs_are_requeued_then_failed(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "test")
    rig.store.ensure_chunks(rig.alice, run.id, [SPEC], "test")
    rig.store.chunk_progress(rig.alice, run.id, 2024, 0.5, NOW)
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
    rig.store.ensure_chunks(rig.alice, run.id, [SPEC], "test")
    trades, scenarios = results()
    rig.store.save_chunk(rig.alice, run.id, 2024, ChunkOutput(trades, scenarios, {}), "test", NOW)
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
    rig.store.ensure_chunks(rig.alice, run.id, [SPEC], "test")
    assert rig.store.cancel(rig.bob, run.id, NOW) is None
    assert rig.store.status(rig.bob, run.id) is None
    assert rig.store.cancel(rig.bob, run.id, NOW, any_user=True) == (
        True,
        BacktestStatus.CANCELLED,
    )
    assert rig.store.cancel(rig.alice, run.id, NOW) == (False, BacktestStatus.CANCELLED)
    assert rig.store.status(rig.alice, run.id) is BacktestStatus.CANCELLED
    # A worker that is still running can no longer change the run or its years.
    trades, scenarios = results()
    rig.store.chunk_progress(rig.alice, run.id, 2024, 0.5, NOW)
    rig.store.save_chunk(rig.alice, run.id, 2024, ChunkOutput(trades, scenarios, {}), "test", NOW)
    rig.store.fail(rig.alice, run.id, "late", NOW)
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert (got[0].status, got[1][0].status) == (BacktestStatus.CANCELLED, ChunkStatus.FAILED)
    assert rig.store.results(rig.alice, run.id) == ([], [])
    assert rig.kinds(rig.alice)[-1] == "cancelled"
    # The member may queue again.
    rig.store.create(rig.alice, rig.new(), NOW)


def test_another_engines_years_are_redone(rig: Rig) -> None:
    run = rig.store.create(rig.alice, rig.new(), NOW)
    rig.store.claim(NOW, "old")
    rig.store.ensure_chunks(rig.alice, run.id, [SPEC], "old")
    rig.store.save_chunk(rig.alice, run.id, 2024, ChunkOutput((), (), {}), "old", NOW)
    (kept,) = rig.store.ensure_chunks(rig.alice, run.id, [SPEC], "old")
    assert (kept.status, kept.engine_version) == (ChunkStatus.SUCCEEDED, "old")
    (redo,) = rig.store.ensure_chunks(rig.alice, run.id, [SPEC], "new")
    assert (redo.status, redo.engine_version, redo.summary) == (ChunkStatus.PENDING, None, None)
    got = rig.store.get(rig.alice, run.id)
    assert got is not None
    assert got[0].chunks_done == 0


def test_a_failed_run_leaves_no_year_running_and_the_list_is_light(rig: Rig) -> None:
    new = replace(rig.new(), request={"requested_start": "2018-01-01"})
    run = rig.store.create(rig.alice, new, NOW)
    rig.store.claim(NOW, "test")
    rig.store.ensure_chunks(rig.alice, run.id, [SPEC], "test")
    rig.store.chunk_progress(rig.alice, run.id, 2024, 0.5, NOW)
    rig.store.fail(rig.alice, run.id, "boom", NOW)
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
