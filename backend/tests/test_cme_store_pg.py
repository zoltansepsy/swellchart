"""Integration tests for the CME stores on Postgres. They need a database with the migrations
applied: set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped."""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import polars as pl
import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.backfill import PostgresProgressStore
from swellchart.data.cme import CmeProduct, ContractInfo, ContractRoll
from swellchart.data.cme_costs import CostGuard
from swellchart.data.cme_ingest import CmeBackfill, CmeIngest, ContractResolver
from swellchart.data.cme_store import CostEntry, PostgresCmeStore
from swellchart.data.databento_client import DatabentoRequest, DatabentoUnavailable
from swellchart.data.frame import Instrument
from swellchart.data.service import CandleService
from swellchart.data.store import PostgresCandleStore
from swellchart.domain import (
    CostOutcome,
    CostPurpose,
    DatabentoSchema,
    DatabentoSType,
    InstrumentKind,
    Timeframe,
)
from swellchart.settings import AnalysisSettings
from tests.databento_fakes import (
    ES_END,
    ES_START,
    FakeDatabento,
    cme_definitions,
    es_bars,
)

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
T = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
MIN = timedelta(minutes=1)


@dataclass
class Root:
    instrument: Instrument
    product: CmeProduct
    z_id: int
    h_id: int


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=3, open=True) as pool:
        yield pool


@pytest.fixture
def root(pool: ConnectionPool) -> Iterator[Root]:
    symbol = f"T{uuid4().hex[:8]}"
    with pool.connection() as conn:
        row = conn.execute(
            "insert into instrument (symbol, venue, kind, tick_size, multiplier) "
            "values (%s, 'cme', 'continuous', 0.25, 50) returning id, key",
            [symbol],
        ).fetchone()
    assert row is not None
    instrument = Instrument(
        row[0], row[1], symbol, "cme", InstrumentKind.CONTINUOUS, 0.25, 50, None, True
    )
    base = 10_000_000 + secrets.randbelow(890_000_000)
    product = CmeProduct(symbol, datetime(2026, 12, 1, tzinfo=UTC))
    yield Root(instrument, product, base, base + 1)
    with pool.connection() as conn:
        rows = conn.execute(
            "select instrument_id from futures_contract where continuous_id = %s", [instrument.id]
        ).fetchall()
        ids = [instrument.id, *(r[0] for r in rows)]
        for table in ("candle", "candle_fill", "candle_hole", "feed_status", "backfill_progress"):
            conn.execute(
                f"delete from {table} where instrument_id = any(%s)",  # noqa: S608
                [ids],
            )
        conn.execute("delete from contract_roll where continuous_id = %s", [instrument.id])
        conn.execute("delete from futures_contract where continuous_id = %s", [instrument.id])
        conn.execute(
            "delete from databento_cost where symbols && %s",
            [[f"{symbol}.v.0", f"{symbol}.v.1", str(base), str(base + 1)]],
        )
        conn.execute("delete from instrument where id = any(%s)", [ids])


def info(root: Root, symbol: str = "Z2026", expiration: datetime | None = None) -> ContractInfo:
    return ContractInfo(
        root.product.root,
        f"{root.product.root}{symbol}",
        f"{root.product.root}Z6",
        root.z_id,
        expiration,
        0.5,
        25.0,
    )


def test_ensure_contract_is_idempotent(pool: ConnectionPool, root: Root) -> None:
    store = PostgresCmeStore(pool)
    expiry = datetime(2026, 12, 18, 14, 30, tzinfo=UTC)
    first = store.ensure_contract(root.instrument, info(root, expiration=expiry))
    assert (first.kind, first.watched, first.tick_size, first.multiplier) == (
        InstrumentKind.FUTURE,
        False,
        0.5,
        25.0,
    )
    again = store.ensure_contract(root.instrument, info(root, expiration=None))
    assert again.id == first.id
    (stored,) = store.contracts(root.instrument.id)
    assert stored.instrument.id == first.id
    assert stored.info.expiration == expiry  # a null does not overwrite it
    assert stored.info.databento_id == root.z_id
    assert stored.info.root == root.product.root
    # Missing tick and multiplier fall back to the continuous instrument's.
    bare = ContractInfo(
        root.product.root, f"{root.product.root}H2027", "X", root.h_id, None, None, None
    )
    second = store.ensure_contract(root.instrument, bare)
    assert (second.tick_size, second.multiplier) == (0.25, 50)
    assert len(store.contracts(root.instrument.id)) == 2


def test_rolls_are_replaced_within_the_range(pool: ConnectionPool, root: Root) -> None:
    store = PostgresCmeStore(pool)
    cid = root.instrument.id

    def roll(minutes: int) -> ContractRoll:
        return ContractRoll(T + minutes * MIN, "A", "B", 1.0, 2.0)

    store.replace_rolls(cid, T, T + 100 * MIN, [roll(10), roll(50), roll(90)])
    store.replace_rolls(cid, T + 40 * MIN, T + 60 * MIN, [roll(55)])
    found = store.rolls(cid, T, T + 200 * MIN)
    assert [r.ts for r in found] == [T + 10 * MIN, T + 55 * MIN, T + 90 * MIN]
    assert store.rolls(cid, T + 20 * MIN, T + 90 * MIN)[0].ts == T + 55 * MIN
    assert (found[0].from_contract, found[0].last_price_from, found[0].first_price_to) == (
        "A",
        1.0,
        2.0,
    )


def test_fills(pool: ConnectionPool, root: Root) -> None:
    store = PostgresCmeStore(pool)
    mbt = store.ensure_contract(root.instrument, info(root))  # any other instrument id will do
    cid = root.instrument.id
    minutes = [(T + i * MIN, "MBTZ2026") for i in range(3)]
    assert store.add_fills(cid, mbt.id, minutes) == 3
    assert store.add_fills(cid, mbt.id, minutes) == 0
    assert store.fills(cid, T, T + 10 * MIN) == [m for m, _ in minutes]
    store.clear_fills(cid, [T + MIN])
    assert store.fills(cid, T, T + 10 * MIN) == [T, T + 2 * MIN]
    assert store.fills(cid, T + MIN, T + 2 * MIN) == []


def request(root: Root) -> DatabentoRequest:
    return DatabentoRequest(
        DatabentoSchema.OHLCV_1M,
        (f"{root.product.root}.v.0",),
        DatabentoSType.CONTINUOUS,
        T,
        T + MIN * 60,
    )


def test_costs(pool: ConnectionPool, root: Root) -> None:
    store = PostgresCmeStore(pool)
    since = datetime(2026, 12, 1, tzinfo=UTC)

    def log(outcome: CostOutcome, usd: float, at: datetime = NOW) -> int:
        return store.log_cost(CostEntry(CostPurpose.LIVE, outcome, request(root), usd, 10.0, at))

    before = store.spent(CostPurpose.LIVE, since)
    pending = log(CostOutcome.PENDING, 1.0)
    log(CostOutcome.REFUSED, 100.0)
    log(CostOutcome.ESTIMATED, 100.0)
    failed = log(CostOutcome.PENDING, 2.0)
    log(CostOutcome.FETCHED, 4.0, at=datetime(2026, 11, 30, tzinfo=UTC))
    store.finish_cost(pending, CostOutcome.FETCHED, 60, NOW)
    store.finish_cost(failed, CostOutcome.FAILED, None, NOW)
    assert store.spent(CostPurpose.LIVE, since) == pytest.approx(before + 3.0)
    assert store.cost_summary(since)[CostPurpose.BACKFILL] >= 0
    with pool.connection() as conn:
        row = conn.execute(
            "select outcome, records, budget_usd from databento_cost where id = %s", [pending]
        ).fetchone()
    assert row == ("fetched", 60, 10.0)


def test_a_backfill_interrupted_and_resumed(pool: ConnectionPool, root: Root) -> None:
    name = root.product.root
    bars = es_bars().with_columns(
        pl.col("symbol").str.replace("ES", name),
        pl.when(pl.col("instrument_id") == 101)
        .then(pl.lit(root.z_id))
        .otherwise(pl.lit(root.h_id))
        .cast(pl.Int64)
        .alias("instrument_id"),
    )
    ts = ES_START - timedelta(hours=2)
    definitions = cme_definitions(
        [
            (
                root.z_id,
                f"{name}Z6",
                "F",
                datetime(2026, 12, 18, tzinfo=UTC),
                2026,
                12,
                0.25,
                50.0,
                ts,
            ),
            (
                root.h_id,
                f"{name}H7",
                "F",
                datetime(2027, 3, 19, tzinfo=UTC),
                2027,
                3,
                0.25,
                50.0,
                ts,
            ),
        ]
    )
    client = FakeDatabento(bars, definitions, cost_per_row=0.0)
    candles = PostgresCandleStore(pool)
    cme = PostgresCmeStore(pool)
    progress = PostgresProgressStore(pool)
    service = CandleService(candles, AnalysisSettings().data)
    ingest = CmeIngest(service, candles, cme, ContractResolver(client, cme, candles))
    backfill = CmeBackfill(ingest, service, progress, candles, clock=lambda: NOW)

    def guard() -> CostGuard:
        return CostGuard.for_run(
            client, cme, purpose=CostPurpose.BACKFILL, budget_usd=100, clock=lambda: NOW
        )

    client.fail_after = 2  # the first week's definitions and bars, then down
    with pytest.raises(DatabentoUnavailable):
        backfill.run(root.product, guard(), start=ES_START, end=ES_END)
    row = progress.progress(root.instrument.id, Timeframe.M1)
    assert row is not None
    assert row.done_until == datetime(2026, 12, 14, tzinfo=UTC)
    client.fail_after = None
    backfill.run(root.product, guard(), start=ES_START, end=ES_END)

    contracts = cme.contracts(root.instrument.id)
    assert len(contracts) == 2
    for inst_id in [root.instrument.id, *(c.instrument.id for c in contracts)]:
        with pool.connection() as conn:
            counts = conn.execute(
                "select count(*), count(distinct ts_open) from candle "
                "where instrument_id = %s and tf = '1m'",
                [inst_id],
            ).fetchone()
        assert counts == (12960, 12960)
    assert len(cme.rolls(root.instrument.id, ES_START, ES_END)) == 1
    with pool.connection() as conn:
        failed = conn.execute(
            "select count(*) from databento_cost where outcome = 'failed' and symbols && %s",
            [[f"{name}.v.0"]],
        ).fetchone()
    assert failed is not None
    assert failed[0] == 1
