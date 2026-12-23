"""Integration tests for PostgresCalibrationStore and what calibration adds to the backtest store.
They need a database with the migrations applied: set SWELLCHART_TEST_DATABASE_URL (see the
README) or they are skipped. The rig's pool holds one connection, so a method that took a second
one while holding the first would time out here."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart import ENGINE_VERSION
from swellchart.backtest.model import ChunkOutput, ChunkSpec
from swellchart.calibration.apply import CalibrationConflict, stale_reasons
from swellchart.calibration.features import FeatureFiles
from swellchart.calibration.model import FeatureRow
from swellchart.calibration.service import CalibrationService
from swellchart.calibration.store import (
    MAX_ATTEMPTS,
    STALE_AFTER,
    ActiveFitExists,
    FitNotFound,
    PostgresCalibrationStore,
)
from swellchart.db import PostgresAnalysisSettingsStore
from swellchart.domain import CalibrationKind, CalibrationMethod, FitStatus
from swellchart.settings import AnalysisSettings
from swellchart.users import Member
from swellchart.waves.step import settings_hash
from tests.archive_fakes import MemoryStorage
from tests.calibration_fakes import (
    PLANTED,
    at,
    stored_run,
    succeeded_fit,
    synthetic_run,
)
from tests.test_backtest_store_pg import URL, Rig, pool, rig  # noqa: F401

pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

NOW = at(2030, 1, 1)


class Calibrations:
    def __init__(self, base: Rig) -> None:
        self.rig = base
        self.store = PostgresCalibrationStore(base.pool)
        self.storage = MemoryStorage()
        self.files = FeatureFiles(self.storage, base.store)
        self.run = synthetic_run()
        self.run_id = stored_run(base.store, self.files, self.run, base.alice, base.spot, base.perp)
        self.alice = Member(base.alice, "admin", "Alice", False, "a@example.test")

    def fit(self) -> int:
        """A succeeded fit of the run, through the queue."""
        report = succeeded_fit(self.run).report
        assert report is not None
        report["fitted_on"]["run_id"] = self.run_id
        self.store.create_fit(self.rig.alice, self.run_id, True, ENGINE_VERSION, "h", NOW)
        claimed = self.store.claim_fit(NOW)
        assert claimed is not None
        self.store.finish_fit(claimed, report, NOW)
        return claimed.id

    def apply(self, fit_id: int, expected: int | None, *, weights: bool) -> Any:
        return self.store.apply(
            self.alice,
            fit_id,
            weights=weights,
            expected_current=expected,
            engine_version=ENGINE_VERSION,
            now=NOW,
        )

    def settings_row(self) -> dict[str, Any]:
        with self.rig.pool.connection() as conn:
            row = conn.execute("select data from analysis_settings where id = 1").fetchone()
        return {} if row is None else row[0]


@pytest.fixture
def cal(rig: Rig) -> Iterator[Calibrations]:  # noqa: F811
    def clear() -> None:
        with rig.pool.connection() as conn:
            conn.execute("delete from calibration_fit")
            conn.execute("delete from calibration")
            conn.execute("delete from analysis_settings")

    clear()
    with rig.pool.connection() as conn:
        conn.execute(
            "insert into analysis_settings (id, data) values (1, %s)",
            ['{"data": {"timeframes": ["1h", "4h"]}}'],
        )
    yield Calibrations(rig)
    clear()


def test_results_round_trip(cal: Calibrations) -> None:
    found = cal.rig.store.results(cal.rig.alice, cal.run_id)
    assert found is not None
    assert [s.open_target for s in found.scenarios] == [True] * len(found.scenarios)
    assert len(found.scenarios) == len(cal.run.inputs.scenarios)
    assert len(found.trades) == len(cal.run.inputs.trades)
    assert cal.rig.store.results(cal.rig.bob, cal.run_id) is None
    loaded = cal.files.load(cal.rig.alice, cal.run_id, [c.year for c in found.chunks])
    assert loaded.height == cal.run.features.height
    assert cal.rig.store.feature_rows(cal.rig.bob, cal.run_id) == []


def test_a_redone_year_drops_its_row_and_an_overtaken_runner_writes_none(
    cal: Calibrations,
) -> None:
    store = cal.rig.store
    row = store.feature_rows(cal.rig.alice, cal.run_id)[0]
    # The run has ended: no runner may write, and the upload is returned for deletion.
    late = FeatureRow(cal.run_id, row.year, "runs/late", "a" * 64, 1, 0, 0)
    assert store.save_features(cal.rig.alice, cal.run_id, 1, late) == ["runs/late"]
    run = store.create(cal.rig.alice, cal.rig.new(), NOW)
    claimed = store.claim(NOW, "test")
    assert claimed is not None
    spec = ChunkSpec(2024, at(2024), at(2025), at(2023))
    store.ensure_chunks(cal.rig.alice, run.id, claimed.attempts, [spec], "test")
    first = replace(late, run_id=run.id, year=2024, object_path=f"runs/{run.id}/a")
    assert store.save_features(cal.rig.alice, run.id, claimed.attempts, first) == []
    second = replace(first, object_path=f"runs/{run.id}/b")
    assert store.save_features(cal.rig.alice, run.id, claimed.attempts, second) == [
        first.object_path
    ]
    out = ChunkOutput((), (), {"covered_days": 0.0, "missing_minutes": {}})
    stale = store.save_chunk(cal.rig.alice, run.id, claimed.attempts, 2024, out, "test", NOW)
    assert stale == second.object_path
    assert store.feature_rows(cal.rig.alice, run.id) == []


def test_prune_keeps_the_newest_runs(cal: Calibrations) -> None:
    newer = stored_run(cal.rig.store, cal.files, cal.run, cal.rig.alice, cal.rig.spot, cal.rig.perp)
    cal.files.prune(cal.rig.alice, keep=1)
    assert cal.rig.store.feature_rows(cal.rig.alice, cal.run_id) == []
    assert cal.rig.store.feature_rows(cal.rig.alice, newer)
    assert len(cal.storage.objects) == len(cal.run.years)


def test_runs_that_did_not_succeed_are_pruned_and_push_nothing_out(cal: Calibrations) -> None:
    store, alice = cal.rig.store, cal.rig.alice
    ids = []
    for year, end in ((2024, "cancel"), (2025, "fail"), (2026, "running")):
        run = store.create(alice, cal.rig.new(), NOW)
        claimed = store.claim(NOW, "test")
        assert claimed is not None
        spec = ChunkSpec(year, at(year), at(year + 1), at(year - 1))
        store.ensure_chunks(alice, run.id, claimed.attempts, [spec], "test")
        row = FeatureRow(run.id, year, f"runs/{run.id}/a", "a" * 64, 1, 0, 0)
        assert store.save_features(alice, run.id, claimed.attempts, row) == []
        if end == "cancel":
            store.cancel(alice, run.id, NOW)
        elif end == "fail":
            store.fail(alice, run.id, claimed.attempts, "boom", NOW)
        ids.append(run.id)
    cancelled, failed, running = ids
    # The one succeeded run is the oldest of them, and the only one kept: the others do not count.
    assert {r.run_id for r in store.features_beyond(alice, 1)} == {cancelled, failed}
    assert {r.run_id for r in store.features_beyond(alice, 0)} == {cal.run_id, cancelled, failed}
    assert running not in {r.run_id for r in store.features_beyond(alice, 0)}
    assert store.features_beyond(cal.rig.bob, 0) == []


def test_the_queue(cal: Calibrations) -> None:
    store, base = cal.store, cal.rig
    assert not store.waiting(NOW)
    fit = store.create_fit(base.alice, cal.run_id, False, ENGINE_VERSION, "h", NOW)
    assert fit.status is FitStatus.QUEUED
    with pytest.raises(ActiveFitExists):
        store.create_fit(base.alice, cal.run_id, False, ENGINE_VERSION, "h", NOW)
    assert store.get_fit(base.bob, fit.id) is None
    assert store.list_fits(base.bob, 10) == []
    assert store.waiting(NOW)
    with (
        ConnectionPool(str(URL), min_size=1, max_size=1, open=True) as other,
        other.connection() as conn,
    ):
        conn.execute("select 1 from calibration_fit where id = %s for update", [fit.id])
        assert store.claim_fit(NOW) is None  # skipped, not waited for
    claimed = store.claim_fit(NOW)
    assert claimed is not None
    assert (claimed.status, claimed.attempts) == (FitStatus.RUNNING, 1)
    assert store.claim_fit(NOW) is None
    store.requeue_fit(claimed, "lost the database", NOW)
    again = store.claim_fit(NOW)
    assert again is not None
    assert again.attempts == 2
    store.finish_fit(claimed, {}, NOW)  # an overtaken claim changes nothing
    found = store.get_fit(base.alice, fit.id)
    assert found is not None
    assert found.status is FitStatus.RUNNING

    later = NOW + STALE_AFTER + timedelta(seconds=1)
    assert store.waiting(later)
    third = store.claim_fit(later)
    assert third is not None
    assert third.attempts == MAX_ATTEMPTS
    assert store.claim_fit(later + STALE_AFTER + timedelta(seconds=1)) is None
    dead = store.get_fit(base.alice, fit.id)
    assert dead is not None
    assert dead.status is FitStatus.FAILED
    assert "3 times" in (dead.error or "")
    events = [p for _, _, p in base.events(base.alice) if p["kind"] == "fit"]
    assert [p["status"] for p in events] == [
        "queued",
        "running",
        "queued",
        "running",
        "running",
        "failed",
    ]


def test_apply_and_revert(cal: Calibrations) -> None:
    fit_id = cal.fit()
    start = cal.settings_row()
    with pytest.raises(FitNotFound):
        cal.store.apply(
            replace(cal.alice, user_id=cal.rig.bob),
            fit_id,
            weights=False,
            expected_current=None,
            engine_version=ENGINE_VERSION,
            now=NOW,
        )
    assert cal.store.current() is None
    first = cal.apply(fit_id, None, weights=False)
    assert cal.settings_row() == start
    assert (first.applied_by, first.applied_by_name, first.fit_id) == (
        cal.rig.alice,
        "Alice",
        fit_id,
    )
    second = cal.apply(fit_id, first.id, weights=True)
    assert second.method is CalibrationMethod.RESCORED
    assert cal.settings_row()["waves"] == {"guideline_weights": {PLANTED.value: 4.0}}
    assert cal.store.current() == second
    with pytest.raises(CalibrationConflict, match="changed since you looked"):
        cal.apply(fit_id, first.id, weights=False)

    back = cal.store.revert(
        cal.alice, before=None, expected_current=second.id, keep_weights=False, now=NOW
    )
    assert (back.kind, back.undoes_id, back.curves) == (
        CalibrationKind.REVERTED,
        second.id,
        first.curves,
    )
    assert cal.settings_row() == start
    none = cal.store.revert(
        cal.alice, before=first.id, expected_current=back.id, keep_weights=False, now=NOW
    )
    assert (none.curves, none.method, none.fitted_on) == (None, None, None)
    assert [r.id for r in cal.store.history(10)] == [none.id, back.id, second.id, first.id]


def test_two_applies_at_once_one_wins(cal: Calibrations) -> None:
    fit_id = cal.fit()
    with ConnectionPool(str(URL), min_size=2, max_size=2, timeout=30, open=True) as two:
        store = PostgresCalibrationStore(two)

        def apply() -> bool:
            try:
                store.apply(
                    cal.alice,
                    fit_id,
                    weights=False,
                    expected_current=None,
                    engine_version=ENGINE_VERSION,
                    now=NOW,
                )
            except CalibrationConflict:
                return False
            return True

        with ThreadPoolExecutor(2) as threads:
            won = [f.result() for f in [threads.submit(apply), threads.submit(apply)]]
    assert sorted(won) == [False, True]
    assert len(cal.store.history(10)) == 1


def test_a_settings_change_waits_for_an_apply_and_keeps_its_weights(cal: Calibrations) -> None:
    """The test holds the settings row as `apply` does while another setting is being changed."""
    with ConnectionPool(str(URL), min_size=2, max_size=2, timeout=30, open=True) as two:
        settings = PostgresAnalysisSettingsStore(two)

        def widen(overrides: dict[str, Any]) -> dict[str, Any]:
            return overrides | {"gaps": {"min_size_atr": 0.5}}

        with ThreadPoolExecutor(1) as threads:
            with two.connection() as conn, conn.transaction():
                conn.execute("select data from analysis_settings where id = 1 for update")
                change = threads.submit(settings.change_overrides, widen)
                with pytest.raises(TimeoutError):
                    change.result(timeout=1)
                conn.execute(
                    "update analysis_settings set data = data || %s where id = 1",
                    [Jsonb({"waves": {"confidence_temperature": 0.5}})],
                )
            change.result(timeout=30)
    after = cal.settings_row()
    assert after["waves"] == {"confidence_temperature": 0.5}
    assert after["gaps"] == {"min_size_atr": 0.5}


def test_a_first_settings_change_makes_the_row(cal: Calibrations) -> None:
    with cal.rig.pool.connection() as conn:
        conn.execute("delete from analysis_settings")
    PostgresAnalysisSettingsStore(cal.rig.pool).change_overrides(lambda old: old | {"a": 1})
    assert cal.settings_row() == {"a": 1}


def test_what_was_left_out_is_listed_without_the_report(cal: Calibrations) -> None:
    fit_id = cal.fit()
    (listed,) = cal.store.list_fits(cal.rig.alice, 10)
    found = cal.store.get_fit(cal.rig.alice, fit_id)
    assert found is not None
    assert found.report is not None
    assert listed.report is None
    assert listed.excluded == found.excluded == found.report["excluded"]
    assert set(found.excluded or {}) == {"counts", "plans"}


def test_an_undo_while_the_fit_it_restores_is_removed_is_a_conflict(cal: Calibrations) -> None:
    first = cal.apply(cal.fit(), None, weights=False)
    second = cal.apply(cal.fit(), first.id, weights=False)
    with ConnectionPool(str(URL), min_size=2, max_size=2, timeout=30, open=True) as two:
        store = PostgresCalibrationStore(two)

        def undo() -> Any:
            return store.revert(
                cal.alice,
                before=None,
                expected_current=second.id,
                keep_weights=False,
                now=NOW,
            )

        with ThreadPoolExecutor(1) as threads:
            with two.connection() as conn, conn.transaction():
                conn.execute("delete from calibration_fit where id = %s", [first.fit_id])
                undone = threads.submit(undo)
                with pytest.raises(TimeoutError):
                    undone.result(timeout=1)  # waits to see whether the fit stays
            with pytest.raises(CalibrationConflict, match="just been removed"):
                undone.result(timeout=30)
    assert len(cal.store.history(10)) == 2
    assert undo_again(cal, second.id).fit_id is None


def undo_again(cal: Calibrations, expected: int) -> Any:
    return cal.store.revert(
        cal.alice, before=None, expected_current=expected, keep_weights=False, now=NOW
    )


def test_removing_the_user_removes_fits_and_keeps_the_history(cal: Calibrations) -> None:
    fit_id = cal.fit()
    row = cal.apply(fit_id, None, weights=False)
    with cal.rig.pool.connection() as conn:
        conn.execute("delete from auth.users where id = %s", [cal.rig.alice])
    assert cal.store.get_fit(cal.rig.alice, fit_id) is None
    kept = cal.store.current()
    assert kept is not None
    assert (kept.id, kept.applied_by, kept.applied_by_name, kept.fit_id) == (
        row.id,
        None,
        "Alice",
        None,
    )
    assert kept.curves == row.curves


def test_from_a_stored_run_to_an_applied_calibration_and_back(cal: Calibrations) -> None:
    store, base = cal.store, cal.rig
    settings_before = cal.settings_row()
    store.create_fit(base.alice, cal.run_id, True, ENGINE_VERSION, "h", NOW)
    service = CalibrationService(store, base.store, lambda: cal.files, clock=lambda: NOW)
    assert service.drain() == 1
    (fit,) = store.list_fits(base.alice, 5)
    assert fit.status is FitStatus.SUCCEEDED, fit.error
    done = store.get_fit(base.alice, fit.id)
    assert done is not None
    assert done.report is not None
    tuning = done.report["tuning"]
    assert tuning["weights_tuned"][PLANTED.value] > 1
    assert tuning["verdict"] == "better"

    applied = cal.apply(fit.id, None, weights=True)
    settings = AnalysisSettings.from_overrides(cal.settings_row())
    assert settings.waves.guideline_weights[PLANTED] > 1
    assert stale_reasons(applied, settings, ENGINE_VERSION) == []
    assert applied.settings_hash == settings_hash(settings)

    undone = store.revert(
        cal.alice, before=None, expected_current=applied.id, keep_weights=False, now=NOW
    )
    assert undone.curves is None
    assert cal.settings_row() == settings_before
    assert [r.kind for r in store.history(5)] == [
        CalibrationKind.REVERTED,
        CalibrationKind.APPLIED,
    ]
