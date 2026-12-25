"""The same cases on Postgres, and what only a database can show. Set
SWELLCHART_TEST_DATABASE_URL (see the README) or these are skipped. The pool holds one
connection, so a method that took a second one while holding the first would time out here."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Any
from uuid import uuid4

import pytest
from psycopg.errors import RaiseException
from psycopg_pool import ConnectionPool

from swellchart.trend.store import PostgresTrendStore
from tests.test_trend_store import BAND, CHECKS, FIRST, Rig
from tests.trend_fakes import day

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=5, open=True) as pool:
        yield pool


@pytest.fixture
def rig(pool: ConnectionPool) -> Iterator[Rig]:
    with pool.connection() as conn:
        row = conn.execute(
            "insert into instrument (symbol, venue, kind, tick_size) "
            "values (%s, 'test', 'spot', 0.01) returning id",
            [f"TR{uuid4().hex[:8]}"],
        ).fetchone()
        start = conn.execute("select coalesce(max(id), 0) from event").fetchone()
    assert row is not None
    assert start is not None
    instrument = row[0]

    def events() -> list[dict[str, Any]]:
        with pool.connection() as conn:
            rows = conn.execute(
                "select payload from event where type = 'trend_filter' and id > %s "
                "and user_id is null order by id",
                [start[0]],
            ).fetchall()
        return [r[0] for r in rows]

    yield Rig(PostgresTrendStore(pool), instrument, events)
    with pool.connection() as conn:
        conn.execute("delete from event where type = 'trend_filter' and id > %s", [start[0]])
        conn.execute("delete from trend_filter_day where instrument_id = %s", [instrument])
        conn.execute("delete from instrument where id = %s", [instrument])


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_postgres_store(rig: Rig, check: Callable[[Rig], None]) -> None:
    check(rig)


def test_a_failed_event_insert_rolls_the_rows_back(rig: Rig, pool: ConnectionPool) -> None:
    rig.store.save(rig.instrument, FIRST, BAND)
    with pool.connection() as conn:
        conn.execute(
            "create function pg_temp.refuse() returns trigger language plpgsql as "
            "$f$ begin raise exception 'refused'; end $f$"
        )
        conn.execute(
            "create trigger refuse_trend_event before insert on event for each row "
            "when (new.type = 'trend_filter') execute function pg_temp.refuse()"
        )
    try:
        with pytest.raises(RaiseException):
            rig.store.save(rig.instrument, [*FIRST, day(5, 0.0)], BAND)
    finally:
        with pool.connection() as conn:
            conn.execute("drop trigger refuse_trend_event on event")
    assert rig.store.latest(rig.instrument) == FIRST[-1]
