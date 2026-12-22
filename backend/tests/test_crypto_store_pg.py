"""Integration tests for the crypto market-data stores on Postgres. They need a database with the
migrations applied: set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped."""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.backfill import BarBackfill, PostgresProgressStore
from swellchart.data.exchanges import (
    FeedUnavailable,
    FundingRate,
    PerpQuote,
    RetryingClient,
    bars_between,
    source_for,
)
from swellchart.data.frame import Instrument
from swellchart.data.perps import PostgresPerpStore
from swellchart.data.service import CandleService
from swellchart.data.store import PostgresCandleStore
from swellchart.domain import InstrumentKind, Timeframe
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP
from swellchart.settings import AnalysisSettings
from swellchart.worker.dispatch import PostgresWatermarkStore
from tests.crypto_fakes import FakeExchange
from tests.data_fakes import flat_bars

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

MIN = timedelta(minutes=1)
START = datetime(2026, 12, 7, 0, 0, tzinfo=UTC)  # a Monday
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
            "values (%s, 'test', 'perp', 0.01) returning id, key",
            [symbol],
        ).fetchone()
    assert row is not None
    instrument = Instrument(
        row[0], row[1], symbol, "test", InstrumentKind.PERP, 0.01, 1, None, True
    )
    yield instrument
    with pool.connection() as conn:
        for table in (
            "candle",
            "candle_hole",
            "feed_status",
            "funding_rate",
            "perp_quote",
            "risk_tier",
            "backfill_progress",
            "dispatch_watermark",
        ):
            conn.execute(f"delete from {table} where instrument_id = %s", [instrument.id])  # noqa: S608
        conn.execute("delete from event where ref_id = %s", [instrument.key])
        conn.execute("delete from instrument where id = %s", [instrument.id])


def test_quote_upsert(pool: ConnectionPool, inst: Instrument) -> None:
    store = PostgresPerpStore(pool)
    first = PerpQuote(100_000.0, 99_990.0, 0.0001, NOW, 8.0, NOW - MIN)
    store.upsert_quote(inst.id, first, NOW)
    second = replace(first, mark_price=100_500.0, funding_rate=0.0002)
    store.upsert_quote(inst.id, second, NOW + MIN)
    facts = store.perp_facts(inst.key)
    assert facts.quote is not None
    assert facts.quote.quote == second
    assert facts.quote.fetched_at == NOW + MIN


def test_funding_upsert_is_idempotent_and_ranges_read(
    pool: ConnectionPool, inst: Instrument
) -> None:
    store = PostgresPerpStore(pool)
    rates = [
        FundingRate(START + timedelta(hours=8 * i), round(0.0001 * (i + 1), 8)) for i in range(5)
    ]
    assert store.upsert_funding(inst.id, rates) == 5
    assert store.upsert_funding(inst.id, rates) == 5
    got = store.funding_history(inst.id, START + timedelta(hours=8), START + timedelta(hours=32))
    assert got == rates[1:4]


def test_tiers_replace_only_when_changed(pool: ConnectionPool, inst: Instrument) -> None:
    store = PostgresPerpStore(pool)
    tiers = BYBIT_BTCUSDT_PERP.risk_tiers
    assert store.replace_risk_tiers(inst.id, tiers, NOW) is True
    assert store.replace_risk_tiers(inst.id, tiers, NOW + MIN) is False
    with pool.connection() as conn:
        row = conn.execute(
            "select count(*), max(fetched_at) from risk_tier where instrument_id = %s", [inst.id]
        ).fetchone()
    assert row == (len(tiers), NOW + MIN)
    store.upsert_quote(inst.id, PerpQuote(1.0, None, 0.0, None, None, None), NOW)
    facts = store.perp_facts(inst.key)
    assert facts.tiers == tiers
    assert store.replace_risk_tiers(inst.id, tiers[:3], NOW + 2 * MIN) is True
    assert store.risk_tiers(inst.id) == tiers[:3]


def test_progress_round_trip(pool: ConnectionPool, inst: Instrument) -> None:
    store = PostgresProgressStore(pool)
    assert store.progress(inst.id, Timeframe.M1) is None
    store.save_progress(inst.id, Timeframe.M1, START, START + timedelta(days=7), NOW)
    store.save_progress(inst.id, Timeframe.M1, START, START + timedelta(days=14), NOW + MIN)
    row = store.progress(inst.id, Timeframe.M1)
    assert row is not None
    assert row.done_until == START + timedelta(days=14)
    assert [p.instrument_id for p in store.all_progress() if p.instrument_id == inst.id] == [
        inst.id
    ]


def test_interrupted_backfill_resumes_without_duplicates(
    pool: ConnectionPool, inst: Instrument
) -> None:
    end = START + timedelta(days=14)
    n = 14 * 24 * 60
    exchange = FakeExchange(flat_bars(START, n + 10))
    candles = PostgresCandleStore(pool)
    service = CandleService(candles, AnalysisSettings().data)
    progress = PostgresProgressStore(pool)
    backfill = BarBackfill(service, progress, [inst], clock=lambda: NOW)
    source = replace(source_for("BTCUSDT@binance-spot"), key=inst.key)
    client = RetryingClient(exchange, attempts=2, sleep=lambda s: None)

    def fetch(lo: datetime, hi: datetime):  # type: ignore[no-untyped-def]
        return bars_between(client, source, lo, hi, now=NOW)

    exchange.fail_after = 13  # the second week dies part-way
    with pytest.raises(FeedUnavailable):
        backfill.run(inst, Timeframe.M1, fetch, start=START, end=end, chunk=source.chunk)
    row = progress.progress(inst.id, Timeframe.M1)
    assert row is not None
    assert row.done_until == START + timedelta(days=7)
    exchange.fail_after = None
    backfill.run(inst, Timeframe.M1, fetch, start=START, end=end, chunk=source.chunk)
    with pool.connection() as conn:
        count = conn.execute(
            "select count(*), count(distinct ts_open) from candle where instrument_id = %s "
            "and tf = '1m'",
            [inst.id],
        ).fetchone()
        weeks = conn.execute(
            "select count(*) from candle where instrument_id = %s and tf = '1w'", [inst.id]
        ).fetchone()
    assert count == (n, n)
    assert weeks == (2,)


def test_watermark_keeps_the_greater_as_of(pool: ConnectionPool, inst: Instrument) -> None:
    store = PostgresWatermarkStore(pool)
    store.save(inst.id, Timeframe.M15, NOW, NOW)
    store.save(inst.id, Timeframe.M15, NOW - timedelta(hours=1), NOW + MIN)
    store.save(inst.id, Timeframe.H1, NOW, NOW)
    marks = store.load()
    assert marks[(inst.id, Timeframe.M15)] == NOW
    assert marks[(inst.id, Timeframe.H1)] == NOW


def test_pending_revision_keeps_the_older_value_and_clears_only_what_ran(
    pool: ConnectionPool, inst: Instrument
) -> None:
    store = PostgresWatermarkStore(pool)
    store.save_revision(inst.id, Timeframe.M15, NOW, NOW)
    assert store.load_revisions()[(inst.id, Timeframe.M15)] == NOW
    assert (inst.id, Timeframe.M15) not in store.load()  # no as_of yet
    store.save_revision(inst.id, Timeframe.M15, NOW + 15 * MIN, NOW)  # newer: the older is kept
    assert store.load_revisions()[(inst.id, Timeframe.M15)] == NOW
    store.save_revision(inst.id, Timeframe.M15, NOW - 15 * MIN, NOW)  # older: replaces
    assert store.load_revisions()[(inst.id, Timeframe.M15)] == NOW - 15 * MIN
    store.clear_revision(inst.id, Timeframe.M15, NOW, NOW)  # not the one pending: no change
    assert store.load_revisions()[(inst.id, Timeframe.M15)] == NOW - 15 * MIN
    store.save(inst.id, Timeframe.M15, NOW + MIN, NOW)
    store.clear_revision(inst.id, Timeframe.M15, NOW - 15 * MIN, NOW)
    assert (inst.id, Timeframe.M15) not in store.load_revisions()
    assert store.load()[(inst.id, Timeframe.M15)] == NOW + MIN
