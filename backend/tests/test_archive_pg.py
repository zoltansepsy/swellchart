"""Integration tests for the 1m archive on Postgres. They need a database with the migrations
applied: set SWELLCHART_TEST_DATABASE_URL (see the README). CI fails this step if any test is not
run, so none of them may be conditional beyond the URL."""

from __future__ import annotations

import math
import os
import threading
import time
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import polars as pl
import psycopg
import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.archive import ArchivedMonth, content_digest, object_path, sha256_hex
from swellchart.data.archive_store import (
    DeleteOutcome,
    PostgresArchiveStore,
    hold_backfill_lock,
    hold_backfill_locks,
)
from swellchart.data.archiver import MonthAction, OneMinuteArchiver
from swellchart.data.backfill import BarBackfill, PostgresProgressStore
from swellchart.data.frame import CANDLE_SCHEMA, Instrument, conform
from swellchart.data.history import OneMinuteHistory
from swellchart.data.service import CandleService
from swellchart.data.storage import DirectoryStorage
from swellchart.data.store import LOCK_NAMESPACE, PostgresCandleStore
from swellchart.domain import InstrumentKind, Timeframe
from swellchart.settings import DataSettings
from tests.archive_fakes import hourly_bars, utc

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

NOW = utc(2026, 12, 21, 3, 30)


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=4, open=True) as pool:
        yield pool


@pytest.fixture
def inst(pool: ConnectionPool) -> Iterator[Instrument]:
    symbol = f"A{uuid4().hex[:10]}"
    with pool.connection() as conn:
        row = conn.execute(
            "insert into instrument (symbol, venue, kind, tick_size) "
            "values (%s, 'test', 'spot', 0.01) returning id, key",
            [symbol],
        ).fetchone()
        saved = conn.execute("select month, deleted_at, compacted_at from candle_compaction")
        compaction = saved.fetchall()
    assert row is not None
    instrument = Instrument(
        row[0], row[1], symbol, "test", InstrumentKind.SPOT, 0.01, 1, None, True
    )
    yield instrument
    with pool.connection() as conn:
        conn.execute("delete from candle_archive where instrument_id = %s", [instrument.id])
        for table in ("candle", "candle_hole", "feed_status"):
            conn.execute(f"delete from {table} where instrument_id = %s", [instrument.id])  # noqa: S608
        has_version = conn.execute("select to_regclass('public.candle_version')").fetchone()
        if has_version and has_version[0] is not None:
            conn.execute("delete from candle_version where instrument_id = %s", [instrument.id])
        conn.execute("delete from instrument where id = %s", [instrument.id])
        conn.execute("delete from candle_compaction")
        for month, deleted_at, compacted_at in compaction:
            conn.execute(
                "insert into candle_compaction (month, deleted_at, compacted_at) "
                "values (%s, %s, %s)",
                [month, deleted_at, compacted_at],
            )


def put_minutes(
    pool: ConnectionPool, inst: Instrument, bars: pl.DataFrame, tf: Timeframe = Timeframe.M1
) -> None:
    with PostgresCandleStore(pool).session() as s:
        s.upsert(inst.id, tf, bars)


def read_all(pool: ConnectionPool, inst: Instrument) -> pl.DataFrame:
    return PostgresArchiveStore(pool).read_minutes(inst.id, utc(2000, 1, 1), utc(2100, 1, 1))


def archive_row(inst: Instrument, month: date, frame: pl.DataFrame, **kw: object) -> ArchivedMonth:
    digest = content_digest(frame)
    ts = frame["ts_open"]
    return ArchivedMonth(
        instrument_id=inst.id,
        month=month,
        object_path=object_path(inst.key, month, digest),
        row_count=frame.height,
        first_ts=ts.min(),  # type: ignore[arg-type]
        last_ts=ts.max(),  # type: ignore[arg-type]
        byte_size=1000,
        file_sha256=sha256_hex(b"x"),
        content_sha256=digest,
        verified_at=NOW,
        **kw,  # type: ignore[arg-type]
    )


SEP = date(2026, 9, 1)
SEP_START = utc(2026, 9, 1)
CUTOFF = utc(2026, 9, 22)


def september(price: float = 100.0) -> pl.DataFrame:
    return hourly_bars(SEP_START, utc(2026, 10, 1), price=price)


def delete(
    store: PostgresArchiveStore,
    inst: Instrument,
    content: pl.DataFrame,
    *,
    sha: str | None = None,
    before: datetime = CUTOFF,
    guards: tuple[int, ...] | None = None,
    quiet: int = 60,
) -> DeleteOutcome:
    return store.delete_archived(
        inst.id,
        SEP,
        content_sha256=sha or content_digest(content),
        content=content,
        before=before,
        guard_ids=guards if guards is not None else (inst.id,),
        quiet_minutes=quiet,
    )


# Reads ---------------------------------------------------------------------------------------


def test_minutes_come_back_exactly_in_utc_whatever_the_session_zone() -> None:
    assert URL is not None
    odd = pl.DataFrame(
        {
            "ts_open": [utc(2026, 8, 31, 23, 59), utc(2026, 9, 1), utc(2026, 9, 30, 23, 59)],
            "o": [0.1 + 0.2, 12345.678901234567, math.nextafter(100.0, 200.0)],
            "h": [1e300, 20000.0, 200.0],
            "l": [5e-324, 10000.0, 50.0],
            "c": [1.0, 15000.0, 100.0],
            "v": [1.0, 2.0, 3.0],
            "contract_symbol": [None, "BTCU6", None],
            "is_spike": [False, True, False],
        },
        schema=CANDLE_SCHEMA,
    )
    options = {"options": "-c TimeZone=America/Chicago -c extra_float_digits=0"}
    with ConnectionPool(URL, min_size=1, max_size=2, kwargs=options, open=True) as chicago:
        symbol = f"A{uuid4().hex[:10]}"
        with chicago.connection() as conn:
            row = conn.execute(
                "insert into instrument (symbol, venue, kind, tick_size) "
                "values (%s, 'test', 'spot', 0.01) returning id",
                [symbol],
            ).fetchone()
        assert row is not None
        instrument_id = row[0]
        try:
            with PostgresCandleStore(chicago).session() as s:
                s.upsert(instrument_id, Timeframe.M1, odd)
            store = PostgresArchiveStore(chicago)
            back = store.read_minutes(instrument_id, utc(2026, 8, 31), utc(2026, 10, 1))
            assert back.equals(odd)
            assert store.first_minute(instrument_id) == utc(2026, 8, 31, 23, 59)
            assert store.count_minutes(instrument_id, None, utc(2026, 9, 1)) == 1
            assert store.count_minutes(instrument_id, utc(2026, 9, 1), utc(2026, 10, 1)) == 2
            sep = store.read_minutes(instrument_id, SEP_START, utc(2026, 10, 1))
            assert sep.height == 2
        finally:
            with chicago.connection() as conn:
                conn.execute("delete from candle where instrument_id = %s", [instrument_id])
                conn.execute("delete from instrument where id = %s", [instrument_id])


# Manifest -------------------------------------------------------------------------------------


def test_save_archive_insert_and_compare_and_set(pool: ConnectionPool, inst: Instrument) -> None:
    store = PostgresArchiveStore(pool)
    first = september()
    row = archive_row(inst, SEP, first)
    assert store.save_archive(row, replaces=None)
    assert not store.save_archive(row, replaces=None)
    assert store.archived_month(inst.id, SEP) == row
    assert store.archived(inst.id) == [row]

    newer = september(price=200.0)
    new_row = archive_row(inst, SEP, newer)
    assert not store.save_archive(new_row, replaces="0" * 64)
    assert store.save_archive(new_row, replaces=row.content_sha256)
    put_minutes(pool, inst, first)
    assert delete(store, inst, newer, sha=new_row.content_sha256) is not None
    stored = store.archived_month(inst.id, SEP)
    assert stored is not None
    assert stored.object_path == new_row.object_path


def test_constraint_violations_surface(pool: ConnectionPool, inst: Instrument) -> None:
    store = PostgresArchiveStore(pool)
    row = archive_row(inst, SEP, september())
    wrong_month = ArchivedMonth(
        inst.id, date(2026, 10, 1), row.object_path, 1, row.first_ts, row.first_ts, 1,
        row.file_sha256, row.content_sha256, NOW,
    )  # fmt: skip
    with pytest.raises(psycopg.errors.CheckViolation):
        store.save_archive(wrong_month, replaces=None)


# The locked delete ------------------------------------------------------------------------------


def test_delete_removes_exactly_the_archived_old_minutes(
    pool: ConnectionPool, inst: Instrument
) -> None:
    store = PostgresArchiveStore(pool)
    sep = september()
    other_tf = hourly_bars(SEP_START, SEP_START + timedelta(hours=3)).with_columns(
        pl.lit(1.0).alias("v")
    )
    put_minutes(pool, inst, sep)
    put_minutes(pool, inst, other_tf, Timeframe.M15)
    put_minutes(pool, inst, hourly_bars(utc(2026, 10, 1), utc(2026, 10, 2)))
    assert store.save_archive(archive_row(inst, SEP, sep), replaces=None)
    out = delete(store, inst, sep)
    expected = sep.filter(pl.col("ts_open") < utc(2026, 9, 22)).height
    assert out.deleted == expected
    assert out.skipped is None
    left = read_all(pool, inst)
    assert left.filter(pl.col("ts_open") < SEP_START + timedelta(days=21)).is_empty()
    assert left.filter(pl.col("ts_open") >= utc(2026, 9, 22)).height == sep.height - expected + 24
    assert (
        PostgresCandleStore(pool)
        .read_candles(inst.id, Timeframe.M15, start=None, end=None, limit=10)
        .height
        == 3
    )
    row = store.archived_month(inst.id, SEP)
    assert row is not None
    assert row.deleted_before == utc(2026, 9, 22)
    assert SEP in store.months_to_compact(utc(2026, 10, 2))
    assert SEP not in store.months_to_compact(utc(2026, 9, 30))
    # Another instrument's rows are untouched, and deleting again deletes nothing.
    assert delete(store, inst, sep).deleted == 0


def test_delete_refuses_when_anything_differs(pool: ConnectionPool, inst: Instrument) -> None:
    store = PostgresArchiveStore(pool)
    sep = september()
    put_minutes(pool, inst, sep)
    assert store.save_archive(archive_row(inst, SEP, sep), replaces=None)
    first = utc(2026, 9, 1)

    def changed(**cols: object) -> pl.DataFrame:
        return sep.with_columns(
            *[
                pl.when(pl.col("ts_open") == first).then(pl.lit(v)).otherwise(pl.col(k)).alias(k)
                for k, v in cols.items()
            ]
        )

    cases = {
        "ulp": changed(c=math.nextafter(float(sep["c"][0]), 1e9)),
        "contract": changed(contract_symbol="BTCU6"),
        "spike": changed(is_spike=True),
        "missing": sep.filter(pl.col("ts_open") != first),
    }
    for name, content in cases.items():
        out = delete(store, inst, content, sha=archive_row(inst, SEP, sep).content_sha256)
        assert out.skipped == "rows differ from the archive", name
    assert read_all(pool, inst).height == sep.height
    wrong = delete(store, inst, sep, sha="f" * 64)
    assert wrong.skipped == "archive changed"
    assert read_all(pool, inst).height == sep.height


def test_delete_refuses_while_a_backfill_holds_its_lock(
    pool: ConnectionPool, inst: Instrument
) -> None:
    assert URL is not None
    store = PostgresArchiveStore(pool)
    sep = september()
    put_minutes(pool, inst, sep)
    assert store.save_archive(archive_row(inst, SEP, sep), replaces=None)
    with hold_backfill_lock(inst.id, conninfo=URL):
        out = delete(store, inst, sep)
        assert out.skipped == "backfill running"
    with hold_backfill_lock(2_000_000_000, conninfo=URL):  # a spike peer of the instrument
        peer = delete(store, inst, sep, guards=(inst.id, 2_000_000_000))
        assert peer.skipped == "backfill running"
    assert read_all(pool, inst).height == sep.height
    assert delete(store, inst, sep).deleted > 0


def test_delete_refuses_while_a_backfill_stored_a_step_recently(
    pool: ConnectionPool, inst: Instrument
) -> None:
    store = PostgresArchiveStore(pool)
    sep = september()
    put_minutes(pool, inst, sep)
    assert store.save_archive(archive_row(inst, SEP, sep), replaces=None)
    progress = PostgresProgressStore(pool)
    progress.save_progress(inst.id, Timeframe.M1, SEP_START, utc(2026, 9, 8), datetime.now(UTC))
    try:
        assert delete(store, inst, sep).skipped == "backfill active"
        assert delete(store, inst, sep, quiet=0).deleted > 0
    finally:
        with pool.connection() as conn:
            conn.execute("delete from backfill_progress where instrument_id = %s", [inst.id])


def test_a_backfill_step_holds_the_lock_and_stamps_its_own_time(
    pool: ConnectionPool, inst: Instrument
) -> None:
    assert URL is not None
    store = PostgresArchiveStore(pool)
    sep = september()
    put_minutes(pool, inst, sep)
    assert store.save_archive(archive_row(inst, SEP, sep), replaces=None)
    outcomes: list[str | None] = []

    def fetch(lo: datetime, hi: datetime) -> pl.DataFrame:
        outcomes.append(delete(store, inst, sep, quiet=0).skipped)  # as the nightly job would
        return hourly_bars(lo, hi, price=500.0)

    candles = PostgresCandleStore(pool)
    progress = PostgresProgressStore(pool)
    backfill = BarBackfill(
        CandleService(candles, DataSettings()),
        progress,
        [inst],
        guard=lambda instrument: hold_backfill_locks([instrument.id], conninfo=URL),
    )
    try:
        backfill.run(
            inst,
            Timeframe.M1,
            fetch,
            start=utc(2026, 11, 2),
            end=utc(2026, 11, 3),
            chunk=timedelta(days=1),
        )
        assert outcomes == ["backfill running"]
        row = progress.progress(inst.id, Timeframe.M1)
        assert row is not None
        assert read_all(pool, inst).height > 0
        # The lock is released after the step.
        assert delete(store, inst, sep, quiet=0).deleted > 0
    finally:
        with pool.connection() as conn:
            conn.execute("delete from backfill_progress where instrument_id = %s", [inst.id])


def test_progress_time_is_the_time_of_the_step(pool: ConnectionPool, inst: Instrument) -> None:
    progress = PostgresProgressStore(pool)
    progress.save_progress(inst.id, Timeframe.M1, SEP_START, utc(2026, 9, 8), utc(2026, 9, 8))
    first = progress.progress(inst.id, Timeframe.M1)
    assert first is not None
    later = utc(2026, 9, 8, 0, 20)
    progress.save_progress(inst.id, Timeframe.M1, SEP_START, utc(2026, 9, 15), later)
    second = progress.progress(inst.id, Timeframe.M1)
    assert second is not None
    assert second.updated_at == later
    assert second.updated_at > first.updated_at
    with pool.connection() as conn:
        conn.execute("delete from backfill_progress where instrument_id = %s", [inst.id])


def test_delete_waits_for_a_running_ingest(pool: ConnectionPool, inst: Instrument) -> None:
    store = PostgresArchiveStore(pool)
    sep = september()
    put_minutes(pool, inst, sep)
    assert store.save_archive(archive_row(inst, SEP, sep), replaces=None)
    result: list[object] = []
    with pool.connection() as holder, holder.transaction():
        holder.execute("select pg_advisory_xact_lock(%s::int, %s::int)", [LOCK_NAMESPACE, inst.id])
        worker = threading.Thread(target=lambda: result.append(delete(store, inst, sep)))
        worker.start()
        worker.join(0.5)
        assert worker.is_alive()
        assert read_all(pool, inst).height == sep.height
    worker.join(5)
    assert not worker.is_alive()
    assert result
    assert read_all(pool, inst).filter(pl.col("ts_open") < utc(2026, 9, 22)).is_empty()


def test_delete_needs_only_one_pool_connection(inst: Instrument) -> None:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=3, open=True) as single:
        store = PostgresArchiveStore(single)
        with single.connection() as conn:
            conn.execute("select 1")
        sep = september()
        put_minutes(single, inst, sep)
        assert store.save_archive(archive_row(inst, SEP, sep), replaces=None)
        out = delete(store, inst, sep)
        assert out.deleted > 0
        with hold_backfill_lock(inst.id, conninfo=URL):
            assert delete(store, inst, sep).skipped == "backfill running"
        with store.run_lock() as held:
            assert held
        store.compact_month(date(2011, 9, 1), lock_timeout_s=1)


def test_run_lock_is_exclusive(pool: ConnectionPool) -> None:
    store = PostgresArchiveStore(pool)
    with store.run_lock() as first:
        assert first
        with store.run_lock() as second:
            assert not second
    with store.run_lock() as again:
        assert again


# Compaction -------------------------------------------------------------------------------------


def test_compaction_vacuums_a_partition_and_waits_when_it_is_busy(
    pool: ConnectionPool, inst: Instrument
) -> None:
    store = PostgresArchiveStore(pool)
    month = date(2011, 9, 1)
    put_minutes(pool, inst, hourly_bars(utc(2011, 9, 5), utc(2011, 9, 6)))
    with pool.connection() as conn:
        conn.execute(
            "insert into candle_compaction (month, deleted_at) values (%s, now()) "
            "on conflict (month) do update set deleted_at = now(), compacted_at = null",
            [month],
        )
        part = conn.execute(
            "select partition_schema, partition_table "
            "from partman.show_partition_name('public.candle', '2011-09-01')"
        ).fetchone()
    assert part is not None
    assert month in store.months_to_compact(utc(2011, 10, 1))
    assert month not in store.months_to_compact(utc(2011, 9, 30))
    name = f'"{part[0]}"."{part[1]}"'
    with pool.connection() as blocker, blocker.transaction():
        blocker.execute(f"lock table {name} in access share mode")
        started = time.monotonic()
        assert not store.compact_month(month, lock_timeout_s=0.2)
        assert time.monotonic() - started < 3
    with pool.connection() as conn:
        row = conn.execute(
            "select compacted_at from candle_compaction where month = %s", [month]
        ).fetchone()
        assert row is not None
        assert row[0] is None
    with pool.connection() as conn:
        before = conn.execute(f"select pg_relation_filenode('{name}')").fetchone()
    assert store.compact_month(month, lock_timeout_s=5)
    with pool.connection() as conn:
        after = conn.execute(f"select pg_relation_filenode('{name}')").fetchone()
    assert before is not None
    assert after is not None
    assert before[0] != after[0]  # VACUUM FULL really rewrote the partition
    assert month not in store.months_to_compact(utc(2011, 10, 1))
    # The connection went back to the pool in its normal mode: set local still works.
    with pool.connection() as conn, conn.transaction():
        conn.execute("set local extra_float_digits = 3")
        assert conn.autocommit is False
    assert read_all(pool, inst).height == 24


# End to end ---------------------------------------------------------------------------------------


def test_end_to_end_with_temporary_files(
    pool: ConnectionPool, inst: Instrument, tmp_path: Path
) -> None:
    bars = hourly_bars(utc(2026, 7, 1), NOW, price=64000.1)
    put_minutes(pool, inst, bars)
    store = PostgresArchiveStore(pool)
    storage = DirectoryStorage(tmp_path / "bucket")
    candles = PostgresCandleStore(pool)
    archiver = OneMinuteArchiver(store, storage, candles, settings=DataSettings, clock=lambda: NOW)
    run = archiver.run(NOW, keys=[inst.key])
    assert [r.month.month for r in run.months if r.month] == [7, 8, 9, 10, 11]
    assert {r.action for r in run.months} == {MonthAction.ARCHIVED}
    assert [m.month for m in store.archived(inst.id)] == [date(2026, m, 1) for m in range(7, 12)]
    left = read_all(pool, inst)
    assert left["ts_open"].min() == utc(2026, 9, 21)
    history = OneMinuteHistory(store, storage)
    assert history.read(inst, utc(2026, 7, 1), NOW).equals(conform(bars))
    assert len(list((tmp_path / "bucket").rglob("*.parquet"))) == 5
    before = sorted(p.name for p in (tmp_path / "bucket").rglob("*.parquet"))
    again = archiver.run(NOW, keys=[inst.key])
    assert sorted(p.name for p in (tmp_path / "bucket").rglob("*.parquet")) == before
    assert {r.action for r in again.months} == {MonthAction.UNCHANGED}
    assert sum(r.deleted for r in again.months) == 0


def test_the_database_size(pool: ConnectionPool) -> None:
    assert PostgresArchiveStore(pool).database_bytes() > 0
