"""The scoring data: what the recorder writes, and the files and rows that keep it."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import polars as pl
import pytest

from swellchart.backtest.model import NewRun
from swellchart.calibration.features import (
    FeatureError,
    FeatureFiles,
    FeatureRecorder,
    decode,
    encode,
    feature_schema,
)
from swellchart.domain import Direction, Guideline, Pattern, PlanStatus, Timeframe
from swellchart.planner.lifecycle import StoredPlan
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.step import WaveResult
from tests.archive_fakes import MemoryStorage
from tests.backtest_fakes import ALICE, MemoryBacktestStore, draft, job
from tests.data_fakes import BINANCE, BYBIT
from tests.plan_fakes import snapshot

T0 = datetime(2024, 3, 4, tzinfo=UTC)
H = timedelta(hours=1)


def count(sid: str, confidence: float, **breakdown: float) -> Snapshot:
    base = snapshot(Pattern.IMPULSE, Direction.UP, [100, 110, 105], scenario_id=sid)
    return replace(base, relative_confidence=confidence, breakdown=breakdown)


def waves(ran: str, hour: int, *counts: Snapshot) -> WaveResult:
    return WaveResult(
        BINANCE.key,
        Timeframe.H1,
        T0 + hour * H,
        ran,  # type: ignore[arg-type]
        "",
        False,
        False,
        counts,
        (),
    )


def plan(plan_id: int, sid: str) -> StoredPlan:
    d = draft(T0, scenario_id=sid)
    return StoredPlan(plan_id, ALICE, d, PlanStatus.PROPOSED, T0, None, None, None)


def test_a_marked_set_is_written_once_with_the_marks_of_later_bars() -> None:
    a = count("a", 0.7, w2_retrace=0.9, penalty_running_flat=-0.25, soft_invalidation=-0.15)
    b = count("b", 0.3, channel=0.5)
    recorder = FeatureRecorder()
    recorder.observe(waves("searched", 0, a, b), [], [])
    # A tracked bar's counts are older snapshots: only its marks are kept.
    recorder.observe(waves("tracked", 1, replace(a, relative_confidence=0.6)), ["a"], [])
    recorder.observe(waves("tracked", 2, a, b), [], [plan(7, "b"), plan(8, "b")])
    recorder.observe(waves("searched", 3, a), [], [])  # no mark: never written
    out = recorder.finish()
    assert out.schema == pl.Schema(feature_schema())
    assert out["set_id"].to_list() == [0, 0]
    assert out["scenario_id"].to_list() == ["a", "b"]
    assert out["confidence"].to_list() == [0.7, 0.3]
    assert out["as_of"].to_list() == [T0, T0]
    assert out["first_shown"].to_list() == [True, False]
    assert out["plan_ids"].to_list() == [[], [7, 8]]
    assert out["penalty"].to_list() == pytest.approx([0.4, 0.0])
    assert out[Guideline.W2_RETRACE.value].to_list() == pytest.approx([0.9, None])
    assert out[Guideline.CHANNEL.value].to_list() == pytest.approx([None, 0.5])
    assert (recorder.sets, recorder.rows) == (1, 2)


def test_the_size_penalty_adds_to_the_penalty_column() -> None:
    a = count("a", 0.7, channel=0.5, penalty_oversized_wave=-0.2, penalty_running_flat=-0.25)
    recorder = FeatureRecorder()
    recorder.observe(waves("searched", 0, a), ["a"], [])
    assert recorder.finish()["penalty"].to_list() == pytest.approx([0.45])


def test_nothing_marked_is_an_empty_file() -> None:
    recorder = FeatureRecorder()
    recorder.observe(waves("searched", 0, count("a", 1.0)), [], [])
    out = recorder.finish()
    assert out.height == 0
    assert decode(encode(out)).schema == pl.Schema(feature_schema())


def recorded(sid: str = "a") -> pl.DataFrame:
    recorder = FeatureRecorder()
    recorder.observe(waves("searched", 0, count(sid, 1.0, channel=0.5)), [sid], [])
    return recorder.finish()


class Files:
    def __init__(self) -> None:
        self.store = MemoryBacktestStore()
        self.storage = MemoryStorage()
        self.files = FeatureFiles(self.storage, self.store)

    def run(self) -> int:
        new = NewRun(BINANCE.id, BYBIT.id, date(2023, 1, 1), date(2025, 1, 1), 1, {}, {}, "v")
        run = self.store.create(ALICE, new, T0)
        claimed = self.store.claim(T0, "v")
        assert claimed is not None
        assert claimed.id == run.id
        return run.id

    def save(self, run_id: int, year: int, frame: pl.DataFrame) -> None:
        start = datetime(year, 1, 1, tzinfo=UTC)
        mine = replace(job(record_start=start, record_end=start + H), run_id=run_id)
        self.files.save(mine, frame)

    def finish(self, run_id: int) -> None:
        self.store.finish(ALICE, run_id, 1, {}, T0)


def test_files_round_trip_with_unique_set_ids() -> None:
    f = Files()
    run_id = f.run()
    f.save(run_id, 2023, recorded("a"))
    f.save(run_id, 2024, recorded("b"))
    out = f.files.load(ALICE, run_id, [2023, 2024])
    assert out["year"].to_list() == [2023, 2024]
    assert out["set_id"].to_list() == [0, 1]
    assert out["scenario_id"].to_list() == ["a", "b"]
    assert f.storage.bucket_checks == 2
    with pytest.raises(FeatureError, match="no scoring data for 2022"):
        f.files.load(ALICE, run_id, [2022, 2023])


def test_a_redone_year_replaces_its_object() -> None:
    f = Files()
    run_id = f.run()
    f.save(run_id, 2024, recorded("a"))
    f.save(run_id, 2024, recorded("a"))  # the same bytes: kept
    assert len(f.storage.objects) == 1
    f.save(run_id, 2024, recorded("b"))
    assert list(f.storage.objects) == [f.store.features[(run_id, 2024)].object_path]


def test_wrong_columns_and_a_wrong_checksum_are_refused() -> None:
    f = Files()
    run_id = f.run()
    f.save(run_id, 2024, recorded())
    f.storage.corrupt_parts.add("2024")
    with pytest.raises(FeatureError, match="not what was written"):
        f.files.load(ALICE, run_id, [2024])
    with pytest.raises(FeatureError, match="other columns"):
        decode(encode(recorded().drop(Guideline.CHANNEL.value)))


def test_prune_keeps_the_newest_three_runs() -> None:
    f = Files()
    runs = []
    for _ in range(5):
        run_id = f.run()
        f.save(run_id, 2024, recorded(str(run_id)))
        f.finish(run_id)
        runs.append(run_id)
    f.files.prune(ALICE)
    assert sorted({i for i, _ in f.store.features}) == runs[-3:]
    assert len(f.storage.objects) == 3


def test_runs_that_failed_or_were_cancelled_push_nothing_out() -> None:
    f = Files()

    def saved() -> int:
        run_id = f.run()
        f.save(run_id, 2024, recorded(str(run_id)))
        return run_id

    good = saved()
    f.finish(good)
    for end in ("cancel", "fail", "cancel"):
        run_id = saved()
        if end == "cancel":
            f.store.cancel(ALICE, run_id, T0)
        else:
            f.store.fail(ALICE, run_id, 1, "boom", T0)
    newest = saved()
    f.finish(newest)
    running = saved()
    f.files.prune(ALICE, keep=2)
    assert sorted(i for i, _ in f.store.features) == [good, newest, running]
    assert len(f.storage.objects) == 3
