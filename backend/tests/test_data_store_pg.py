"""Integration tests for PostgresCandleStore. They need a database with the migrations applied:
set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import polars as pl
import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.frame import Instrument
from swellchart.data.health import FeedHealth
from swellchart.data.service import CandleService
from swellchart.data.store import PostgresCandleStore
from swellchart.domain import FeedState, InstrumentKind, Timeframe
from swellchart.settings import AnalysisSettings
from tests.data_fakes import flat_bars, minute_bars

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

MIN = timedelta(minutes=1)
T0 = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=3, open=True) as pool:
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
        for table in ("candle", "candle_hole", "feed_status", "candle_change", "candle_version"):
            conn.execute(f"delete from {table} where instrument_id = %s", [instrument.id])  # noqa: S608
        conn.execute("delete from event where ref_id = %s", [instrument.key])
        conn.execute("delete from instrument where id = %s", [instrument.id])


def test_upsert_reads_back_and_updates_in_place(pool: ConnectionPool, inst: Instrument) -> None:
    store = PostgresCandleStore(pool)
    bars = minute_bars(
        T0, [(100, 101, 99, 100, 5), (100, 102, 99, 101, 6), (101, 103, 100, 102, 7)],
        contract="ESH7",
    )  # fmt: skip
    with store.session() as s:
        assert s.upsert(inst.id, Timeframe.M1, bars) == 3
        back = s.read_range(inst.id, Timeframe.M1, T0, T0 + 3 * MIN)
    assert back.equals(bars)
    assert back.schema["ts_open"] == pl.Datetime("us", "UTC")

    changed = bars.with_columns(
        pl.when(pl.col("ts_open") == T0).then(100.5).otherwise(pl.col("c")).alias("c")
    )
    with store.session() as s:
        s.upsert(inst.id, Timeframe.M1, changed)
        again = s.read_range(inst.id, Timeframe.M1, T0, T0 + 3 * MIN)
    assert again.height == 3
    assert again["c"].to_list()[0] == 100.5


def test_floats_read_back_exactly(pool: ConnectionPool, inst: Instrument) -> None:
    # A server with extra_float_digits = 0 (the local Supabase stack) sends 15 digits as text.
    price = 100.00000000000001
    store = PostgresCandleStore(pool)
    bars = minute_bars(T0, [(price, price, price, price, 0.1 + 0.2)])
    with store.session() as s:
        s.upsert(inst.id, Timeframe.M1, bars)
        inside = s.read_range(inst.id, Timeframe.M1, T0, T0 + MIN)
    outside = store.read_candles(inst.id, Timeframe.M1, start=None, end=None, limit=1)
    for frame in (inside, outside):
        assert frame["h"].to_list() == [price]
        assert frame["v"].to_list() == [0.1 + 0.2]


def test_read_candles_newest_first_with_limit_and_bounds(
    pool: ConnectionPool, inst: Instrument
) -> None:
    store = PostgresCandleStore(pool)
    with store.session() as s:
        s.upsert(inst.id, Timeframe.M1, flat_bars(T0, 10))
    frame = store.read_candles(inst.id, Timeframe.M1, start=None, end=None, limit=3)
    assert frame["ts_open"].to_list() == [T0 + 9 * MIN, T0 + 8 * MIN, T0 + 7 * MIN]
    bounded = store.read_candles(
        inst.id, Timeframe.M1, start=T0 + 2 * MIN, end=T0 + 5 * MIN, limit=10
    )
    assert bounded["ts_open"].to_list() == [T0 + 4 * MIN, T0 + 3 * MIN, T0 + 2 * MIN]
    assert store.read_candles(inst.id, Timeframe.H1, start=None, end=None, limit=5).is_empty()


def test_replace_range_removes_stale_rows_in_the_range_only(
    pool: ConnectionPool, inst: Instrument
) -> None:
    store = PostgresCandleStore(pool)
    with store.session() as s:
        s.upsert(inst.id, Timeframe.M1, flat_bars(T0, 10))
        s.replace_range(
            inst.id, Timeframe.M1, T0 + 2 * MIN, T0 + 6 * MIN, flat_bars(T0 + 3 * MIN, 1, price=50)
        )
        frame = s.read_range(inst.id, Timeframe.M1, T0, T0 + 10 * MIN)
    present = [(frame["ts_open"][i] - T0) // MIN for i in range(frame.height)]
    assert present == [0, 1, 3, 6, 7, 8, 9]
    assert frame.filter(pl.col("ts_open") == T0 + 3 * MIN)["o"].to_list() == [50]


def test_bar_queries(pool: ConnectionPool, inst: Instrument) -> None:
    store = PostgresCandleStore(pool)
    with store.session() as s:
        assert s.first_ts(inst.id, Timeframe.M1) is None
        assert s.latest_ts(inst.id, Timeframe.M1) is None
        s.upsert(inst.id, Timeframe.M1, flat_bars(T0, 10))
        assert s.first_ts(inst.id, Timeframe.M1) == T0
        assert s.latest_ts(inst.id, Timeframe.M1) == T0 + 9 * MIN
        tail = s.read_tail(inst.id, Timeframe.M1, T0 + 5 * MIN, 2)
        s.lock_instruments([inst.id, inst.id])
        head = s.read_head(inst.id, Timeframe.M1, T0 + 7 * MIN, 5)
    assert tail["ts_open"].to_list() == [T0 + 3 * MIN, T0 + 4 * MIN]
    assert head["ts_open"].to_list() == [T0 + 7 * MIN, T0 + 8 * MIN, T0 + 9 * MIN]
    latest = store.latest_bar(inst.id, Timeframe.M1)
    assert latest is not None
    assert (latest.ts_open, latest.c, latest.is_spike) == (T0 + 9 * MIN, 100.0, False)
    assert store.latest_bar(inst.id, Timeframe.W1) is None
    assert inst.id in {i.id for i in store.instruments()}


def test_holes_record_read_back_and_clear(pool: ConnectionPool, inst: Instrument) -> None:
    store = PostgresCandleStore(pool)
    minutes = [T0 + 2 * MIN, T0 + 5 * MIN]
    with store.session() as s:
        s.record_holes(inst.id, minutes)
        s.record_holes(inst.id, minutes[:1])  # on conflict do nothing
        assert s.recorded_holes(inst.id, T0, T0 + 10 * MIN) == minutes
        assert s.recorded_holes(inst.id, T0 + 3 * MIN, T0 + 10 * MIN) == minutes[1:]
        s.clear_holes(inst.id, minutes[:1])
        assert s.recorded_holes(inst.id, T0, T0 + 10 * MIN) == minutes[1:]


def test_feed_state_change_writes_exactly_one_health_event(
    pool: ConnectionPool, inst: Instrument
) -> None:
    store = PostgresCandleStore(pool)
    health = FeedHealth(store)
    assert health.record(inst, T0 + MIN, MIN, T0 + MIN) is None
    assert store.feed_states()[inst.id].status is FeedState.LIVE
    assert store.feed_states()[inst.id].source_delay is None
    late = timedelta(hours=8)
    health.record(inst, T0 + MIN, MIN, T0 + MIN, source_delay=late)
    assert store.feed_states()[inst.id].source_delay == late
    health.record(inst, T0 + MIN, MIN, T0 + MIN)
    assert store.feed_states()[inst.id].source_delay is None
    first = health.check(T0 + 5 * MIN)
    assert [t.status for t in first] == [FeedState.STALE]
    assert health.check(T0 + 6 * MIN) == []
    with pool.connection() as conn:
        rows = conn.execute(
            "select type, payload, user_id from event where ref_id = %s", [inst.key]
        ).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "health"
    assert rows[0][1]["status"] == "stale"
    assert rows[0][2] is None

    recovered = health.record(inst, T0 + 8 * MIN, MIN, T0 + 8 * MIN)
    assert recovered is not None
    assert store.feed_states()[inst.id].status is FeedState.LIVE
    assert store.feed_states()[inst.id].last_bar_close == T0 + 8 * MIN
    assert store.forget_feeds([]) == 0
    assert store.forget_feeds([inst.id]) == 1
    assert inst.id not in store.feed_states()


def test_the_service_stores_the_15m_bar_end_to_end(pool: ConnectionPool, inst: Instrument) -> None:
    store = PostgresCandleStore(pool)
    service = CandleService(store, AnalysisSettings().data)
    rows = [(100 + i, 102 + i, 99 + i, 101 + i, 1.0) for i in range(15)]
    result = service.ingest(inst, minute_bars(T0, rows), now=NOW)
    assert result.stored == 15
    assert [tf for tf, _ in result.closed()] == [Timeframe.M15]
    m15 = store.read_candles(inst.id, Timeframe.M15, start=None, end=None, limit=5)
    assert m15.height == 1
    bar = m15.row(0, named=True)
    assert (bar["ts_open"], bar["o"], bar["h"], bar["l"], bar["c"], bar["v"]) == (
        T0, 100, 116, 99, 115, 15
    )  # fmt: skip
    assert store.read_candles(inst.id, Timeframe.W1, start=None, end=None, limit=5).height == 1


def test_ingest_with_peers_needs_only_one_pool_connection(inst: Instrument) -> None:
    """The ingest transaction holds a connection (and advisory locks); nothing inside it may ask
    the pool for a second one."""
    assert URL is not None
    data = AnalysisSettings.from_overrides({"data": {"spike_peers": {inst.key: [inst.key]}}}).data
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=3, open=True) as single:
        service = CandleService(PostgresCandleStore(single), data)
        rows = [(100.0, 100.5, 99.5, 100.0)] * 20
        result = service.ingest(inst, minute_bars(T0, rows), now=NOW)
        assert result.stored == 20
