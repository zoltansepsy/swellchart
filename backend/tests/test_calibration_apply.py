"""When a fit may be applied, how it is undone, and when it goes stale."""

from __future__ import annotations

import copy
from dataclasses import replace
from typing import Any

import pytest

from swellchart import ENGINE_VERSION
from swellchart.calibration.apply import CalibrationConflict, stale_reasons
from swellchart.calibration.model import CalibrationRow, FitRow
from swellchart.calibration.store import FitNotFound
from swellchart.domain import CalibrationKind, CalibrationMethod, FitStatus, Guideline
from swellchart.settings import AnalysisSettings
from swellchart.users import Member
from swellchart.waves.step import settings_hash
from tests.backtest_fakes import ALICE
from tests.calibration_fakes import (
    PLANTED,
    MemoryCalibrationStore,
    SyntheticRun,
    at,
    succeeded_fit,
    synthetic_run,
)
from tests.conftest import MemoryAnalysisSettingsStore

ADMIN = Member(ALICE, "admin", "Owner", must_change_password=False, email="owner@example.com")
NOW = at(2026, 12, 22)


@pytest.fixture(scope="module")
def run() -> SyntheticRun:
    return synthetic_run()


@pytest.fixture(scope="module")
def fit(run: SyntheticRun) -> FitRow:
    return succeeded_fit(run)


def store_for(run: SyntheticRun, fit: FitRow) -> MemoryCalibrationStore:
    """The settings are still the run's."""
    analysis = MemoryAnalysisSettingsStore()
    analysis.overrides = {
        "data": {"timeframes": run.inputs.run.analysis_settings["data"]["timeframes"]}
    }
    store = MemoryCalibrationStore(analysis)
    store.fits[fit.id] = fit
    return store


def apply(
    store: MemoryCalibrationStore, *, weights: bool, expected: int | None = None, fit_id: int = 1
) -> CalibrationRow:
    return store.apply(
        ADMIN,
        fit_id,
        weights=weights,
        expected_current=expected,
        engine_version=ENGINE_VERSION,
        now=NOW,
    )


def revert(
    store: MemoryCalibrationStore, *, before: int | None = None, keep_weights: bool = False
) -> CalibrationRow:
    current = store.current()
    return store.revert(
        ADMIN,
        before=before,
        expected_current=current.id if current else None,
        keep_weights=keep_weights,
        now=NOW,
    )


def settings_of(store: MemoryCalibrationStore) -> AnalysisSettings:
    return AnalysisSettings.from_overrides(store.analysis.load_overrides())


def change(store: MemoryCalibrationStore, section: str, name: str, value: Any) -> None:
    data = copy.deepcopy(store.analysis.load_overrides())
    data.setdefault(section, {})[name] = value
    store.analysis.save_overrides(data)


def test_applying_curves_changes_no_setting(run: SyntheticRun, fit: FitRow) -> None:
    store = store_for(run, fit)
    before = store.analysis.load_overrides()
    row = apply(store, weights=False)
    assert store.analysis.load_overrides() == before
    assert (row.kind, row.method) == (CalibrationKind.APPLIED, CalibrationMethod.REPLAYED)
    assert (row.applied_by, row.applied_by_name, row.applied_at) == (ALICE, "Owner", NOW)
    assert row.settings_hash == settings_hash(settings_of(store))
    assert row.fitted_on is not None
    assert row.fitted_on.run_id == run.inputs.run.id
    assert row.curves
    assert stale_reasons(row, settings_of(store), ENGINE_VERSION) == []


def test_applying_weights_replaces_them(run: SyntheticRun, fit: FitRow) -> None:
    store = store_for(run, fit)
    change(store, "waves", "guideline_weights", {})
    row = apply(store, weights=True)
    assert row.method is CalibrationMethod.RESCORED
    assert row.weights_before == {}
    assert row.weights_after == {PLANTED: 4.0}
    assert store.analysis.overrides["waves"] == {"guideline_weights": {PLANTED.value: 4.0}}
    assert row.settings_hash == settings_hash(settings_of(store))
    assert stale_reasons(row, settings_of(store), ENGINE_VERSION) == []
    # Replaced, not merged: applying again drops nothing and adds nothing.
    again = apply(store, weights=True, expected=row.id)
    assert again.weights_after == {PLANTED: 4.0}


def refused(store: MemoryCalibrationStore, *, weights: bool = False, **kw: Any) -> str:
    with pytest.raises(CalibrationConflict) as found:
        apply(store, weights=weights, **kw)
    return str(found.value)


def test_each_refusal(run: SyntheticRun, fit: FitRow) -> None:
    store = store_for(run, fit)
    assert "changed since you looked" in refused(store, expected=3)
    with pytest.raises(FitNotFound):
        apply(store, weights=False, fit_id=9)

    store.fits[1] = replace(fit, status=FitStatus.RUNNING)
    assert "not succeeded" in refused(store)

    old = dict(fit.report or {})
    old["fitted_on"] = old["fitted_on"] | {"engine_version": "0.0.1"}
    store.fits[1] = replace(fit, report=old)
    assert "engine 0.0.1" in refused(store)

    store.fits[1] = succeeded_fit(run, tune_weights=False)
    assert "no tuned weights" in refused(store, weights=True)

    empty = dict(fit.report or {})
    empty["replayed"] = empty["replayed"] | {"curves": [], "tests": []}
    store.fits[1] = replace(fit, report=empty)
    assert "no curve" in refused(store)


@pytest.mark.parametrize(
    ("section", "name", "value", "said"),
    [
        ("waves", "confidence_temperature", 0.12, "waves.confidence_temperature: 0.1 → 0.12"),
        ("waves", "guideline_weights", {"volume": 0.5}, "guideline_weights"),
        ("swings", "atr_period", 20, "swings.atr_period: 14 → 20"),
        ("gaps", "min_fvg_atr_multiple", 0.5, "gaps.min_fvg_atr_multiple"),
        ("data", "timeframes", ["1h", "4h", "1w"], "data.timeframes"),
        ("data", "analysis_lookback_bars", 999, "data.analysis_lookback_bars"),
    ],
)
def test_a_changed_setting_refuses_and_hides(
    run: SyntheticRun, fit: FitRow, section: str, name: str, value: Any, said: str
) -> None:
    store = store_for(run, fit)
    row = apply(store, weights=False)
    original = store.analysis.load_overrides()
    change(store, section, name, value)
    reasons = stale_reasons(row, settings_of(store), ENGINE_VERSION)
    assert any(said in r for r in reasons), reasons
    assert said in refused(store, expected=row.id)
    store.analysis.save_overrides(original)
    assert stale_reasons(row, settings_of(store), ENGINE_VERSION) == []


def test_a_new_engine_hides_it(run: SyntheticRun, fit: FitRow) -> None:
    store = store_for(run, fit)
    row = apply(store, weights=False)
    assert stale_reasons(row, settings_of(store), "9.9.9") == [
        f"engine version: {ENGINE_VERSION} → 9.9.9"
    ]


def test_a_run_without_15m_stays_valid_but_one_without_1w_does_not(
    run: SyntheticRun, fit: FitRow
) -> None:
    store = store_for(run, fit)
    row = apply(store, weights=False)
    change(store, "data", "timeframes", ["15m", "1h", "4h"])
    assert stale_reasons(row, settings_of(store), ENGINE_VERSION) == []
    change(store, "data", "timeframes", ["1h", "4h", "1d"])
    assert stale_reasons(row, settings_of(store), ENGINE_VERSION) == [
        "data.timeframes: 1h, 4h → 1h, 4h, 1d"
    ]


def test_revert_reaches_any_earlier_state(run: SyntheticRun, fit: FitRow) -> None:
    store = store_for(run, fit)
    start = settings_of(store)
    with pytest.raises(CalibrationConflict, match="nothing to undo"):
        revert(store)
    first = apply(store, weights=False)
    second = apply(store, weights=True, expected=first.id)

    back = revert(store)  # to the first
    assert (back.kind, back.undoes_id, back.method) == (
        CalibrationKind.REVERTED,
        second.id,
        CalibrationMethod.REPLAYED,
    )
    assert settings_of(store) == start
    assert stale_reasons(back, start, ENGINE_VERSION) == []

    forward = revert(store)  # undoing the revert
    assert forward.method is CalibrationMethod.RESCORED
    assert settings_of(store).waves.guideline_weights == {PLANTED: 4.0}

    none = revert(store, before=first.id)  # to none at all
    assert (none.curves, none.method, none.fitted_on) == (None, None, None)
    assert settings_of(store) == start  # as before the first change
    assert stale_reasons(none, settings_of(store), ENGINE_VERSION) == []
    with pytest.raises(CalibrationConflict, match="no change 99"):
        revert(store, before=99)
    assert len(store.rows) == 5


def test_weights_edited_by_hand_need_keep_weights(run: SyntheticRun, fit: FitRow) -> None:
    store = store_for(run, fit)
    apply(store, weights=True)
    change(store, "waves", "guideline_weights", {"volume": 0.5})
    with pytest.raises(CalibrationConflict, match="edited by hand"):
        revert(store)
    row = revert(store, keep_weights=True)
    assert row.curves is None
    assert row.weights_after == {Guideline.VOLUME: 0.5}
    assert settings_of(store).waves.guideline_weights == {Guideline.VOLUME: 0.5}


def test_a_fit_from_before_a_setting_stays_in_force_while_it_is_off(
    run: SyntheticRun, fit: FitRow
) -> None:
    store = store_for(run, fit)
    row = apply(store, weights=False)
    assert row.fitted_on is not None
    assert "move_on_retrace" not in row.fitted_on.context["waves"]
    change(store, "waves", "move_on_retrace", 0.0)
    assert stale_reasons(row, settings_of(store), ENGINE_VERSION) == []
    change(store, "waves", "move_on_retrace", 0.382)
    assert stale_reasons(row, settings_of(store), ENGINE_VERSION) == [
        "waves.move_on_retrace: None → 0.382"
    ]


def test_a_fit_from_before_time_windows_stays_in_force_while_they_are_off(
    run: SyntheticRun, fit: FitRow
) -> None:
    store = store_for(run, fit)
    row = apply(store, weights=False)
    assert row.fitted_on is not None
    assert "time_windows" not in row.fitted_on.context["waves"]
    change(store, "waves", "time_windows", False)
    assert stale_reasons(row, settings_of(store), ENGINE_VERSION) == []
    change(store, "waves", "time_windows", True)
    assert stale_reasons(row, settings_of(store), ENGINE_VERSION) == [
        "waves.time_windows: None → True"
    ]
