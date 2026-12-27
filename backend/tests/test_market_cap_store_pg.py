"""The same cases on Postgres, and what only a database can show. Set
SWELLCHART_TEST_DATABASE_URL (see the README) or these are skipped. The pool holds one
connection, so a method that took a second one while holding the first would time out here."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator

import pytest
from psycopg_pool import ConnectionPool

from swellchart.domain import MarketCapError, MarketCapSource
from swellchart.market_cap.store import MarketCapStore, PostgresMarketCapStore
from tests.test_market_cap_store import CHECKS

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=5, open=True) as pool:

        def clear() -> None:
            with pool.connection() as conn:
                conn.execute("delete from market_cap_sample")
                conn.execute("delete from market_cap_source")

        clear()
        yield pool
        clear()


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_postgres_store(pool: ConnectionPool, check: Callable[[MarketCapStore], None]) -> None:
    check(PostgresMarketCapStore(pool))


def test_the_database_checks_name_the_same_values(pool: ConnectionPool) -> None:
    with pool.connection() as conn:
        checks: dict[str, str] = dict(
            conn.execute(
                "select conname, pg_get_constraintdef(oid) from pg_constraint "
                "where conrelid in ('market_cap_sample'::regclass, 'market_cap_source'::regclass) "
                "and contype = 'c'"
            ).fetchall()
        )
    for name, enum in (
        ("market_cap_sample_source_known", MarketCapSource),
        ("market_cap_source_known", MarketCapSource),
        ("market_cap_error_known", MarketCapError),
    ):
        for value in enum:
            assert f"'{value.value}'" in checks[name]
