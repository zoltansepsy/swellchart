"""The last step of the README's Bitcoin runbook on Postgres (SWELLCHART_TEST_DATABASE_URL, else
skipped): with the old 1m bars already moved to the Parquet archive, `gaps history`, `gaps fills`
and `gaps seed` for BTC@cme-continuous find the old gaps, fill them from the archive and write no
alerts."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.archive_store import PostgresArchiveStore
from swellchart.data.archiver import OneMinuteArchiver
from swellchart.data.cme_store import PostgresCmeStore
from swellchart.data.frame import Instrument
from swellchart.data.history import OneMinuteHistory
from swellchart.data.session_store import load_session_calendar
from swellchart.data.storage import DirectoryStorage
from swellchart.data.store import PostgresCandleStore
from swellchart.data_cli import main
from swellchart.db import exact_connection
from swellchart.domain import Timeframe
from swellchart.gaps.cli import GapsCliDeps
from swellchart.gaps.fill_cli import FillCliDeps
from swellchart.gaps.fill_store import PostgresFillStore
from swellchart.gaps.fvg_store import PostgresFvgStore
from swellchart.gaps.job import SessionGapDetector
from swellchart.gaps.seed_store import PostgresSeedStore
from swellchart.gaps.store import PostgresGapStore
from swellchart.settings import AnalysisSettings, DataSettings
from tests.archive_fakes import utc
from tests.session_fakes import open_minutes

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

KEY = "BTC@cme-continuous"
NOW = utc(2026, 12, 21, 3, 30)


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=4, open=True) as pool:
        yield pool


@pytest.fixture
def btc(pool: ConnectionPool) -> Iterator[Instrument]:
    """The migrated instrument (the CLI knows it by this key), emptied again afterwards."""
    candles = PostgresCandleStore(pool)
    inst = next(i for i in candles.instruments() if i.key == KEY)
    with pool.connection() as conn:
        for table in ("candle", "gap", "candle_archive"):
            query = f"select 1 from {table} where instrument_id = %s limit 1"  # noqa: S608
            assert conn.execute(query, [inst.id]).fetchone() is None, f"{table} is not empty"
        compaction = conn.execute(
            "select month, deleted_at, compacted_at from candle_compaction"
        ).fetchall()
    yield inst
    with pool.connection() as conn:
        conn.execute("delete from event where payload->>'instrument' = %s", [inst.key])
        for table in (
            "gap_fill_watermark",
            "gap",
            "session_break",
            "candle_archive",
            "candle",
            "candle_change",
            "candle_version",
        ):
            conn.execute(f"delete from {table} where instrument_id = %s", [inst.id])  # noqa: S608
        conn.execute("delete from candle_compaction")
        for row in compaction:
            conn.execute(
                "insert into candle_compaction (month, deleted_at, compacted_at) "
                "values (%s, %s, %s)",
                list(row),
            )


def query(pool: ConnectionPool, sql: str, *params: object) -> list[tuple[Any, ...]]:
    with exact_connection(pool) as conn:
        return conn.execute(sql, list(params)).fetchall()


def test_the_last_runbook_step_reads_the_old_minutes_from_the_archive(
    pool: ConnectionPool, btc: Instrument, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    schedule = load_session_calendar(pool).schedule("cme-crypto")
    # Three July weeks: up over the first weekend (100 -> 130), down through it over the second
    # (130 -> 90, which fills the first gap and leaves the second unfilled: the flat bars' half
    # point of range only reaches into it), and a recent week that stays in Postgres.
    weeks = [
        (utc(2026, 7, 5, 22), 100.0),
        (utc(2026, 7, 12, 22), 130.0),
        (utc(2026, 7, 19, 22), 90.0),
        (utc(2026, 12, 13, 23), 90.0),
    ]
    bars = pl.concat(
        [open_minutes(schedule, lo, lo + timedelta(days=5), price) for lo, price in weeks]
    )
    candles = PostgresCandleStore(pool)
    with candles.session() as s:
        s.upsert(btc.id, Timeframe.M1, bars)
    archive = PostgresArchiveStore(pool)
    storage = DirectoryStorage(tmp_path / "bucket")
    OneMinuteArchiver(archive, storage, candles, settings=DataSettings, clock=lambda: NOW).run(
        NOW, keys=[KEY]
    )
    oldest = candles.first_ts(btc.id, Timeframe.M1)
    assert oldest is not None
    assert oldest >= utc(2026, 12, 13)  # July is in the archive only

    history = OneMinuteHistory(archive, storage)
    fills = FillCliDeps(
        candles, PostgresFillStore(pool), PostgresFvgStore(pool), lambda: history, True,
        AnalysisSettings, lambda: NOW,
    )  # fmt: skip
    deps = GapsCliDeps(
        lambda: load_session_calendar(pool),
        candles,
        lambda cal: SessionGapDetector(
            cal,
            history,
            PostgresCmeStore(pool),
            PostgresGapStore(pool),
            AnalysisSettings,
            candles.instruments,
        ),
        PostgresGapStore(pool),
        AnalysisSettings,
        lambda: NOW,
        fills=lambda: fills,
        seeds=lambda: PostgresSeedStore(pool),
    )
    events = query(pool, "select count(*) from event")
    for command in (
        ("history", KEY, "--dry-run"),
        ("history", KEY),
        ("fills", KEY),
        ("seed", "--dry-run"),
        ("seed",),
    ):
        assert main(["gaps", *command], gaps_deps=lambda: deps) == 0, capsys.readouterr()
    out = capsys.readouterr().out
    assert "no 1m data, nothing to do" not in out  # empty months are only "skipped"
    assert "seed BTC@cme-continuous: 14 rows (14 inserted" in out

    july = query(
        pool,
        "select direction, status, filled_at from gap where instrument_id = %s "
        "and source = 'computed' and formed_at >= %s and formed_at < %s order by formed_at",
        btc.id,
        utc(2026, 7, 6),
        utc(2026, 7, 27),
    )
    assert [(d, status) for d, status, _ in july[:2]] == [("up", "filled"), ("down", "partial")]
    assert july[0][2] == utc(2026, 7, 19, 22, 1)  # the close of the third week's first minute
    assert july[1][2] is None
    assert query(pool, "select count(*) from event") == events
