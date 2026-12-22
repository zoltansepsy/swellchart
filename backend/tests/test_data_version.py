"""The data version bumps when a write changes bars behind the newest one (MemoryCandleStore and,
with SWELLCHART_TEST_DATABASE_URL, PostgresCandleStore)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import timedelta
from uuid import uuid4

import polars as pl
import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.store import CandleStore, PostgresCandleStore
from swellchart.domain import Timeframe
from tests.data_fakes import BINANCE, T0, MemoryCandleStore, minute_bars

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
MIN = timedelta(minutes=1)
M1 = Timeframe.M1


@pytest.fixture(params=["memory", "postgres"])
def env(request: pytest.FixtureRequest) -> Iterator[tuple[CandleStore, int]]:
    if request.param == "memory":
        yield MemoryCandleStore(), BINANCE.id
        return
    if not URL:
        pytest.skip("SWELLCHART_TEST_DATABASE_URL is not set")
    with ConnectionPool(URL, min_size=1, max_size=3, open=True) as pool:
        with pool.connection() as conn:
            row = conn.execute(
                "insert into instrument (symbol, venue, kind, tick_size) "
                "values (%s, 'test', 'spot', 0.01) returning id",
                [f"T{uuid4().hex[:10]}"],
            ).fetchone()
        assert row is not None
        yield PostgresCandleStore(pool), row[0]
        with pool.connection() as conn:
            for table in ("candle", "candle_change", "candle_version"):
                conn.execute(f"delete from {table} where instrument_id = %s", [row[0]])  # noqa: S608
            conn.execute("delete from instrument where id = %s", [row[0]])


def bars(first: int, n: int, price: float = 100.0) -> pl.DataFrame:
    return minute_bars(T0 + first * MIN, [(price, price + 1, price - 1, price)] * n)


def test_appends_and_the_newest_bar_do_not_count(env: tuple[CandleStore, int]) -> None:
    store, i = env
    with store.session() as s:
        s.upsert(i, M1, bars(0, 5))
        s.upsert(i, M1, bars(5, 5))  # an append
        s.upsert(i, M1, bars(9, 1, price=120))  # the newest bar rewritten (a forming bucket)
        s.replace_range(i, M1, T0 + 9 * MIN, T0 + 20 * MIN, bars(9, 3, price=130))
    assert store.data_version(i, M1) == 0


def test_revisions_and_fills_behind_the_newest_bar_count(env: tuple[CandleStore, int]) -> None:
    store, i = env
    with store.session() as s:
        s.upsert(i, M1, bars(0, 5))
        s.upsert(i, M1, bars(5, 5))
        s.upsert(i, M1, bars(2, 1, price=105))  # a revised value
    assert store.data_version(i, M1) == 1
    with store.session() as s:
        s.upsert(i, M1, bars(2, 1, price=105))  # the same again
        s.upsert(i, M1, bars(0, 5))  # identical to nothing: bar 2 differs
    assert store.data_version(i, M1) == 2
    with store.session() as s:
        s.upsert(i, M1, bars(-5, 3))  # older bars
    assert store.data_version(i, M1) == 3


def test_replace_range_counts_only_real_changes(env: tuple[CandleStore, int]) -> None:
    store, i = env
    with store.session() as s:
        s.upsert(i, M1, bars(0, 10))
        s.replace_range(i, M1, T0, T0 + 5 * MIN, bars(0, 5))  # identical
    assert store.data_version(i, M1) == 0
    with store.session() as s:
        s.replace_range(i, M1, T0, T0 + 5 * MIN, bars(0, 4))  # drops bar 4
    assert store.data_version(i, M1) == 1
    with store.session() as s:
        s.replace_range(i, M1, T0, T0 + 5 * MIN, bars(0, 4, price=90))  # revised
    assert store.data_version(i, M1) == 2


def test_series_are_independent(env: tuple[CandleStore, int]) -> None:
    store, i = env
    with store.session() as s:
        s.upsert(i, M1, bars(0, 5))
        s.upsert(i, M1, bars(1, 1, price=99))
    assert store.data_version(i, M1) == 1
    assert store.data_version(i, Timeframe.H1) == 0


def test_a_write_that_only_changes_volume_does_not_count(env: tuple[CandleStore, int]) -> None:
    store, i = env
    with store.session() as s:
        s.upsert(i, M1, bars(0, 5))
        s.upsert(i, M1, bars(0, 3).with_columns(pl.col("v") + 7.0))
        s.replace_range(i, M1, T0, T0 + 3 * MIN, bars(0, 3).with_columns(pl.col("v") + 9.0))
    assert store.data_version(i, M1) == 0
    assert store.changes_since(i, M1, 0) == []


def test_each_bump_records_the_oldest_bar_it_changed(env: tuple[CandleStore, int]) -> None:
    store, i = env
    with store.session() as s:
        s.upsert(i, M1, bars(0, 10))
    with store.session() as s:
        batch = pl.concat([bars(4, 1, price=105), bars(2, 1, price=106), bars(6, 1, price=107)])
        s.upsert(i, M1, batch)  # three revised bars: one bump, from the oldest
    with store.session() as s:
        s.replace_range(i, M1, T0 + MIN, T0 + 8 * MIN, bars(1, 3))  # revises bar 2, drops bars 4..7
    with store.session() as s:
        s.upsert(i, M1, bars(-5, 3))  # older bars
    assert store.data_version(i, M1) == 3
    log = store.changes_since(i, M1, 0)
    assert log is not None
    assert log[0] == T0 + 2 * MIN
    assert log[-1] == T0 - 5 * MIN
    assert store.changes_since(i, M1, 1) == log[1:]
    assert store.changes_since(i, M1, len(log)) == []
    assert store.changes_since(i, M1, len(log) + 1) is None  # a version this series never had
