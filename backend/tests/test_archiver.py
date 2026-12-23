"""The archive run: archive, verify, delete, compact. Fake storage and in-memory stores."""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from swellchart.data.archive import ArchivedMonth, object_path
from swellchart.data.archiver import (
    ArchiveRun,
    MonthAction,
    MonthReport,
    OneMinuteArchiver,
)
from swellchart.data.frame import conform
from swellchart.data.history import OneMinuteHistory
from swellchart.data.service import CandleService
from swellchart.data.storage import DirectoryStorage, ObjectStorage, StorageError
from swellchart.domain import InstrumentKind, Timeframe
from swellchart.settings import DataSettings
from tests.archive_fakes import (
    NOW,
    MemoryArchiveStore,
    MemoryStorage,
    hourly_bars,
    utc,
)
from tests.data_fakes import BINANCE, BYBIT, CME_BTC, CME_ES, MemoryCandleStore, ins, minute_bars

START = utc(2026, 7, 1)
CUTOFF = utc(2026, 9, 21)


@dataclass
class Scene:
    candles: MemoryCandleStore
    store: MemoryArchiveStore
    storage: ObjectStorage
    archiver: OneMinuteArchiver
    history: OneMinuteHistory
    original: pl.DataFrame
    settings: DataSettings = field(default_factory=DataSettings)

    def minutes(self, instrument_id: int = BINANCE.id) -> pl.DataFrame:
        return self.candles.bars[(instrument_id, Timeframe.M1)]

    def run(self, now: datetime = NOW, **kwargs: object) -> ArchiveRun:
        return self.archiver.run(now, **kwargs)  # type: ignore[arg-type]

    def by_month(self, run: ArchiveRun) -> dict[int, MonthReport]:
        return {r.month.month: r for r in run.months if r.month and r.instrument == BINANCE.key}


def make_scene(
    storage: ObjectStorage | None = None,
    settings: DataSettings | None = None,
    instruments: tuple[object, ...] | None = None,
) -> Scene:
    candles = MemoryCandleStore() if instruments is None else MemoryCandleStore(instruments)  # type: ignore[arg-type]
    original = hourly_bars(START, NOW)
    candles.bars[(BINANCE.id, Timeframe.M1)] = original
    candles.bars[(BINANCE.id, Timeframe.M15)] = minute_bars(
        START, [(1, 2, 0.5, 1)] * 4, tf=Timeframe.M15
    )
    storage = storage or MemoryStorage()
    store = MemoryArchiveStore(candles)
    data = settings or DataSettings()
    archiver = OneMinuteArchiver(store, storage, candles, settings=lambda: data, clock=lambda: NOW)
    return Scene(
        candles, store, storage, archiver, OneMinuteHistory(store, storage), original, data
    )


@pytest.fixture(params=["memory", "directory"])
def scene(request: pytest.FixtureRequest, tmp_path: Path) -> Scene:
    if request.param == "memory":
        return make_scene()
    return make_scene(DirectoryStorage(tmp_path / "bucket"))


def memory_scene() -> tuple[Scene, MemoryStorage]:
    scene = make_scene()
    assert isinstance(scene.storage, MemoryStorage)
    return scene, scene.storage


# The main scene -------------------------------------------------------------------------------


def test_first_run_archives_settled_months_and_deletes_old_minutes(scene: Scene) -> None:
    run = scene.run()
    reports = scene.by_month(run)
    assert sorted(reports) == [7, 8, 9, 10, 11]  # December is not settled
    assert {r.action for r in reports.values()} == {MonthAction.ARCHIVED}
    rows = {m: scene.store.archived_month(BINANCE.id, date(2026, m, 1)) for m in range(7, 12)}
    assert all(row is not None for row in rows.values())
    assert scene.store.archived_month(BINANCE.id, date(2026, 12, 1)) is None
    jul = rows[7]
    assert jul is not None
    assert jul.first_ts == utc(2026, 7, 1)
    assert jul.last_ts == utc(2026, 7, 31, 23)
    assert jul.row_count == 31 * 24
    assert jul.object_path == object_path(BINANCE.key, date(2026, 7, 1), jul.content_sha256)
    left = scene.minutes()
    assert left["ts_open"].min() == CUTOFF
    assert scene.original.filter(pl.col("ts_open") >= CUTOFF).equals(left)
    assert scene.candles.bars[(BINANCE.id, Timeframe.M15)].height == 4
    deleted_before = {m: (row.deleted_before if row else None) for m, row in rows.items()}
    assert deleted_before == {
        7: utc(2026, 8, 1),
        8: utc(2026, 9, 1),
        9: CUTOFF,
        10: None,
        11: None,
    }
    assert reports[7].deleted == 31 * 24
    assert reports[10].deleted == 0
    assert scene.history.read(BINANCE, START, NOW).equals(scene.original)


def test_a_second_run_changes_nothing() -> None:
    scene, storage = memory_scene()
    scene.run()
    puts, gets = len(storage.puts), len(storage.gets)
    run = scene.run()
    assert len(storage.puts) == puts
    assert len(storage.gets) - gets == 1  # September, which still needs its delete check
    assert all(r.action is MonthAction.UNCHANGED for r in run.months)
    assert sum(r.deleted for r in run.months) == 0
    assert run.compacted == ()


def test_a_week_later_deletes_one_more_whole_week() -> None:
    scene, _ = memory_scene()
    scene.run()
    # The cutoff only moves on Mondays: the next day deletes nothing.
    assert scene.by_month(scene.run(NOW + timedelta(days=1)))[9].deleted == 0
    run = scene.run(NOW + timedelta(days=7))
    assert scene.by_month(run)[9].deleted == 7 * 24
    row = scene.store.archived_month(BINANCE.id, date(2026, 9, 1))
    assert row is not None
    assert row.deleted_before == utc(2026, 9, 28)
    assert scene.minutes()["ts_open"].min() == utc(2026, 9, 28)


def test_settings_decide_what_is_archived_and_deleted() -> None:
    scene, _ = memory_scene()
    run = scene.run(utc(2026, 12, 5, 3, 30))
    assert 11 not in scene.by_month(run)  # November is not seven days over yet
    assert 10 in scene.by_month(run)
    # Rows older than the cutoff of a month that is not settled stay.
    short = make_scene(settings=DataSettings(one_minute_days_in_postgres=1))
    short.run()
    # December is older than the cutoff (1 day) but not settled: archived never, deleted never.
    assert short.minutes()["ts_open"].min() == utc(2026, 12, 1)
    assert short.store.archived_month(BINANCE.id, date(2026, 12, 1)) is None
    assert short.store.archived_month(BINANCE.id, date(2026, 11, 1)) is not None


def test_nothing_is_deleted_without_a_verified_archive() -> None:
    # (a) the upload fails
    scene, storage = memory_scene()
    storage.fail_puts = 1
    run = scene.run()
    reports = scene.by_month(run)
    assert reports[7].action is MonthAction.FAILED
    assert scene.store.archived_month(BINANCE.id, date(2026, 7, 1)) is None
    assert scene.minutes().filter(pl.col("ts_open") < utc(2026, 8, 1)).height == 31 * 24
    assert reports[8].action is MonthAction.ARCHIVED

    # (b) the uploaded object comes back damaged
    scene, storage = memory_scene()
    storage.corrupt_parts = {"2026-07"}
    run = scene.run()
    assert scene.by_month(run)[7].action is MonthAction.FAILED
    assert not [p for p in storage.objects if "2026-07" in p]
    assert scene.store.archived_month(BINANCE.id, date(2026, 7, 1)) is None
    assert scene.minutes().filter(pl.col("ts_open") < utc(2026, 8, 1)).height == 31 * 24


def test_a_corrupt_archive_of_a_partly_deleted_month_stops_everything() -> None:
    scene, storage = memory_scene()
    scene.run()
    sept = scene.store.archived_month(BINANCE.id, date(2026, 9, 1))
    assert sept is not None
    storage.corrupt.add(sept.object_path)
    puts = len(storage.puts)
    run = scene.run(NOW + timedelta(days=7))
    report = scene.by_month(run)[9]
    assert report.action is MonthAction.FAILED
    assert "--replace-corrupt" in report.note
    assert len(storage.puts) == puts
    assert scene.minutes()["ts_open"].min() == CUTOFF  # nothing more deleted

    # Replacing it before the month is back in Postgres is refused, and the file is kept.
    run = scene.run(NOW + timedelta(days=7), replace_corrupt=True)
    report = scene.by_month(run)[9]
    assert report.action is MonthAction.FAILED
    assert "re-backfill the month first" in report.note
    assert sept.object_path in storage.objects
    assert scene.store.archived_month(BINANCE.id, date(2026, 9, 1)) == sept
    assert scene.minutes()["ts_open"].min() == CUTOFF

    # The operator re-backfills the month, then replaces the file.
    full = scene.original.filter(
        (pl.col("ts_open") >= utc(2026, 9, 1)) & (pl.col("ts_open") < utc(2026, 10, 1))
    )
    scene.candles.bars[(BINANCE.id, Timeframe.M1)] = conform(pl.concat([full, scene.minutes()]))
    run = scene.run(NOW + timedelta(days=7), replace_corrupt=True)
    report = scene.by_month(run)[9]
    assert report.action is MonthAction.UPDATED
    assert report.deleted > 0
    assert scene.history.read(BINANCE, utc(2026, 9, 1), utc(2026, 10, 1)).equals(full)
    # The damaged file moved to corrupt/ instead of being deleted.
    assert [p for p in storage.objects if p.startswith("corrupt/")]
    assert not storage.corrupt  # the path holds a fresh, good object again
    assert sept.object_path in storage.objects


def test_a_lost_object_of_a_whole_month_is_rewritten_from_postgres() -> None:
    scene, storage = memory_scene()
    scene.run(delete=False)
    jul = scene.store.archived_month(BINANCE.id, date(2026, 7, 1))
    assert jul is not None
    storage.lost.add(jul.object_path)
    run = scene.run()
    report = scene.by_month(run)[7]
    assert report.action is MonthAction.UPDATED
    assert report.deleted == 31 * 24
    assert scene.history.read(BINANCE, START, NOW).equals(scene.original)


def test_changed_rows_get_a_new_version() -> None:
    scene, storage = memory_scene()
    scene.run()
    old = scene.store.archived_month(BINANCE.id, date(2026, 10, 1))
    assert old is not None
    frame = scene.minutes()
    flipped = frame.with_columns(
        pl.when(pl.col("ts_open") == utc(2026, 10, 5, 3))
        .then(True)
        .otherwise(pl.col("is_spike"))
        .alias("is_spike")
    )
    scene.candles.bars[(BINANCE.id, Timeframe.M1)] = flipped
    run = scene.run()
    assert scene.by_month(run)[10].action is MonthAction.UPDATED
    new = scene.store.archived_month(BINANCE.id, date(2026, 10, 1))
    assert new is not None
    assert new.object_path != old.object_path
    assert old.object_path not in storage.objects
    assert new.object_path in storage.objects
    assert sorted(storage.objects) == sorted(r.object_path for r in scene.store.rows.values())


def test_a_reinserted_old_bar_is_archived_and_deleted_again() -> None:
    scene, _ = memory_scene()
    scene.run()
    bar = scene.original.filter(pl.col("ts_open") == utc(2026, 7, 1)).with_columns(
        pl.lit(555.0).alias("c")
    )
    scene.candles.bars[(BINANCE.id, Timeframe.M1)] = conform(pl.concat([bar, scene.minutes()]))
    run = scene.run()
    report = scene.by_month(run)[7]
    assert report.action is MonthAction.UPDATED
    assert report.deleted == 1
    back = scene.history.read(BINANCE, utc(2026, 7, 1), utc(2026, 7, 1, 1))
    assert back["c"].to_list() == [555.0]
    assert scene.minutes()["ts_open"].min() == CUTOFF


def test_a_write_between_archive_and_delete_stops_that_delete() -> None:
    scene, _ = memory_scene()
    fired: list[date] = []

    def write(month: date) -> None:
        if month == date(2026, 9, 1) and not fired:
            fired.append(month)
            frame = scene.minutes()
            changed = frame.with_columns(
                pl.when(pl.col("ts_open") == utc(2026, 9, 10))
                .then(1.0)
                .otherwise(pl.col("c"))
                .alias("c")
            )
            scene.candles.bars[(BINANCE.id, Timeframe.M1)] = changed

    scene.store.before_delete = write
    run = scene.run()
    report = scene.by_month(run)[9]
    assert report.note == "rows differ from the archive"
    assert report.deleted == 0
    assert scene.minutes().filter(pl.col("ts_open") < CUTOFF).height > 0
    run = scene.run()
    report = scene.by_month(run)[9]
    assert report.action is MonthAction.UPDATED
    assert report.deleted > 0
    assert scene.minutes()["ts_open"].min() == CUTOFF
    assert scene.history.read(BINANCE, utc(2026, 9, 10), utc(2026, 9, 10, 1))["c"].to_list() == [
        1.0
    ]


def test_losing_the_manifest_race_removes_the_upload(monkeypatch: pytest.MonkeyPatch) -> None:
    scene, storage = memory_scene()
    monkeypatch.setattr(scene.store, "save_archive", lambda row, *, replaces: False)
    run = scene.run()
    assert {r.action for r in run.months} == {MonthAction.SKIPPED}
    assert storage.objects == {}
    assert scene.minutes().equals(scene.original)


def test_a_backfill_of_a_peer_blocks_the_delete_but_not_the_archive() -> None:
    scene = make_scene()
    scene.store.busy = {BYBIT.id}
    run = scene.run(keys=[BINANCE.key])
    reports = scene.by_month(run)
    assert all(r.action is MonthAction.ARCHIVED for r in reports.values())
    assert reports[7].note == "backfill running"
    assert scene.minutes().equals(scene.original)
    scene.store.busy = set()
    run = scene.run(keys=[BINANCE.key])
    assert scene.minutes()["ts_open"].min() == CUTOFF


def test_a_contract_is_not_deleted_while_its_continuous_series_is_backfilled() -> None:
    scene = make_scene()
    scene.candles.bars[(CME_ES.id, Timeframe.M1)] = hourly_bars(START, NOW, price=5000)
    scene.store.continuous = {CME_ES.id: BYBIT.id}
    scene.store.busy = {BYBIT.id}
    run = scene.run(keys=[CME_ES.key])
    es = [r for r in run.months if r.instrument == CME_ES.key]
    assert es
    assert sum(r.deleted for r in es) == 0
    assert any(r.note == "backfill running" for r in es)
    scene.store.busy = set()
    scene.run(keys=[CME_ES.key])
    assert scene.candles.bars[(CME_ES.id, Timeframe.M1)]["ts_open"].min() == CUTOFF


def test_an_instrument_without_peers_is_deleted_normally() -> None:
    scene = make_scene()
    scene.candles.bars[(CME_ES.id, Timeframe.M1)] = hourly_bars(START, NOW, price=5000)
    scene.store.busy = {BYBIT.id, BINANCE.id}
    run = scene.run()
    es = [r for r in run.months if r.instrument == CME_ES.key]
    assert sum(r.deleted for r in es) > 0
    assert scene.candles.bars[(CME_ES.id, Timeframe.M1)]["ts_open"].min() == CUTOFF
    assert scene.minutes().equals(scene.original)  # Binance: busy


def test_delete_false_only_archives_and_keys_filter() -> None:
    scene = make_scene()
    scene.candles.bars[(CME_ES.id, Timeframe.M1)] = hourly_bars(START, NOW, price=5000)
    run = scene.run(delete=False, keys=[CME_ES.key])
    assert {r.instrument for r in run.months} == {CME_ES.key}
    assert scene.store.archived(BINANCE.id) == []
    assert scene.candles.bars[(CME_ES.id, Timeframe.M1)].height == hourly_bars(START, NOW).height
    assert run.compacted == ()
    assert scene.store.locks == []


def test_a_held_run_lock_skips_the_run() -> None:
    scene, storage = memory_scene()
    scene.store.run_lock_free = False
    run = scene.run()
    assert run.skipped == "another archive run is in progress"
    assert scene.store.reads == []
    assert storage.bucket_checks == 0


def test_a_public_bucket_stops_the_run() -> None:
    scene = make_scene(MemoryStorage(public=True))
    with pytest.raises(StorageError, match="public"):
        scene.run()
    assert scene.minutes().equals(scene.original)
    assert scene.store.rows == {}


# Contracts, boundaries, locks, compaction -------------------------------------------------------


def test_contracts_and_per_contract_instruments() -> None:
    per_contract = ins(7, "BTCZ6@cme-future", InstrumentKind.FUTURE)
    scene = make_scene(instruments=(BINANCE, CME_BTC, per_contract))
    mid = utc(2026, 8, 15)
    scene.candles.bars[(CME_BTC.id, Timeframe.M1)] = conform(
        pl.concat(
            [
                hourly_bars(START, mid, contract="BTCQ6"),
                hourly_bars(mid, NOW, contract="BTCU6"),
            ]
        )
    )
    scene.candles.bars[(per_contract.id, Timeframe.M1)] = hourly_bars(
        utc(2026, 8, 20), NOW, contract="BTCZ6"
    )
    original = scene.candles.bars[(CME_BTC.id, Timeframe.M1)]
    scene.run()
    aug = scene.store.archived_month(CME_BTC.id, date(2026, 8, 1))
    assert aug is not None
    assert aug.object_path.startswith("1m/BTC@cme-continuous/2026/2026-08.")
    only = scene.history.read(CME_BTC, START, NOW, contract="BTCU6")
    assert only["contract_symbol"].unique().to_list() == ["BTCU6"]
    assert only.equals(original.filter(pl.col("contract_symbol") == "BTCU6"))
    assert scene.history.read(CME_BTC, START, NOW).equals(original)
    sep = scene.store.archived_month(per_contract.id, date(2026, 9, 1))
    assert sep is not None
    assert sep.object_path.startswith("1m/BTCZ6@cme-future/2026/2026-09.")
    assert scene.store.archived_month(per_contract.id, date(2026, 7, 1)) is None


def test_month_boundaries_follow_utc() -> None:
    scene = make_scene()
    scene.candles.bars[(BYBIT.id, Timeframe.M1)] = minute_bars(
        utc(2026, 8, 31, 23, 59), [(1, 2, 0.5, 1), (2, 3, 1.5, 2)]
    )
    scene.run(keys=[BYBIT.key], delete=False)
    aug = scene.store.archived_month(BYBIT.id, date(2026, 8, 1))
    sep = scene.store.archived_month(BYBIT.id, date(2026, 9, 1))
    assert aug is not None
    assert sep is not None
    assert aug.last_ts == utc(2026, 8, 31, 23, 59)
    assert sep.first_ts == utc(2026, 9, 1)


def test_deletes_take_the_ingest_lock_and_reads_stay_within_a_month() -> None:
    scene = make_scene()
    scene.run()
    assert scene.store.locks == [BINANCE.id] * 3  # July, August, September had rows to delete
    for _, start, end in scene.store.reads:
        assert end - start <= timedelta(days=31)


def test_compaction_follows_the_cutoff() -> None:
    scene = make_scene()
    run = scene.run()
    assert scene.store.compactions == [date(2026, 7, 1), date(2026, 8, 1)]
    assert run.compacted == (date(2026, 7, 1), date(2026, 8, 1))
    assert scene.run().compacted == ()
    later = scene.run(utc(2027, 1, 4, 3, 30))
    assert later.compacted == (date(2026, 9, 1),)


def test_a_busy_partition_waits_for_the_next_run() -> None:
    scene = make_scene()
    scene.store.busy_partitions = {date(2026, 8, 1)}
    run = scene.run()
    assert run.compacted == (date(2026, 7, 1),)
    assert run.compaction_busy == (date(2026, 8, 1),)
    scene.store.busy_partitions = set()
    assert scene.run().compacted == (date(2026, 8, 1),)


def test_compaction_stops_for_the_night_at_the_first_busy_partition() -> None:
    scene = make_scene()
    scene.store.busy_partitions = {date(2026, 7, 1)}
    run = scene.run()
    assert run.compacted == ()
    assert run.compaction_busy == (date(2026, 7, 1),)
    assert scene.store.compactions == []  # August was not even tried
    scene.store.busy_partitions = set()
    assert scene.run().compacted == (date(2026, 7, 1), date(2026, 8, 1))


def test_no_compaction_without_delete() -> None:
    scene = make_scene()
    run = scene.run(compact=False)
    assert run.compacted == ()
    assert scene.store.compactions == []


def test_verify_reports_what_is_wrong() -> None:
    scene, storage = memory_scene()
    scene.run()
    row = scene.store.archived_month(BINANCE.id, date(2026, 10, 1))
    assert row is not None
    assert scene.archiver.verify(row).height == row.row_count
    storage.corrupt.add(row.object_path)
    with pytest.raises(Exception, match="checksum"):
        scene.archiver.verify(row)


def test_a_run_never_leaves_a_week_partly_deleted() -> None:
    scene = make_scene()
    service = CandleService(scene.candles, scene.settings)
    week = utc(2026, 9, 21)
    service.rebuild(BINANCE, utc(2026, 7, 1), NOW)
    higher = (Timeframe.H1, Timeframe.D1, Timeframe.W1)
    before = {tf: scene.candles.frame(BINANCE, tf) for tf in higher}
    scene.run()
    assert scene.minutes()["ts_open"].min() == week  # the cutoff is a Monday
    service.rebuild(BINANCE, utc(2026, 9, 24, 5), utc(2026, 9, 24, 6))  # a rebuild of that week
    for tf in higher:
        assert scene.candles.frame(BINANCE, tf).equals(before[tf]), tf


def test_a_crash_between_upload_and_record_is_picked_up_on_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene, storage = memory_scene()
    real = scene.store.save_archive

    def crash(row: ArchivedMonth, *, replaces: str | None) -> bool:
        raise RuntimeError("the worker died")

    monkeypatch.setattr(scene.store, "save_archive", crash)
    run = scene.run(delete=False)
    assert {r.action for r in run.months} == {MonthAction.FAILED}
    assert len(storage.objects) == 5  # uploaded but not recorded
    assert scene.store.rows == {}
    monkeypatch.setattr(scene.store, "save_archive", real)
    puts = len(storage.puts)
    run = scene.run()
    assert {r.action for r in run.months} == {MonthAction.ARCHIVED}
    assert len(storage.puts) == puts  # the leftovers were reused, not uploaded again
    assert scene.minutes()["ts_open"].min() == CUTOFF
    assert scene.history.read(BINANCE, START, NOW).equals(scene.original)


def test_a_bad_leftover_is_kept_aside_and_replaced() -> None:
    scene, storage = memory_scene()
    scene.run(delete=False)
    july = scene.store.archived_month(BINANCE.id, date(2026, 7, 1))
    assert july is not None
    del scene.store.rows[(BINANCE.id, date(2026, 7, 1))]
    storage.objects[july.object_path] = b"half an upload"
    run = scene.run(delete=False)
    assert scene.by_month(run)[7].action is MonthAction.ARCHIVED
    assert any(
        p.startswith("corrupt/") and storage.objects[p] == b"half an upload"
        for p in storage.objects
    )
    assert scene.archiver.verify(scene.store.rows[(BINANCE.id, date(2026, 7, 1))]).height == 744

    # A leftover that stays bad after a second upload fails the month and changes nothing.
    other, other_storage = memory_scene()
    other.run(delete=False)
    row = other.store.archived_month(BINANCE.id, date(2026, 7, 1))
    assert row is not None
    del other.store.rows[(BINANCE.id, date(2026, 7, 1))]
    other_storage.objects[row.object_path] = b"half an upload"
    other_storage.corrupt_parts = {"2026-07"}
    run = other.run(delete=False)
    assert other.by_month(run)[7].action is MonthAction.FAILED
    assert (BINANCE.id, date(2026, 7, 1)) not in other.store.rows


class RewritingStorage(MemoryStorage):
    """Stores a different valid file than it was given: same rows with another compression, or
    one row fewer."""

    def __init__(self, mode: str) -> None:
        super().__init__()
        self.mode = mode

    def put(self, path: str, data: bytes, *, content_type: str) -> None:
        frame = pl.read_parquet(io.BytesIO(data))
        if self.mode == "fewer":
            frame = frame.slice(1)
        out = io.BytesIO()
        frame.write_parquet(out, compression="snappy")
        super().put(path, out.getvalue(), content_type=content_type)


@pytest.mark.parametrize("mode", ["snappy", "fewer"])
def test_an_upload_that_comes_back_different_is_not_recorded(mode: str) -> None:
    storage = RewritingStorage(mode)
    scene = make_scene(storage)
    run = scene.run()
    assert {r.action for r in run.months} == {MonthAction.FAILED}
    assert storage.objects == {}
    assert scene.store.rows == {}
    assert scene.minutes().equals(scene.original)


def test_a_verify_catches_a_wrong_row_count() -> None:
    scene, _ = memory_scene()
    scene.run()
    row = scene.store.archived_month(BINANCE.id, date(2026, 10, 1))
    assert row is not None
    with pytest.raises(Exception, match="rows do not match"):
        scene.archiver.verify(replace(row, row_count=row.row_count + 1))


def test_an_unchanged_month_whose_delete_is_skipped_is_reported_skipped() -> None:
    scene, _ = memory_scene()
    scene.run()
    scene.store.busy = {BINANCE.id}
    run = scene.run(NOW + timedelta(days=7))
    report = scene.by_month(run)[9]
    assert report.action is MonthAction.SKIPPED
    assert report.note == "backfill running"


def test_a_failed_removal_of_the_old_object_is_only_a_warning(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    scene, storage = memory_scene()
    scene.run()
    changed = scene.minutes().with_columns(
        pl.when(pl.col("ts_open") == utc(2026, 10, 5, 3))
        .then(True)
        .otherwise(pl.col("is_spike"))
        .alias("is_spike")
    )
    scene.candles.bars[(BINANCE.id, Timeframe.M1)] = changed

    def refuse(paths: object) -> None:
        raise StorageError("down")

    monkeypatch.setattr(storage, "delete", refuse)
    with caplog.at_level(logging.WARNING, logger="swellchart.archive"):
        run = scene.run()
    assert scene.by_month(run)[10].action is MonthAction.UPDATED
    assert "could not remove the old object" in caplog.text


def test_a_damaged_old_version_is_kept_when_a_changed_month_replaces_it() -> None:
    scene, storage = memory_scene()
    scene.run(delete=False)
    old = scene.store.archived_month(BINANCE.id, date(2026, 10, 1))
    assert old is not None
    storage.corrupt.add(old.object_path)
    changed = scene.minutes().with_columns(
        pl.when(pl.col("ts_open") == utc(2026, 10, 5, 3))
        .then(True)
        .otherwise(pl.col("is_spike"))
        .alias("is_spike")
    )
    scene.candles.bars[(BINANCE.id, Timeframe.M1)] = changed
    run = scene.run(delete=False)
    assert scene.by_month(run)[10].action is MonthAction.UPDATED
    assert old.object_path not in storage.objects
    assert [p for p in storage.objects if p.startswith("corrupt/") and "2026-10" in p]


def test_the_default_clock_is_utc_now() -> None:
    from swellchart.data.archiver import _utcnow

    assert _utcnow().tzinfo is not None


HIGHER = (Timeframe.M15, Timeframe.H1, Timeframe.H4, Timeframe.D1, Timeframe.W1)


def build_higher(scene: Scene) -> dict[Timeframe, pl.DataFrame]:
    CandleService(scene.candles, scene.settings).rebuild(BINANCE, START, NOW)
    return {tf: scene.candles.frame(BINANCE, tf) for tf in HIGHER}


def test_a_failed_month_holds_back_the_deletes_after_it() -> None:
    # August's upload fails tonight; September and later must not be deleted, or the week of
    # Aug 31 would be left with its Aug 31 minutes only and a rebuild would cut its higher bars.
    scene, storage = memory_scene()
    higher = build_higher(scene)
    storage.fail_put_parts = {"2026-08"}
    run = scene.run()
    reports = scene.by_month(run)
    assert reports[8].action is MonthAction.FAILED
    assert reports[7].deleted > 0  # earlier months are fine
    assert reports[9].action is MonthAction.ARCHIVED  # later months are still archived
    assert reports[9].deleted == 0
    assert (
        scene.minutes()
        .filter(pl.col("ts_open") >= utc(2026, 8, 1))
        .equals(scene.original.filter(pl.col("ts_open") >= utc(2026, 8, 1)))
    )
    CandleService(scene.candles, scene.settings).rebuild(
        BINANCE, utc(2026, 8, 31), utc(2026, 9, 1)
    )  # a backfill step of August's last week
    for tf, frame in higher.items():
        assert scene.candles.frame(BINANCE, tf).equals(frame), tf
    # Once the storage works again, the next run catches up.
    storage.fail_put_parts = set()
    run = scene.run()
    assert scene.minutes()["ts_open"].min() == CUTOFF


def test_the_corrupt_archive_recovery_does_not_cut_the_boundary_week() -> None:
    scene, storage = memory_scene()
    higher = build_higher(scene)
    scene.run()
    sept = scene.store.archived_month(BINANCE.id, date(2026, 9, 1))
    assert sept is not None
    storage.corrupt.add(sept.object_path)
    later = NOW + timedelta(days=21)  # the cutoff moves to Mon 2026-10-12
    run = scene.run(later)
    reports = scene.by_month(run)
    assert reports[9].action is MonthAction.FAILED
    assert reports[10].deleted == 0  # October is archived but not deleted
    assert scene.minutes().filter(pl.col("ts_open") >= utc(2026, 10, 1)).height == (
        scene.original.filter(pl.col("ts_open") >= utc(2026, 10, 1)).height
    )
    # The documented recovery: re-backfill September, then rebuild its last week.
    sept_rows = scene.original.filter(
        (pl.col("ts_open") >= utc(2026, 9, 1)) & (pl.col("ts_open") < utc(2026, 10, 1))
    )
    scene.candles.bars[(BINANCE.id, Timeframe.M1)] = conform(
        pl.concat([sept_rows, scene.minutes()])
    )
    CandleService(scene.candles, scene.settings).rebuild(
        BINANCE, utc(2026, 9, 28), utc(2026, 10, 1)
    )
    for tf, frame in higher.items():
        assert scene.candles.frame(BINANCE, tf).equals(frame), tf
    run = scene.run(later, replace_corrupt=True)
    assert scene.by_month(run)[9].action is MonthAction.UPDATED
    assert scene.minutes()["ts_open"].min() == utc(2026, 10, 12)


def test_quiet_minutes_zero_deletes_right_after_a_backfill_step() -> None:
    seen: list[int] = []
    scene = make_scene()
    delete = scene.store.delete_archived

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["quiet_minutes"])
        return delete(*args, **kwargs)

    scene.store.delete_archived = spy  # type: ignore[method-assign]
    scene.run(keys=[BINANCE.key], quiet_minutes=0)
    assert set(seen) == {0}


def test_quiet_minutes_zero_still_respects_a_running_backfill() -> None:
    scene = make_scene()
    scene.store.busy = {BINANCE.id}
    run = scene.run(keys=[BINANCE.key], quiet_minutes=0)
    assert scene.by_month(run)[7].note == "backfill running"
    assert scene.minutes().equals(scene.original)


def test_finish_compaction_retries_a_busy_partition() -> None:
    scene = make_scene()
    month = date(2026, 7, 1)
    scene.store.busy_partitions = {month}
    scene.run()
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 2:  # free on the third try
            scene.store.busy_partitions = set()

    compacted, left = scene.archiver.finish_compaction(sleep=sleep)
    assert compacted == (month, date(2026, 8, 1))
    assert left == ()
    assert waits == [15.0, 15.0]


def test_finish_compaction_gives_up_after_its_tries() -> None:
    scene = make_scene()
    scene.store.busy_partitions = {date(2026, 7, 1), date(2026, 8, 1)}
    scene.run()
    waits: list[float] = []
    compacted, left = scene.archiver.finish_compaction(tries=4, wait_s=1.0, sleep=waits.append)
    assert compacted == ()
    assert left == (date(2026, 7, 1), date(2026, 8, 1))
    assert waits == [1.0] * 3


def test_finish_compaction_waits_for_the_run_lock() -> None:
    scene = make_scene()
    scene.run(compact=False)
    scene.store.run_lock_free = False
    compacted, left = scene.archiver.finish_compaction(tries=2, sleep=lambda s: None)
    assert compacted == ()
    assert left == (date(2026, 7, 1), date(2026, 8, 1))


def test_finish_compaction_stops_each_try_at_the_first_busy_partition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scene = make_scene()
    scene.store.busy_partitions = {date(2026, 7, 1), date(2026, 8, 1)}
    scene.run()
    asked: list[date] = []
    compact = scene.store.compact_month

    def counted(month: date, *, lock_timeout_s: float) -> bool:
        asked.append(month)
        return compact(month, lock_timeout_s=lock_timeout_s)

    monkeypatch.setattr(scene.store, "compact_month", counted)
    scene.archiver.finish_compaction(tries=4, sleep=lambda s: None)
    assert asked == [date(2026, 7, 1)] * 4
