"""The archive against a local Supabase stack's real Storage (not in CI). Needs `supabase start`
(not just the database) and SWELLCHART_TEST_DATABASE_URL, SWELLCHART_TEST_SUPABASE_URL and
SWELLCHART_TEST_SUPABASE_SERVICE_ROLE_KEY (see `supabase status -o env`)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.archive_store import PostgresArchiveStore
from swellchart.data.archiver import MonthAction, OneMinuteArchiver
from swellchart.data.frame import Instrument, conform
from swellchart.data.history import OneMinuteHistory
from swellchart.data.storage import (
    PARQUET_CONTENT_TYPE,
    ObjectExists,
    ObjectNotFound,
    SupabaseStorage,
)
from swellchart.data.store import PostgresCandleStore
from swellchart.domain import InstrumentKind, Timeframe
from swellchart.settings import DataSettings
from tests.archive_fakes import hourly_bars, utc

DB = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
API = os.environ.get("SWELLCHART_TEST_SUPABASE_URL")
KEY = os.environ.get("SWELLCHART_TEST_SUPABASE_SERVICE_ROLE_KEY")
pytestmark = pytest.mark.skipif(
    not (DB and API and KEY), reason="the local Supabase stack is not configured"
)

NOW = utc(2026, 12, 21, 3, 30)


@pytest.fixture
def storage() -> Iterator[SupabaseStorage]:
    assert API
    assert KEY
    with_key = SupabaseStorage(API, KEY)
    yield with_key
    with_key.close()


def test_objects_round_trip(storage: SupabaseStorage) -> None:
    storage.check_bucket()
    path = f"1m/T{uuid4().hex[:10]}@test/2026/2026-09.0123456789abcdef.parquet"
    try:
        storage.put(path, b"one", content_type=PARQUET_CONTENT_TYPE)
        assert storage.get(path) == b"one"
        with pytest.raises(ObjectExists):
            storage.put(path, b"two", content_type=PARQUET_CONTENT_TYPE)
        assert storage.get(path) == b"one"
    finally:
        storage.delete([path])
    with pytest.raises(ObjectNotFound):
        storage.get(path)


def test_end_to_end_against_real_storage(storage: SupabaseStorage) -> None:
    assert DB
    storage.check_bucket()
    with ConnectionPool(DB, min_size=1, max_size=3, open=True) as pool:
        symbol = f"S{uuid4().hex[:10]}"
        with pool.connection() as conn:
            row = conn.execute(
                "insert into instrument (symbol, venue, kind, tick_size) "
                "values (%s, 'test', 'spot', 0.01) returning id, key",
                [symbol],
            ).fetchone()
        assert row is not None
        inst = Instrument(row[0], row[1], symbol, "test", InstrumentKind.SPOT, 0.01, 1, None, True)
        store = PostgresArchiveStore(pool)
        paths: list[str] = []
        try:
            bars = hourly_bars(utc(2026, 7, 1), NOW, price=64000.1)
            with PostgresCandleStore(pool).session() as s:
                s.upsert(inst.id, Timeframe.M1, bars)
            archiver = OneMinuteArchiver(
                store, storage, PostgresCandleStore(pool), settings=DataSettings, clock=lambda: NOW
            )
            run = archiver.run(NOW, keys=[inst.key])
            paths = [m.object_path for m in store.archived(inst.id)]
            assert {r.action for r in run.months} == {MonthAction.ARCHIVED}
            history = OneMinuteHistory(store, storage)
            assert history.read(inst, utc(2026, 7, 1), NOW).equals(conform(bars))
            again = archiver.run(NOW, keys=[inst.key])
            assert {r.action for r in again.months} == {MonthAction.UNCHANGED}
            for m in store.archived(inst.id):
                archiver.verify(m)
        finally:
            storage.delete(paths)
            with pool.connection() as conn:
                conn.execute("delete from candle_archive where instrument_id = %s", [inst.id])
                conn.execute("delete from candle where instrument_id = %s", [inst.id])
                conn.execute("delete from instrument where id = %s", [inst.id])


def test_a_bucket_of_another_name_is_created_private() -> None:
    assert API
    assert KEY
    other = SupabaseStorage(API, KEY, f"test-{uuid4().hex[:10]}")
    path = "runs/1/2018.0123456789abcdef.parquet"
    try:
        other.check_bucket()
        other.put(path, b"one", content_type=PARQUET_CONTENT_TYPE)
        assert other.get(path) == b"one"
    finally:
        other.delete([path])
        other.close()
