"""One fit of a finished run: the curves, the tuned weights if asked, and how each did on the test
years. Pure."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import numpy as np
import polars as pl

from swellchart.backtest.metrics import plan_stats
from swellchart.backtest.model import ReportInputs
from swellchart.calibration import isotonic, tune
from swellchart.calibration.apply import analysis_context
from swellchart.calibration.model import (
    Curve,
    CurveSet,
    CurveTest,
    Excluded,
    FitReport,
    FittedOn,
    Observation,
    PeriodCounts,
    PlanEffect,
    Tuning,
)
from swellchart.calibration.observations import (
    bins,
    count_observations,
    plan_observations,
)
from swellchart.calibration.periods import TEST, VALIDATION, Split, split
from swellchart.calibration.rescore import (
    RescoreMismatch,
    ScoreRows,
    check_reproduces,
    rescorer,
)
from swellchart.domain import CalibrationBasis, CalibrationMethod, Guideline, Timeframe
from swellchart.settings import AnalysisSettings, UserSettings, WaveSettings
from swellchart.waves.step import settings_hash

NOTES = (
    "Figures describe what past counts did. They are not a forecast.",
    "Observations overlap in time, so the 95% intervals are narrower than the data supports.",
)
TUNED_NOTES = (
    "Tuned figures come from scoring the run's stored counts again, not from a new replay: which "
    "counts the search keeps, when they are first shown, the parents' ranking and any plan the new "
    "weights would newly open are not recomputed.",
    "After applying tuned weights, the sound next step is a new backtest with them and a new fit.",
)
# Where an observation's row is: the year's file, and the scenario or plan id.
Key = tuple[int, str]


class ScoringData:
    """Finds each observation's row in a run's scoring data."""

    def __init__(self, frame: pl.DataFrame) -> None:
        self.frame = frame.with_row_index("row")
        self.counts: dict[Key, int] = {
            (year, key): row
            for row, year, key in self.frame.filter(pl.col("first_shown"))
            .select("row", "year", "scenario_id")
            .iter_rows()
        }
        self.plans: dict[Key, int] = {
            (year, str(plan)): row
            for row, year, plan in self.frame.select("row", "year", "plan_ids")
            .explode("plan_ids")
            .drop_nulls("plan_ids")
            .iter_rows()
        }

    def sample(
        self,
        observations: Sequence[Observation],
        groups: dict[Timeframe, int],
    ) -> tune.Sample:
        """Counts observations with a row, and the sets they are in."""
        found = [o for o in observations if (o.year, o.key) in self.counts]
        rows = np.array([self.counts[(o.year, o.key)] for o in found], dtype=np.int64)
        sets = self.frame["set_id"].to_numpy()
        mine = np.isin(sets, sets[rows])
        position = np.cumsum(mine) - 1
        return tune.Sample(
            ScoreRows.of(self.frame.filter(pl.Series(mine))),
            position[rows].astype(np.int64),
            np.array([o.hit for o in found], dtype=np.bool_),
            np.array([groups.get(o.timeframe, -1) for o in found], dtype=np.int64),
            np.array([o.made_at.year * 12 + o.made_at.month for o in found], dtype=np.int64),
        )


def training_groups(train: Sequence[Observation]) -> dict[Timeframe, int]:
    """A timeframe with enough training counts is scored on its own curve; the others share one
    if together they have enough, and are left out if not."""
    counts: dict[Timeframe, int] = {}
    for o in train:
        counts[o.timeframe] = counts.get(o.timeframe, 0) + 1
    groups = {
        tf: i
        for i, tf in enumerate(t for t in Timeframe if counts.get(t, 0) >= isotonic.MIN_SAMPLES)
    }
    rest = [tf for tf in counts if tf not in groups]
    if sum(counts[tf] for tf in rest) >= isotonic.MIN_SAMPLES:
        shared = len(groups)
        groups.update(dict.fromkeys(rest, shared))
    return groups


def _test(curve: Curve, test: Sequence[Observation]) -> CurveTest:
    mine = [o for o in test if o.timeframe in curve.covers]
    n = len(mine)
    if n == 0:
        return CurveTest(
            basis=curve.basis,
            covers=curve.covers,
            n=0,
            months=0,
            brier=None,
            base_brier=None,
            difference=None,
            low=None,
            high=None,
            verdict="not_enough_data",
            bins=[],
        )
    confidence = np.array([o.confidence for o in mine])
    hit = np.array([o.hit for o in mine], dtype=np.float64)
    error = (isotonic.predict(curve.blocks, confidence) - hit) ** 2
    base = (isotonic.clip(curve.hits / curve.n) - hit) ** 2
    month = np.array([o.made_at.year * 12 + o.made_at.month for o in mine], dtype=np.int64)
    found = tune.blocked_difference(error - base, np.full(n, 1.0 / n), month)
    measured = np.isfinite(found.se)
    return CurveTest(
        basis=curve.basis,
        covers=curve.covers,
        n=n,
        months=found.months,
        brier=float(error.mean()),
        base_brier=float(base.mean()),
        difference=found.value,
        low=found.value - 2 * found.se if measured else None,
        high=found.value + 2 * found.se if measured else None,
        verdict=tune.verdict(found, n),
        bins=bins(mine),
    )


def _curve_set(
    method: CalibrationMethod,
    weights: dict[Guideline, float],
    observations: dict[CalibrationBasis, list[Observation]],
    replayed: Sequence[Timeframe],
) -> CurveSet:
    curves: list[Curve] = []
    tests: list[CurveTest] = []
    missing: dict[CalibrationBasis, str] = {}
    for basis, mine in observations.items():
        parts = split(mine)
        found = isotonic.fit_curves(parts.fit_sample, basis, replayed)
        if not found:
            missing[basis] = (
                f"{len(parts.fit_sample)} {basis.value} were made and resolved between 2018 and "
                f"{TEST.start:%Y}: a curve needs {isotonic.MIN_SAMPLES}."
            )
        curves += found
        tests += [_test(c, parts.test) for c in found]
    return CurveSet(method=method, weights=weights, curves=curves, tests=tests, missing=missing)


def _period_counts(parts: Split) -> PeriodCounts:
    return PeriodCounts(
        train=len(parts.train),
        validation=len(parts.validation),
        test=len(parts.test),
        train_to_validation=len(parts.train_to_validation),
        purged=parts.purged,
        before=parts.before,
    )


def _plan_effect(
    inputs: ReportInputs, rescored: dict[Key, float], floor: float
) -> list[PlanEffect]:
    out = []
    for period in (VALIDATION, TEST):
        trades = [
            x
            for x in inputs.trades
            if x.trade.made_at >= period.start
            and (period.end is None or x.trade.made_at < period.end)
        ]
        # A plan without a row is left as it was.
        still = [
            x
            for x in trades
            if rescored.get((x.trade.made_at.year, str(x.trade.plan_id)), floor) >= floor
        ]
        out.append(
            PlanEffect(
                period="validation" if period is VALIDATION else "test",
                plans_before=len(trades),
                plans_after=len(still),
                expectancy_before=plan_stats(trades, 0).expectancy_r,
                expectancy_after=plan_stats(still, 0).expectancy_r,
            )
        )
    return out


def _tune(
    inputs: ReportInputs,
    features: pl.DataFrame,
    waves: WaveSettings,
    observations: dict[CalibrationBasis, list[Observation]],
    replayed: Sequence[Timeframe],
) -> tuple[Tuning, CurveSet | None]:
    data = ScoringData(features)
    check_reproduces(ScoreRows.of(data.frame), waves)
    parts = split(observations[CalibrationBasis.COUNTS])
    groups = training_groups(parts.train)
    train = data.sample(parts.train, groups)
    validation = data.sample(parts.validation, groups)
    choice = tune.choose(train, validation, waves.guideline_weights, waves)
    test = data.sample(parts.test, groups)
    judged = tune.judge(choice, train, test, waves)

    effect: list[PlanEffect] = []
    rescored: CurveSet | None = None
    if choice.weights_tuned is not None:
        weights = choice.weights_tuned
        confidence = rescorer(ScoreRows.of(data.frame), weights, waves).confidences()
        floor = UserSettings.from_overrides(inputs.run.user_settings).risk.min_relative_confidence
        plan_values = {k: float(confidence[row]) for k, row in data.plans.items()}
        count_values = {k: float(confidence[row]) for k, row in data.counts.items()}
        effect = _plan_effect(inputs, plan_values, floor)
        again = {
            CalibrationBasis.COUNTS: [
                replace(o, confidence=count_values[(o.year, o.key)])
                for o in observations[CalibrationBasis.COUNTS]
                if (o.year, o.key) in count_values
            ],
            # Only the plans the new weights would still have made.
            CalibrationBasis.PLANS: [
                replace(o, confidence=plan_values[(o.year, o.key)])
                for o in observations[CalibrationBasis.PLANS]
                if plan_values.get((o.year, o.key), -1.0) >= floor
            ],
        }
        rescored = _curve_set(CalibrationMethod.RESCORED, weights, again, replayed)

    tuning = Tuning(
        status=choice.status,
        detail=choice.detail,
        weights_run=choice.weights_run,
        weights_tuned=choice.weights_tuned,
        candidates=choice.candidates,
        training=choice.training,
        validation=choice.validation,
        test=judged.n,
        test_brier_run=judged.brier_run,
        test_brier_tuned=judged.brier_tuned,
        difference=judged.difference,
        low=judged.low,
        high=judged.high,
        verdict=judged.verdict,
        plan_effect=effect,
    )
    return tuning, rescored


def _unavailable(reason: str, weights: dict[Guideline, float]) -> Tuning:
    return Tuning(
        status="unavailable",
        detail=f"The weights could not be tuned, so only the curves were fitted: {reason}",
        weights_run=weights,
        weights_tuned=None,
        candidates=[],
        training=0,
        validation=0,
        test=0,
    )


def _excluded(inputs: ReportInputs, replayed: Sequence[Timeframe]) -> Excluded:
    """Why counts and plans are not observations. A timeframe with none left out is not listed."""
    out: Excluded = {CalibrationBasis.COUNTS: {}, CalibrationBasis.PLANS: {}}
    for tf in replayed:
        counts = count_observations([s for s in inputs.scenarios if s.timeframe is tf])[1]
        plans = plan_observations([x for x in inputs.trades if x.trade.timeframe is tf])[1]
        for basis, found in ((CalibrationBasis.COUNTS, counts), (CalibrationBasis.PLANS, plans)):
            if found:
                out[basis][tf] = dict(sorted(found.items()))
    return out


def build_fit_report(
    inputs: ReportInputs,
    features: pl.DataFrame | None,
    *,
    tune_weights: bool,
    earlier_fits: int,
    unusable: str | None = None,
) -> FitReport:
    """`features`: the run's scoring data (`FeatureFiles.load`), needed to tune. `earlier_fits`:
    how many succeeded before, each having looked at the same test years. `unusable`: why the
    scoring data could not be read."""
    run = inputs.run
    settings = AnalysisSettings.from_overrides(run.analysis_settings)
    replayed = settings.data.timeframes
    plans, _ = plan_observations(inputs.trades)
    counts, _ = count_observations(inputs.scenarios)
    observations = {CalibrationBasis.COUNTS: counts, CalibrationBasis.PLANS: plans}
    replayed_set = _curve_set(
        CalibrationMethod.REPLAYED,
        tune.canonical(settings.waves.guideline_weights),
        observations,
        replayed,
    )
    tuning: Tuning | None = None
    rescored: CurveSet | None = None
    if tune_weights:
        if features is None and unusable is None:
            raise ValueError("tuning needs the run's scoring data")
        if features is not None:
            try:
                tuning, rescored = _tune(inputs, features, settings.waves, observations, replayed)
            except RescoreMismatch as exc:
                unusable = str(exc)
        if unusable is not None:  # the replayed curves do not need the scoring data
            tuning = _unavailable(unusable, tune.canonical(settings.waves.guideline_weights))
    engines = {c.engine_version for c in inputs.chunks if c.engine_version is not None}
    notes = [*NOTES, *(TUNED_NOTES if rescored is not None else ())]
    if earlier_fits:
        notes.append(
            f"{earlier_fits} earlier fit(s) have looked at the same test years, so they are less "
            "untouched than they were."
        )
    return FitReport(
        fitted_on=FittedOn(
            run_id=run.id,
            instrument=run.instrument,
            start=run.start,
            end=run.end,
            timeframes=replayed,
            engine_version=next(iter(engines), run.engine_version),
            settings_hash=settings_hash(settings),
            context=analysis_context(settings),
            min_reward_to_risk=UserSettings.from_overrides(
                run.user_settings
            ).risk.min_reward_to_risk,
            periods={b: _period_counts(split(o)) for b, o in observations.items()},
        ),
        earlier_fits=earlier_fits,
        decided_after_left=sum(o.away for o in counts),
        excluded=_excluded(inputs, replayed),
        replayed=replayed_set,
        tuning=tuning,
        rescored=rescored,
        notes=notes,
    )
