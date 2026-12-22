"""Integration test for the seed store on Postgres (SWELLCHART_TEST_DATABASE_URL, else skipped)."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.frame import Instrument
from swellchart.db import exact_connection
from swellchart.gaps.seed import seed_rows
from swellchart.gaps.seed_store import PostgresSeedStore
from tests.test_gap_fills_pg import drop, make_instrument

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=4, open=True) as pool:
        yield pool


@pytest.fixture
def btc(pool: ConnectionPool) -> Iterator[Instrument]:
    inst = make_instrument(pool, "continuous", "cme", "cme-crypto")
    yield inst
    drop(pool, inst)


def count(pool: ConnectionPool, inst: Instrument, source: str) -> int:
    with exact_connection(pool) as conn:
        row = conn.execute(
            "select count(*) from gap where instrument_id = %s and source = %s", [inst.id, source]
        ).fetchone()
    assert row is not None
    return int(row[0])


def test_sync_is_idempotent_and_repairs_drift(pool: ConnectionPool, btc: Instrument) -> None:
    store = PostgresSeedStore(pool)
    rows = seed_rows()
    dry = store.sync(btc.id, rows, dry_run=True)
    assert (dry.inserted, dry.total) == (14, 14)
    assert count(pool, btc, "seed") == 0

    first = store.sync(btc.id, rows, dry_run=False)
    assert (first.inserted, first.updated, first.deleted, first.total) == (14, 0, 0, 14)
    again = store.sync(btc.id, rows, dry_run=False)
    assert (again.inserted, again.updated, again.deleted, again.total) == (0, 0, 0, 14)

    with exact_connection(pool) as conn:
        conn.execute(
            "update gap set fill_target = 1 where instrument_id = %s and source = 'seed' "
            "and formed_at = %s",
            [btc.id, rows[0].formed_at],
        )
        conn.execute(
            "insert into gap (instrument_id, kind, tier, formed_at, fill_target, source) "
            "values (%s, 'cme_session', 'primary', '2020-01-06', 5, 'seed')",
            [btc.id],
        )
        conn.execute(
            "insert into gap (instrument_id, kind, tier, formed_at, direction, zone_low, "
            "zone_high, fill_target) values (%s, 'cme_session', 'primary', %s, 'up', 1, 2, 1)",
            [btc.id, rows[1].formed_at],
        )
    assert count(pool, btc, "seed") == 15
    fixed = store.sync(btc.id, rows, dry_run=False)
    assert (fixed.inserted, fixed.updated, fixed.deleted, fixed.total) == (0, 1, 1, 14)
    assert count(pool, btc, "seed") == 14
    assert count(pool, btc, "computed") == 1
