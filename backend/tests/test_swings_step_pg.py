"""The swings step on Postgres: one pool connection is enough, and the result equals the
in-memory stores'. Needs SWELLCHART_TEST_DATABASE_URL (see the README)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import timedelta
from uuid import uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.frame import Instrument
from swellchart.data.step import LoadBars
from swellchart.data.store import PostgresCandleStore
from swellchart.domain import InstrumentKind, Sensitivity, Timeframe
from swellchart.pipeline import BarClose, Step, run_bar_close
from swellchart.settings import AnalysisSettings
from swellchart.swings.step import DetectSwings, SwingResult
from swellchart.swings.store import MemoryPivotStore, PostgresPivotStore
from tests.data_fakes import BINANCE, T0, MemoryCandleStore, minute_bars
from tests.swing_fakes import close, walk_rows

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

HOUR = timedelta(hours=1)
H1 = Timeframe.H1
CONFIG = AnalysisSettings.from_overrides({"data": {"analysis_lookback_bars": 100}})


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    # One connection: a step that asked for a second one while it held the first would wait for
    # it until the timeout.
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=3, open=True) as pool:
        yield pool


@pytest.fixture
def inst(pool: ConnectionPool) -> Iterator[Instrument]:
    symbol = f"T{uuid4().hex[:10]}"
    with pool.connection() as conn:
        row = conn.execute(
            "insert into instrument (symbol, venue, kind, tick_size) "
            "values (%s, 'test', 'spot', 0.01) returning id, key",
            [symbol],
        ).fetchone()
    assert row is not None
    instrument = Instrument(
        row[0], row[1], symbol, "test", InstrumentKind.SPOT, 0.01, 1, None, True
    )
    yield instrument
    with pool.connection() as conn:
        for table in (
            "candle",
            "candle_change",
            "candle_version",
            "pivot",
            "swing_state",
            "swing_checkpoint",
            "bar_order",
        ):
            conn.execute(f"delete from {table} where instrument_id = %s", [instrument.id])  # noqa: S608
        conn.execute("delete from instrument where id = %s", [instrument.id])


def test_the_step_needs_only_one_pool_connection_and_equals_the_memory_stores(
    pool: ConnectionPool, inst: Instrument
) -> None:
    rows = walk_rows(260, 11)
    bars = minute_bars(T0, rows, tf=H1)
    # The same data for both: 1m bars inside the last two hours exercise MinuteOrder.
    minutes = minute_bars(T0 + 258 * HOUR, [(1000.0, 1010.0, 990.0, 1000.0)] * 120)
    candles = PostgresCandleStore(pool)
    with candles.session() as s:
        s.upsert(inst.id, H1, bars)
        s.upsert(inst.id, Timeframe.M1, minutes)
    memory = MemoryCandleStore()
    with memory.session() as m:
        m.upsert(BINANCE.id, H1, bars)
        m.upsert(BINANCE.id, Timeframe.M1, minutes)
    pg_pivots, mem_pivots = PostgresPivotStore(pool), MemoryPivotStore()
    pg_steps: list[Step] = [LoadBars(candles), DetectSwings(pg_pivots)]
    mem_steps: list[Step] = [LoadBars(memory), DetectSwings(mem_pivots, memory)]

    def run(last: int) -> tuple[SwingResult, SwingResult]:
        a = run_bar_close(BarClose(inst.key, H1, close(last), CONFIG), pg_steps)
        b = run_bar_close(BarClose(BINANCE.key, H1, close(last), CONFIG), mem_steps)
        return a.results["swings"], b.results["swings"]

    for last in (199, 200, 201, 259, 259):  # cold, incremental, a gap, a repeat
        got, expected = run(last)
        for sens in Sensitivity:
            a, b = got.levels[sens], expected.levels[sens]
            assert (a.pivots, a.provisional, a.new_confirmed, a.rebuilt) == (
                b.pivots,
                b.provisional,
                b.new_confirmed,
                b.rebuilt,
            )
    for sens in Sensitivity:
        key = (BINANCE.id, H1, sens)
        read = pg_pivots.read(
            inst.id, H1, sensitivities=[sens], start=None, end=None, confirmed_by=None, limit=10000
        )[sens]
        assert read.pivots == sorted(mem_pivots.pivots[key].values(), key=lambda p: p.ts)


def test_a_revision_behind_the_newest_bar_rebuilds_on_postgres(
    pool: ConnectionPool, inst: Instrument
) -> None:
    rows = walk_rows(200, 12)
    candles = PostgresCandleStore(pool)
    with candles.session() as s:
        s.upsert(inst.id, H1, minute_bars(T0, rows, tf=H1))
    pivots = PostgresPivotStore(pool)
    steps: list[Step] = [LoadBars(candles), DetectSwings(pivots)]
    run_bar_close(BarClose(inst.key, H1, close(199), CONFIG), steps)
    again = run_bar_close(BarClose(inst.key, H1, close(199), CONFIG), steps).results["swings"]
    assert not any(lv.rebuilt for lv in again.levels.values())
    o, h, low, c = rows[120]
    with candles.session() as s:
        s.upsert(inst.id, H1, minute_bars(T0 + 120 * HOUR, [(o, h + 50, low, c)], tf=H1))
    revised = run_bar_close(BarClose(inst.key, H1, close(120), CONFIG), steps).results["swings"]
    assert all(lv.rebuilt for lv in revised.levels.values())
    after = run_bar_close(BarClose(inst.key, H1, close(121), CONFIG), steps).results["swings"]
    assert not any(lv.rebuilt for lv in after.levels.values())


def test_a_revision_resumes_from_a_checkpoint_on_postgres(
    pool: ConnectionPool, inst: Instrument, caplog: pytest.LogCaptureFixture
) -> None:
    rows = walk_rows(300, 13)
    candles = PostgresCandleStore(pool)
    with candles.session() as s:
        s.upsert(inst.id, H1, minute_bars(T0, rows, tf=H1))
    pivots = PostgresPivotStore(pool)
    steps: list[Step] = [LoadBars(candles), DetectSwings(pivots)]
    run_bar_close(BarClose(inst.key, H1, close(299), CONFIG), steps)
    with pool.connection() as conn:
        row = conn.execute(
            "select count(*) from swing_checkpoint where instrument_id = %s", [inst.id]
        ).fetchone()
    assert row is not None
    assert row[0] >= 3 * 10  # a checkpoint per level and UTC day

    o, h, low, c = rows[270]
    rows[270] = (o, h + 60, low, c)
    with candles.session() as s:
        s.upsert(inst.id, H1, minute_bars(T0 + 270 * HOUR, [rows[270]], tf=H1))
    with caplog.at_level("INFO"):
        revised = run_bar_close(BarClose(inst.key, H1, close(270), CONFIG), steps).results["swings"]
    assert "swings resume" in caplog.text
    assert "swings rebuild" not in caplog.text
    assert all(lv.rebuilt for lv in revised.levels.values())

    memory = MemoryCandleStore()
    with memory.session() as m:
        m.upsert(BINANCE.id, H1, minute_bars(T0, rows, tf=H1))
    reference = MemoryPivotStore()
    run_bar_close(
        BarClose(BINANCE.key, H1, close(299), CONFIG),
        [LoadBars(memory), DetectSwings(reference, memory)],
    )
    for sens in Sensitivity:
        got = pivots.read(
            inst.id, H1, sensitivities=[sens], start=None, end=None, confirmed_by=None, limit=10000
        )[sens]
        key = (BINANCE.id, H1, sens)
        assert got.pivots == sorted(reference.pivots[key].values(), key=lambda p: p.ts)
        with pivots.session(inst.id, H1) as session:
            assert session.load(inst.id, H1)[sens].state == reference.states[key].state
