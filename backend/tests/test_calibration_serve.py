"""Which count or plan is shown a calibrated figure, and where it appears."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import errors

from swellchart import ENGINE_VERSION
from swellchart.api.analysis import CALIBRATED_NOTE, NOTE
from swellchart.api.calibrated import get_calibrator
from swellchart.api.gaps import get_now
from swellchart.calibration.apply import analysis_context
from swellchart.calibration.isotonic import wilson
from swellchart.calibration.model import (
    CalibrationRow,
    Curve,
    CurveBlock,
    FittedOn,
)
from swellchart.calibration.serve import NO_CALIBRATION, Calibrator
from swellchart.calibration.store import CalibrationStore
from swellchart.data.store import get_market_reader
from swellchart.db import get_user_settings_store
from swellchart.domain import (
    CalibrationBasis,
    CalibrationKind,
    CalibrationMethod,
    Direction,
    Pattern,
    Timeframe,
)
from swellchart.gaps.read_store import get_gap_reader
from swellchart.planner.plans import draft_at
from swellchart.planner.store import MemoryPlanStore, draft_from_row, draft_to_row, get_plan_store
from swellchart.settings import AnalysisSettings
from swellchart.waves.as_of import MemoryAsOfReader, get_as_of_reader
from swellchart.waves.nest_store import MemoryNestReader, get_nest_reader
from swellchart.waves.position import Zone
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.step import settings_hash
from swellchart.waves.store import MemoryScenarioStore, get_scenario_store
from tests.conftest import TRADER_ID, Headers, MemoryAnalysisSettingsStore, MemoryUserSettingsStore
from tests.copilot_fakes import copilot_world
from tests.data_fakes import BINANCE, MemoryCandleStore
from tests.gap_read_fakes import MemoryGapReader
from tests.plan_fakes import HOUR, T0, draft, snapshot, thrust_draft
from tests.test_waves_lifecycle import Harness

SHOWN = AnalysisSettings().waves.shown_per_timeframe


def curve(basis: CalibrationBasis, hits: int = 43, n: int = 100, **kw: Any) -> Curve:
    low, high = wilson(hits, n)
    block = CurveBlock(low=0, high=1, n=n, hits=hits, rate=hits / n, ci_low=low, ci_high=high)
    tfs = list(Timeframe)[1:]
    values: dict[str, Any] = {"pooled": True, "timeframes": tfs, "covers": tfs}
    values |= kw
    samples = {tf: 0 for tf in values["timeframes"]}
    return Curve(basis=basis, samples=samples, n=n, hits=hits, blocks=[block], **values)


def row(
    version: str, hashed: str, settings: AnalysisSettings | None = None, **kw: Any
) -> CalibrationRow:
    settings = settings or AnalysisSettings()
    fitted = FittedOn(
        run_id=1,
        instrument=BINANCE.key,
        start=date(2018, 1, 1),
        end=date(2026, 1, 1),
        timeframes=settings.data.timeframes,
        engine_version=version,
        settings_hash=hashed,
        context=analysis_context(settings),
        min_reward_to_risk=2.0,
        periods={},
    )
    counts, plans = CalibrationBasis.COUNTS, CalibrationBasis.PLANS
    values: dict[str, Any] = {
        "curves": [curve(counts), curve(plans, hits=30, n=60)],
        "method": CalibrationMethod.REPLAYED,
    }
    values |= kw
    weights = dict(settings.waves.guideline_weights)
    return CalibrationRow(
        1,
        CalibrationKind.APPLIED,
        T0,
        None,
        "Owner",
        1,
        None,
        engine_version=version,
        settings_hash=hashed,
        fitted_on=fitted,
        weights_before=weights,
        weights_after=weights,
        **values,
    )


def calibrator_for(s: Snapshot, **kw: Any) -> Calibrator:
    return Calibrator(row(s.engine_version, s.settings_hash, **kw), SHOWN)


def count(**kw: Any) -> Snapshot:
    values: dict[str, Any] = {"targets": (Zone(130, 140, ("x",), 1.0, ()),)} | kw
    return snapshot(Pattern.IMPULSE, Direction.UP, [100, 110, 104, 112], **values)


def test_a_shown_count_in_progress_has_a_figure_with_its_sample_size() -> None:
    s = count()
    figure = calibrator_for(s).for_snapshot(s)
    assert figure is not None
    assert (figure.probability, figure.sample_size) == (0.43, 100)
    assert (figure.basis, figure.pooled) == (CalibrationBasis.COUNTS, True)
    assert figure.low < 0.43 < figure.high


@pytest.mark.parametrize(
    "change",
    [
        {"current": False},
        {"rank": None},
        {"rank": SHOWN + 1},
        {"in_progress": False},
        {"targets": ()},
    ],
)
def test_counts_unlike_the_fitted_ones_have_none(change: dict[str, Any]) -> None:
    s = count(**change)
    assert calibrator_for(s).for_snapshot(s) is None


def test_no_figure_once_a_target_is_reached_or_for_other_versions_or_settings() -> None:
    s = count()
    calibrator = calibrator_for(s)
    assert calibrator.for_snapshot(replace(s, targets_hit=1)) is None
    assert calibrator.for_snapshot(replace(s, settings_hash="other")) is None
    assert calibrator.for_snapshot(replace(s, engine_version="0.0.1")) is None
    assert NO_CALIBRATION.for_snapshot(s) is None


def test_no_figure_outside_the_curve_or_for_a_timeframe_without_one() -> None:
    s = count()
    none = curve(CalibrationBasis.COUNTS, covers=[Timeframe.W1], pooled=False)
    assert calibrator_for(s, curves=[none]).for_snapshot(s) is None
    low = curve(CalibrationBasis.COUNTS)
    low = low.model_copy(update={"blocks": [low.blocks[0].model_copy(update={"high": 0.1})]})
    assert calibrator_for(s, curves=[low]).for_snapshot(s) is None


def test_the_interval_is_clipped_with_the_figure() -> None:
    s = count()
    rare = curve(CalibrationBasis.COUNTS, hits=0, n=1000)
    figure = calibrator_for(s, curves=[rare]).for_snapshot(s)
    assert figure is not None
    assert rare.blocks[0].ci_high < 0.01
    assert (figure.low, figure.probability, figure.high) == (0.01, 0.01, 0.01)
    sure = curve(CalibrationBasis.COUNTS, hits=1000, n=1000)
    figure = calibrator_for(s, curves=[sure]).for_snapshot(s)
    assert figure is not None
    assert (figure.low, figure.probability, figure.high) == (0.99, 0.99, 0.99)


def test_a_plan_is_shown_the_plans_curve_and_an_old_plan_none() -> None:
    d = draft()
    ref = d.scenario
    assert ref.engine_version is not None
    assert ref.settings_hash is not None
    calibrator = Calibrator(row(ref.engine_version, ref.settings_hash), SHOWN)
    figure = calibrator.for_plan(d)
    assert figure is not None
    assert (figure.basis, figure.probability, figure.sample_size) == (
        CalibrationBasis.PLANS,
        0.5,
        60,
    )
    old = replace(ref, engine_version=None, settings_hash=None)
    assert calibrator.for_plan(replace(d, scenario=old)) is None
    assert calibrator.for_plan(replace(d, rr_tp1=1.5)) is None  # below the fitted filter
    assert calibrator.for_plan(replace(d, rr_tp1=2.0)) is not None

    stored = draft_to_row(d)
    stored["scenario_id"], stored["scenario_as_of"] = ref.id, ref.as_of
    assert draft_from_row(stored).scenario == ref
    for name in ("engine_version", "settings_hash"):  # a plan stored before they were kept
        del stored["detail"]["scenario"][name]
    assert calibrator.for_plan(draft_from_row(stored)) is None


# get_calibrator ------------------------------------------------------------------------------


class OneRow:
    def __init__(self, found: CalibrationRow | Exception | None) -> None:
        self.found = found

    def current(self) -> CalibrationRow | None:
        if isinstance(self.found, Exception):
            raise self.found
        return self.found


def served(found: CalibrationRow | Exception | None, overrides: dict[str, Any]) -> Calibrator:
    analysis = MemoryAnalysisSettingsStore()
    analysis.overrides = overrides
    return get_calibrator(cast(CalibrationStore, OneRow(found)), analysis)


def test_only_a_valid_calibration_is_served() -> None:
    fresh = row(ENGINE_VERSION, settings_hash(AnalysisSettings()))
    assert served(fresh, {}).row is fresh
    assert served(fresh, {"waves": {"confidence_temperature": 0.5}}) == NO_CALIBRATION
    assert served(replace(fresh, engine_version="0.0.1"), {}) == NO_CALIBRATION
    assert served(replace(fresh, curves=None), {}) == NO_CALIBRATION
    assert served(None, {}) == NO_CALIBRATION


def test_the_read_endpoints_work_before_the_migration_is_pushed() -> None:
    assert served(errors.UndefinedTable("no such table"), {}) == NO_CALIBRATION


# The endpoints and the copilot --------------------------------------------------------------


# More than one shown count with a target still ahead, whichever wave families are switched on.
SERIES = [100.0, 110.0, 104.0, 130.0, 120.0]


@pytest.fixture
def harness(client: TestClient) -> Harness:
    h = Harness()
    h.run(SERIES)
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_market_reader] = lambda: MemoryCandleStore()
    app.dependency_overrides[get_gap_reader] = lambda: MemoryGapReader()
    app.dependency_overrides[get_scenario_store] = lambda: h.store
    app.dependency_overrides[get_nest_reader] = lambda: MemoryNestReader(h.store)
    app.dependency_overrides[get_as_of_reader] = lambda: MemoryAsOfReader(h.store)
    return h


def apply_to(client: TestClient, store: MemoryScenarioStore) -> None:
    """A calibration that fits the stored counts."""
    some = store.list_current(BINANCE.id, BINANCE.key, [Timeframe.H4])[0]
    calibrator = calibrator_for(some)
    cast(FastAPI, client.app).dependency_overrides[get_calibrator] = lambda: calibrator


def test_scenarios_carry_the_figure_and_history_never_does(
    client: TestClient, harness: Harness, trader: Headers
) -> None:
    def fetch(path: str, **params: str) -> dict[str, Any]:
        response = client.get(path, params=params, headers=trader)
        assert response.status_code == 200, response.text
        return cast(dict[str, Any], response.json())

    listed = fetch("/scenarios", instrument=BINANCE.key, tf="4h")["scenarios"]
    assert all(s["calibrated"] is None for s in listed)
    apply_to(client, harness.store)
    listed = fetch("/scenarios", instrument=BINANCE.key, tf="4h")["scenarios"]
    figures = [s for s in listed if s["calibrated"]]
    assert figures
    assert all(s["rank"] <= SHOWN for s in figures)
    detail = fetch(f"/scenarios/{figures[0]['scenario_id']}")
    assert detail["scenario"]["calibrated"]["sample_size"] == 100
    assert detail["history"]
    assert all(h["calibrated"] is None for h in detail["history"])


def test_the_summary_says_so_and_a_replay_has_none(
    client: TestClient, harness: Harness, trader: Headers
) -> None:
    def summary(**params: str) -> dict[str, Any]:
        response = client.get(
            "/analysis/summary", params={"instrument": BINANCE.key} | params, headers=trader
        )
        assert response.status_code == 200, response.text
        return cast(dict[str, Any], response.json())

    def figures(body: dict[str, Any]) -> list[object]:
        return [s["calibrated"] for t in body["timeframes"] for s in t["scenarios"]]

    assert summary()["note"] == NOTE
    apply_to(client, harness.store)
    now = summary()
    assert any(figures(now))
    assert now["note"] == NOTE + CALIBRATED_NOTE
    newest = max(
        s.as_of for s in harness.store.list_current(BINANCE.id, BINANCE.key, [Timeframe.H4])
    )
    replay = summary(as_of=(newest + timedelta(hours=4)).isoformat())
    assert figures(replay)
    assert not any(figures(replay))
    assert replay["note"] == NOTE


def test_plans_carry_the_figure(
    client: TestClient, user_store: MemoryUserSettingsStore, trader: Headers
) -> None:
    d = draft()
    plans = MemoryPlanStore(clock=lambda: T0 + 41 * HOUR)
    plan_id = plans.apply(TRADER_ID, [], [d], T0 + 40 * HOUR, None).inserted[0]
    assert d.scenario.engine_version is not None
    assert d.scenario.settings_hash is not None
    made_by = row(d.scenario.engine_version, d.scenario.settings_hash)
    calibrator = Calibrator(made_by, SHOWN)
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_plan_store] = lambda: plans
    app.dependency_overrides[get_market_reader] = lambda: MemoryCandleStore()
    app.dependency_overrides[get_user_settings_store] = lambda: user_store
    app.dependency_overrides[get_calibrator] = lambda: calibrator
    one = client.get(f"/plans/{plan_id}", headers=trader).json()
    listed = client.get("/plans", headers=trader).json()["plans"][0]
    journaled = client.post(
        f"/plans/{plan_id}/journal", json={"taken": False, "notes": "n"}, headers=trader
    ).json()
    for plan in (one, listed, journaled):
        assert plan["scenario"]["calibrated"]["sample_size"] == 60


def test_the_copilot_tools_pass_the_figure_on() -> None:
    world = copilot_world()
    some = world.data.scenarios.get("btc-1d-000001")
    assert some is not None
    world.data = replace(world.data, calibrator=calibrator_for(some))

    def run(name: str, args: dict[str, Any]) -> str:
        return world.toolbox().run(name, args).content

    calls: list[tuple[str, dict[str, Any]]] = [
        ("get_analysis_summary", {"instrument": BINANCE.key}),
        ("list_scenarios", {"instrument": BINANCE.key, "timeframe": "1d"}),
        ("get_scenario", {"id": "btc-1d-000001"}),
    ]
    for name, args in calls:
        assert '"sample_size":100' in run(name, args).replace(" ", ""), name


def test_a_thrust_plan_keeps_the_figure_it_was_made_with_as_its_entry_moves(
    client: TestClient, user_store: MemoryUserSettingsStore, trader: Headers
) -> None:
    """The fit saw each plan's likelihood and reward to risk as it was made, so those are what a
    moving entry's figure is looked up with, not the current bar's level."""
    d = thrust_draft()
    later = draft_at(d, d.as_of + HOUR)
    assert later.rr_tp1 > d.rr_tp1
    assert d.scenario.engine_version is not None
    assert d.scenario.settings_hash is not None
    made_by = row(d.scenario.engine_version, d.scenario.settings_hash)
    assert made_by.fitted_on is not None
    plans = MemoryPlanStore(clock=lambda: d.as_of)
    plan_id = plans.apply(TRADER_ID, [], [d], d.as_of, None).inserted[0]
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_plan_store] = lambda: plans
    app.dependency_overrides[get_market_reader] = lambda: MemoryCandleStore()
    app.dependency_overrides[get_user_settings_store] = lambda: user_store
    app.dependency_overrides[get_now] = lambda: d.as_of + HOUR

    def served_with(minimum: float) -> dict[str, Any]:
        assert made_by.fitted_on is not None
        fitted = made_by.fitted_on.model_copy(update={"min_reward_to_risk": minimum})
        app.dependency_overrides[get_calibrator] = lambda: Calibrator(
            replace(made_by, fitted_on=fitted), SHOWN
        )
        response = client.get(f"/plans/{plan_id}", headers=trader)
        assert response.status_code == 200, response.text
        return cast(dict[str, Any], response.json())

    shown = served_with(d.rr_tp1)
    assert shown["reward_to_risk"] == pytest.approx(later.rr_tp1)  # the entry has moved
    assert shown["scenario"]["calibrated"]["sample_size"] == 60
    assert shown["scenario"]["relative_confidence"] == d.scenario.relative_confidence
    # Made below the fitted filter: the current level passing it changes nothing.
    between = (d.rr_tp1 + later.rr_tp1) / 2
    assert served_with(between)["scenario"]["calibrated"] is None
