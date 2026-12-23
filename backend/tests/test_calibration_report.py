"""The fit's report, and that the test years take no part in what it chooses."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import polars as pl
import pytest

from swellchart.calibration import report as report_module
from swellchart.calibration.model import FitReport, Observation
from swellchart.calibration.report import build_fit_report
from swellchart.domain import CalibrationBasis, CalibrationMethod, CountResolution, Timeframe
from tests.calibration_fakes import SyntheticRun, at, spliced, synthetic_run, without_target


def fit(run: SyntheticRun, *, tune: bool = True, earlier: int = 0) -> FitReport:
    return build_fit_report(run.inputs, run.features, tune_weights=tune, earlier_fits=earlier)


def before_the_test_years(report: FitReport) -> dict[str, Any]:
    """Everything that may not depend on an observation made in them."""
    out = report.model_dump(mode="json")
    out.pop("excluded")  # of the whole run, and nothing is chosen by it
    for name in ("replayed", "rescored"):
        out[name].pop("tests")
    tuning = out["tuning"]
    for name in ("test_brier_run", "test_brier_tuned", "difference", "low", "high", "verdict"):
        tuning.pop(name)
    tuning["plan_effect"] = [p for p in tuning["plan_effect"] if p["period"] != "test"]
    return out


def test_no_look_ahead_end_to_end() -> None:
    """Every hit made from 2025 flipped and every likelihood there replaced."""
    base = synthetic_run(seed=1)
    other = spliced(base, synthetic_run(seed=9), 2025)
    one, two = fit(base), fit(other)
    assert one.rescored is not None
    assert one.tuning != two.tuning  # the test years did change
    assert before_the_test_years(one) == before_the_test_years(two)


def test_validation_does_not_move_what_training_found() -> None:
    base = synthetic_run(seed=1)
    changed = spliced(base, synthetic_run(seed=9), 2023)
    one, two = fit(base).tuning, fit(changed).tuning
    assert one is not None
    assert two is not None
    assert [(c.strength, c.weights, c.training_loss) for c in one.candidates] == [
        (c.strength, c.weights, c.training_loss) for c in two.candidates
    ]


def test_a_tuned_report_has_both_curve_sets() -> None:
    report = fit(synthetic_run(), earlier=2)
    assert report.replayed.method is CalibrationMethod.REPLAYED
    assert report.rescored is not None
    assert report.rescored.method is CalibrationMethod.RESCORED
    assert report.rescored.weights == report.tuning.weights_tuned  # type: ignore[union-attr]
    for curves in (report.replayed, report.rescored):
        assert {c.basis for c in curves.curves} == set(CalibrationBasis)
        assert [(t.basis, t.covers) for t in curves.tests] == [
            (c.basis, c.covers) for c in curves.curves
        ]
        assert not curves.missing
    assert report.tuning is not None
    assert [p.period for p in report.tuning.plan_effect] == ["validation", "test"]
    assert all(p.plans_after <= p.plans_before for p in report.tuning.plan_effect)
    assert any("earlier fit" in n for n in report.notes)
    assert FitReport.model_validate(report.model_dump(mode="json")) == report


def test_without_tuning() -> None:
    report = build_fit_report(synthetic_run().inputs, None, tune_weights=False, earlier_fits=0)
    assert (report.tuning, report.rescored) == (None, None)
    assert report.replayed.curves


def test_a_run_from_2025_on_has_no_curves_and_says_why() -> None:
    run = synthetic_run()
    late = replace(
        run.inputs,
        scenarios=[s for s in run.inputs.scenarios if s.created_at >= at(2025)],
        trades=[x for x in run.inputs.trades if x.trade.made_at >= at(2025)],
    )
    years = {y: f for y, f in run.years.items() if y >= 2025}
    report = fit(SyntheticRun(late, years))
    assert report.replayed.curves == []
    assert set(report.replayed.missing) == set(CalibrationBasis)
    assert "0 counts" in report.replayed.missing[CalibrationBasis.COUNTS]
    assert report.tuning is not None
    assert report.tuning.status == "not_enough_data"


def test_counts_without_an_open_target_are_no_observations() -> None:
    report = fit(without_target(synthetic_run()), tune=False)
    assert {c.basis for c in report.replayed.curves} == {CalibrationBasis.PLANS}


def test_the_report_holds_nothing_personal() -> None:
    text = fit(synthetic_run()).model_dump_json()
    # One plan filter is kept on purpose: plans below it have no figure.
    assert text.count("risk") == text.count('"min_reward_to_risk"') == 1
    for word in ("equity", "min_relative_confidence", "user"):
        assert word not in text


def test_the_tuning_groups_come_from_the_training_years_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4h has plenty of counts, but only from 2023 on: it must not shape what tuning scores."""
    run = synthetic_run()
    scenarios = [
        s for s in run.inputs.scenarios if s.timeframe is Timeframe.H1 or s.shown_at.year >= 2023
    ]
    late = SyntheticRun(replace(run.inputs, scenarios=scenarios), run.years)
    found: list[dict[Timeframe, int]] = []
    real = report_module.training_groups

    def spy(train: Sequence[Observation]) -> dict[Timeframe, int]:
        found.append(real(train))
        return found[-1]

    monkeypatch.setattr(report_module, "training_groups", spy)
    fit(late)
    assert found == [{Timeframe.H1: 0}]


def test_scoring_data_that_does_not_reproduce_leaves_only_the_tuning_out() -> None:
    run = synthetic_run()
    features = run.features.with_columns(confidence=pl.col("confidence") * 0.5)
    report = build_fit_report(run.inputs, features, tune_weights=True, earlier_fits=0)
    assert report.replayed == fit(run, tune=False).replayed
    assert report.rescored is None
    assert report.tuning is not None
    assert (report.tuning.status, report.tuning.weights_tuned) == ("unavailable", None)
    assert "only the curves were fitted" in report.tuning.detail


def test_how_many_were_decided_after_the_count_had_left_is_reported() -> None:
    run = synthetic_run()
    scenarios = [replace(s, resolved_away=i < 7) for i, s in enumerate(run.inputs.scenarios)]
    assert fit(run).decided_after_left == 0
    assert (
        fit(SyntheticRun(replace(run.inputs, scenarios=scenarios), run.years)).decided_after_left
        == 7
    )


def test_what_a_curve_could_not_use_is_said_by_timeframe_and_reason() -> None:
    run = synthetic_run()
    hourly = [s for s in run.inputs.scenarios if s.timeframe is Timeframe.H1]
    undecided = {s.scenario_id for s in hourly[:3]}
    unknown = hourly[3].scenario_id
    scenarios = [
        replace(s, resolved_at=None, resolved_away=None, resolution=CountResolution.UNRESOLVED)
        if s.scenario_id in undecided
        else replace(s, open_target=None)
        if s.scenario_id == unknown
        else s
        for s in run.inputs.scenarios
    ]
    report = fit(SyntheticRun(replace(run.inputs, scenarios=scenarios), run.years))
    assert report.excluded == {
        CalibrationBasis.COUNTS: {Timeframe.H1: {"not_recorded": 1, "unresolved": 3}},
        CalibrationBasis.PLANS: {},
    }
    assert FitReport.model_validate(report.model_dump(mode="json")) == report
