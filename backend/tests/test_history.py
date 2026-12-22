"""The 1m history reader: archive plus Postgres, in ranges, with a cache and a model test."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.data.archive import ArchiveCorrupt, ArchiveError, retention_cutoff, settled_before
from swellchart.data.archiver import OneMinuteArchiver
from swellchart.data.frame import CANDLE_SCHEMA, conform, empty_candles
from swellchart.data.history import OneMinuteHistory
from swellchart.domain import Timeframe
from swellchart.settings import DataSettings
from tests.archive_fakes import NOW, MemoryArchiveStore, MemoryStorage, utc
from tests.data_fakes import BINANCE, MemoryCandleStore
from tests.test_archiver import Scene, make_scene


def archived_scene() -> tuple[Scene, MemoryStorage]:
    scene = make_scene()
    assert isinstance(scene.storage, MemoryStorage)
    scene.run(delete=False)
    return scene, scene.storage


def test_postgres_wins_over_the_archive() -> None:
    scene, _ = archived_scene()
    frame = scene.minutes().with_columns(
        pl.when(pl.col("ts_open") == utc(2026, 8, 3, 5))
        .then(777.0)
        .otherwise(pl.col("c"))
        .alias("c")
    )
    scene.candles.bars[(BINANCE.id, Timeframe.M1)] = frame
    back = scene.history.read(BINANCE, utc(2026, 8, 3, 5), utc(2026, 8, 3, 6))
    assert back["c"].to_list() == [777.0]


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (utc(2026, 7, 10, 5), utc(2026, 7, 12)),  # inside a month
        (utc(2026, 7, 30), utc(2026, 8, 2)),  # across two
        (utc(2026, 7, 15), utc(2026, 9, 15)),  # across three
        (utc(2026, 8, 1), utc(2026, 9, 1)),  # exactly a month
        (utc(2026, 8, 31, 23), utc(2026, 9, 1, 1)),  # either side of a boundary
    ],
)
def test_ranges_are_half_open(start: datetime, end: datetime) -> None:
    scene, _ = archived_scene()
    back = scene.history.read(BINANCE, start, end)
    expected = scene.original.filter((pl.col("ts_open") >= start) & (pl.col("ts_open") < end))
    assert back.equals(expected)
    assert back.schema == pl.Schema(CANDLE_SCHEMA)


def test_empty_and_naive_ranges() -> None:
    scene, _ = archived_scene()
    assert scene.history.read(BINANCE, utc(2026, 8, 1), utc(2026, 8, 1)).equals(empty_candles())
    assert scene.history.read(BINANCE, utc(2020, 1, 1), utc(2020, 2, 1)).equals(empty_candles())
    with pytest.raises(ValueError, match="naive"):
        scene.history.read(BINANCE, datetime(2026, 8, 1), utc(2026, 8, 2))  # noqa: DTZ001
    with pytest.raises(ValueError, match="naive"):
        scene.history.read(BINANCE, utc(2026, 8, 1), datetime(2026, 8, 2))  # noqa: DTZ001


def test_iter_months_yields_one_frame_per_month() -> None:
    scene, _ = archived_scene()
    frames = list(scene.history.iter_months(BINANCE, utc(2026, 7, 15), utc(2026, 10, 3)))
    assert len(frames) == 4
    for frame, month in zip(frames, (7, 8, 9, 10), strict=True):
        assert set(frame["ts_open"].dt.month().to_list()) == {month}
    assert frames[0]["ts_open"].min() == utc(2026, 7, 15)


def test_cache_keeps_recent_months() -> None:
    scene, storage = archived_scene()
    storage.gets.clear()
    scene.history.read(BINANCE, utc(2026, 7, 1), utc(2026, 8, 1))
    scene.history.read(BINANCE, utc(2026, 7, 5), utc(2026, 7, 6))
    assert len(storage.gets) == 1
    small = OneMinuteHistory(scene.store, storage, cached_months=1)
    storage.gets.clear()
    for month in (7, 8, 7, 8):
        small.read(BINANCE, utc(2026, month, 1), utc(2026, month, 2))
    assert len(storage.gets) == 4


def test_a_manifest_that_moved_is_retried() -> None:
    scene, storage = archived_scene()
    old = scene.store.archived_month(BINANCE.id, date(2026, 10, 1))
    assert old is not None
    frame = scene.minutes().with_columns(
        pl.when(pl.col("ts_open") == utc(2026, 10, 5, 3))
        .then(True)
        .otherwise(pl.col("is_spike"))
        .alias("is_spike")
    )
    scene.candles.bars[(BINANCE.id, Timeframe.M1)] = frame
    scene.run(delete=False)  # moves October to a new version and removes the old object
    assert old.object_path not in storage.objects
    calls = {"n": 0}
    real = scene.store.archived_month

    def stale(instrument_id: int, month: date) -> object:
        calls["n"] += 1
        return old if calls["n"] == 1 else real(instrument_id, month)

    scene.store.archived_month = stale  # type: ignore[method-assign,assignment]
    back = scene.history.read(BINANCE, utc(2026, 10, 5, 3), utc(2026, 10, 5, 4))
    assert back["is_spike"].to_list() == [True]


def test_a_missing_object_raises() -> None:
    scene, storage = archived_scene()
    row = scene.store.archived_month(BINANCE.id, date(2026, 10, 1))
    assert row is not None
    storage.lost.add(row.object_path)
    with pytest.raises(ArchiveError, match="missing"):
        scene.history.read(BINANCE, utc(2026, 10, 1), utc(2026, 10, 2))


def test_a_corrupt_object_raises_instead_of_returning_partial_data() -> None:
    scene, storage = archived_scene()
    row = scene.store.archived_month(BINANCE.id, date(2026, 10, 1))
    assert row is not None
    storage.corrupt.add(row.object_path)
    with pytest.raises(ArchiveCorrupt):
        scene.history.read(BINANCE, utc(2026, 9, 25), utc(2026, 10, 5))


def test_reads_are_the_same_before_and_after_the_delete() -> None:
    scene, _ = archived_scene()
    before = scene.history.read(BINANCE, utc(2026, 7, 1), NOW)
    scene.run()
    assert scene.minutes().height < scene.original.height
    fresh = OneMinuteHistory(scene.store, scene.storage)
    assert fresh.read(BINANCE, utc(2026, 7, 1), NOW).equals(before)
    assert before.equals(scene.original)


# A model test: a dict of minute -> row, written and archived in any order -------------------

_op = st.one_of(
    st.tuples(
        st.just("bar"),
        st.integers(0, 5),
        st.integers(0, 27),
        st.integers(0, 1439),
        st.integers(1, 1000),
        st.booleans(),
        st.sampled_from([None, "BTCZ6"]),
    ),
    st.tuples(st.just("run"), st.integers(0, 40)),
)


@settings(max_examples=50, deadline=None)
@given(ops=st.lists(_op, max_size=25))
def test_history_matches_a_model(ops: list[tuple[object, ...]]) -> None:
    candles = MemoryCandleStore()
    storage = MemoryStorage()
    store = MemoryArchiveStore(candles)
    now = utc(2026, 6, 15, 3, 30)
    archiver = OneMinuteArchiver(store, storage, candles, settings=DataSettings, clock=lambda: now)
    history = OneMinuteHistory(store, storage)
    model: dict[datetime, dict[str, object]] = {}
    for op in ops:
        if op[0] == "bar":
            _, month, day, minute, price, spike, contract = op
            ts = utc(2026, 5 + int(month), 1 + int(day)) + timedelta(minutes=int(minute))  # type: ignore[call-overload]
            row: dict[str, object] = {
                "ts_open": ts,
                "o": float(price),  # type: ignore[arg-type]
                "h": float(price) + 1,  # type: ignore[arg-type]
                "l": float(price) - 1,  # type: ignore[arg-type]
                "c": float(price),  # type: ignore[arg-type]
                "v": 1.0,
                "contract_symbol": contract,
                "is_spike": spike,
            }
            model[ts] = row
            old = candles.bars.get((BINANCE.id, Timeframe.M1), empty_candles())
            new = pl.DataFrame([row], schema=CANDLE_SCHEMA)
            candles.bars[(BINANCE.id, Timeframe.M1)] = conform(pl.concat([old, new]))
        else:
            now = now + timedelta(days=int(op[1]))  # type: ignore[call-overload]
            run = archiver.run(now, keys=[BINANCE.key])
            assert all(r.action.value != "failed" for r in run.months)
            cutoff = retention_cutoff(now, 90)
            left = candles.bars.get((BINANCE.id, Timeframe.M1), empty_candles())
            # No faults or backfills here, so every settled month lost its rows before the cutoff.
            limit = min(cutoff, settled_before(now, 7))
            assert left.filter(pl.col("ts_open") < limit).is_empty()
        expected = (
            conform(pl.DataFrame(list(model.values()), schema=CANDLE_SCHEMA))
            if model
            else empty_candles()
        )
        got = history.read(BINANCE, utc(2026, 5, 1), utc(2026, 12, 1))
        assert got.equals(expected)
        assert sorted(storage.objects) == sorted(r.object_path for r in store.rows.values())


def test_last_before_finds_the_newest_archived_bar() -> None:
    scene, _ = archived_scene()
    scene.run()  # July to mid-September are now only in the archive
    assert scene.minutes().item(0, "ts_open") > utc(2026, 9, 1)
    bar = scene.history.last_before(BINANCE, utc(2026, 8, 15, 0, 30))
    assert bar is not None
    assert bar.ts_open == utc(2026, 8, 15)
    # Exclusive: a bar exactly at `ts` is not before it; the bar of the previous month is found
    # when the month of `ts` has none before it.
    bar = scene.history.last_before(BINANCE, utc(2026, 8, 1))
    assert bar is not None
    assert bar.ts_open == utc(2026, 7, 31, 23)
    assert scene.history.last_before(BINANCE, utc(2026, 7, 1)) is None
