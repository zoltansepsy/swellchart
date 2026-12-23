"""The shapes of calibration: the observation everything is fitted on, and the fit's report.

The report's models are stored as they are (`model_dump(mode="json")`) and returned by the API
unchanged, so there is one definition. A report is shared once it is applied, so none holds an
equity. Of the admin's personal settings, `fitted_on.min_reward_to_risk` is in it, and the plans
curve starts at about their minimum relative likelihood.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from swellchart.domain import (
    CalibrationBasis,
    CalibrationKind,
    CalibrationMethod,
    FitStatus,
    Guideline,
    Timeframe,
)

Verdict = Literal["better", "worse", "no_clear_difference", "not_enough_data"]
TuningStatus = Literal["tuned", "kept", "not_enough_data", "unavailable"]
PeriodName = Literal["train", "validation", "test"]
# Counts or plans a curve could not use, over the whole run: basis, timeframe, reason.
Excluded = dict[CalibrationBasis, dict[Timeframe, dict[str, int]]]


@dataclass(frozen=True, slots=True)
class Observation:
    """One past count or plan: the relative likelihood it had, and whether it reached the first
    target."""

    timeframe: Timeframe
    confidence: float  # when first shown (a count) or made (a plan)
    hit: bool
    made_at: datetime  # first shown, or made
    resolved_at: datetime
    # Where its row is in the run's scoring data: the year's file, and the scenario id (counts) or
    # the plan id (plans).
    year: int = 0
    key: str = ""
    proxy: bool = False  # a plan priced on the wave series, before the perpetual's history
    away: bool = False  # a count decided only after it had left the stored set


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CurveBlock(_Model):
    """A step of the curve: of the `n` past observations with a confidence from `low` to `high`,
    `hits` reached the target."""

    low: float
    high: float
    n: int
    hits: int
    rate: float
    ci_low: float  # 95% Wilson interval
    ci_high: float


class Curve(_Model):
    basis: CalibrationBasis
    pooled: bool  # fitted on several timeframes together
    timeframes: list[Timeframe]  # the ones its observations come from
    covers: list[Timeframe]  # the ones it is used for
    samples: dict[Timeframe, int]
    n: int
    hits: int
    blocks: list[CurveBlock]


class Bin(_Model):
    low: float
    high: float
    n: int
    hits: int
    mean_confidence: float
    rate: float
    ci_low: float
    ci_high: float


class Reliability(_Model):
    n: int
    hits: int
    proxies: int
    excluded: dict[str, int]  # left out, by reason
    bins: list[Bin]
    by_timeframe: dict[Timeframe, list[Bin]]


class CurveTest(_Model):
    """A curve on the observations of the test period, which it was not fitted on."""

    basis: CalibrationBasis
    covers: list[Timeframe]
    n: int
    months: int
    brier: float | None
    base_brier: float | None  # of always saying the fit sample's rate
    difference: float | None  # brier - base_brier: below 0 is better
    low: float | None  # difference -/+ two standard errors
    high: float | None
    verdict: Verdict
    bins: list[Bin]


class CurveSet(_Model):
    method: CalibrationMethod
    weights: dict[Guideline, float]
    curves: list[Curve]
    tests: list[CurveTest]
    missing: dict[CalibrationBasis, str]  # why a basis has no curve


class PeriodCounts(_Model):
    train: int
    validation: int
    test: int
    train_to_validation: int  # made in train, resolved in validation
    purged: int  # made before the test period, resolved in it: in no period
    before: int  # made before the train period: in no period


class FittedOn(_Model):
    run_id: int
    instrument: str
    start: date
    end: date
    timeframes: list[Timeframe]
    engine_version: str
    settings_hash: str
    context: dict[str, Any]  # `apply.analysis_context` of the run's settings
    # The run's own plan filter: the plans curve says nothing about plans below it.
    min_reward_to_risk: float
    periods: dict[CalibrationBasis, PeriodCounts]


class Candidate(_Model):
    strength: float  # the cost per change (lambda)
    weights: dict[Guideline, float]
    training_loss: float
    validation_loss: float


class PlanEffect(_Model):
    """The run's plans against those the tuned weights would still have made. New plans they would
    have opened are unknown."""

    period: PeriodName
    plans_before: int
    plans_after: int
    expectancy_before: float | None  # R per plan
    expectancy_after: float | None


class Tuning(_Model):
    status: TuningStatus
    detail: str
    weights_run: dict[Guideline, float]
    weights_tuned: dict[Guideline, float] | None
    candidates: list[Candidate]
    training: int
    validation: int
    test: int
    test_brier_run: float | None = None
    test_brier_tuned: float | None = None
    difference: float | None = None
    low: float | None = None
    high: float | None = None
    verdict: Verdict | None = None
    plan_effect: list[PlanEffect] = []


class FitReport(_Model):
    version: int = 1
    fitted_on: FittedOn
    earlier_fits: int  # fits that looked at the same test years before this one
    # Of the counts observations, those price decided only after the count had left the set.
    decided_after_left: int
    excluded: Excluded
    replayed: CurveSet
    tuning: Tuning | None
    rescored: CurveSet | None
    notes: list[str]


@dataclass(frozen=True, slots=True)
class FeatureRow:
    """One year of a run's scoring data, as its `backtest_features` row."""

    run_id: int
    year: int
    object_path: str
    sha256: str
    byte_size: int
    set_count: int
    row_count: int


@dataclass(frozen=True, slots=True)
class FitRow:
    id: int
    user_id: UUID
    run_id: int
    tune: bool
    status: FitStatus
    engine_version: str
    settings_hash: str
    attempts: int  # the claim that owns it while it is running
    report: dict[str, Any] | None  # a `FitReport`
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    excluded: dict[str, Any] | None = None  # the report's `excluded`, which lists carry too


@dataclass(frozen=True, slots=True)
class Change:
    """A new row of the shared history, and the settings it changes."""

    kind: CalibrationKind
    fit_id: int | None
    undoes_id: int | None
    # The five are None together: no calibration in force.
    curves: list[Curve] | None
    method: CalibrationMethod | None
    engine_version: str | None
    settings_hash: str | None
    fitted_on: FittedOn | None
    weights_before: dict[Guideline, float]
    weights_after: dict[Guideline, float]
    overrides: dict[str, Any] | None  # the analysis settings to store; None: unchanged


@dataclass(frozen=True, slots=True)
class CalibrationRow:
    id: int
    kind: CalibrationKind
    applied_at: datetime
    applied_by: UUID | None
    applied_by_name: str | None
    fit_id: int | None
    undoes_id: int | None
    curves: list[Curve] | None
    method: CalibrationMethod | None
    engine_version: str | None
    settings_hash: str | None
    fitted_on: FittedOn | None
    weights_before: dict[Guideline, float]
    weights_after: dict[Guideline, float]
