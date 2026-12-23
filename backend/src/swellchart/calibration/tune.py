"""Searching guideline weights by rescoring stored sets (spec: weight tuning trained on 2018-2022,
validated on 2023-2024, tested on 2025 to date). Pure and deterministic.

`choose` has no test parameter and `judge` runs once, after it: that is what keeps the test years
untouched.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from swellchart.calibration import isotonic
from swellchart.calibration.model import Candidate, CurveBlock, TuningStatus, Verdict
from swellchart.calibration.rescore import Rescorer, ScoreRows, rescorer
from swellchart.domain import Guideline
from swellchart.settings import WaveSettings

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]
BoolArray = npt.NDArray[np.bool_]

GRID = (0.0, 0.25, 0.5, 1.0, 2.0, 4.0)
STRENGTHS = (0.005, 0.001, 0.0002)  # the cost per change, strongest first
MAX_PASSES = 4
MIN_TRAINING, MIN_VALIDATION, MIN_TEST = 1000, 200, 200
MIN_TEST_MONTHS = 6
MIN_PRESENT = 100  # a guideline in fewer training counts keeps its weight
EPS = 1e-9


@dataclass(frozen=True)
class Sample:
    """One period's observations over the stored sets they are in."""

    rows: ScoreRows  # only those sets
    row: IntArray  # each observation's row
    hit: BoolArray
    group: IntArray  # the curve it is scored on; -1: none
    month: IntArray  # year * 12 + month of made_at


@dataclass(frozen=True, slots=True)
class Difference:
    """A weighted mean of paired differences, with its standard error from the months."""

    value: float
    se: float
    months: int


@dataclass(frozen=True)
class Choice:
    status: TuningStatus
    detail: str
    weights_run: dict[Guideline, float]
    weights_tuned: dict[Guideline, float] | None
    candidates: list[Candidate]
    training: int
    validation: int


@dataclass(frozen=True, slots=True)
class Judgement:
    n: int
    brier_run: float | None = None
    brier_tuned: float | None = None
    difference: float | None = None
    low: float | None = None
    high: float | None = None
    verdict: Verdict | None = None


def canonical(weights: Mapping[Guideline, float]) -> dict[Guideline, float]:
    """Without the entries that weigh 1, the default: `settings_hash` tells {} from {x: 1.0}."""
    return {g: float(weights[g]) for g in Guideline if g in weights and weights[g] != 1.0}


def blocked_difference(diff: FloatArray, weight: FloatArray, month: IntArray) -> Difference:
    """Counts overlap in time, so the error is clustered by month. `weight` sums to 1."""
    months, index = np.unique(month, return_inverse=True)
    m = len(months)
    if m == 0:
        return Difference(0.0, math.inf, 0)
    d = np.bincount(index, weights=weight * diff, minlength=m)
    w = np.bincount(index, weights=weight, minlength=m)
    total = float(d.sum())
    if m < 2:
        return Difference(total, math.inf, m)
    se = math.sqrt(m / (m - 1) * float(((d - total * w) ** 2).sum()))
    return Difference(total, se, m)


def verdict(difference: Difference, n: int) -> Verdict:
    if n < MIN_TEST or difference.months < MIN_TEST_MONTHS:
        return "not_enough_data"
    if difference.value + 2 * difference.se < 0:
        return "better"
    if difference.value - 2 * difference.se > 0:
        return "worse"
    return "no_clear_difference"


def _position(weight: float) -> float:
    """On a doubling scale, with 0 one step below the smallest weight of the grid."""
    return -3.0 if weight <= 0 else max(math.log2(weight), -3.0)


Blocks = dict[int, tuple[CurveBlock, ...]]


def _curves(train: Sample, confidence: FloatArray) -> Blocks:
    """One curve per group, fitted on the training observations with these confidences."""
    mine = confidence[train.row]
    return {
        int(g): isotonic.fit_blocks(mine[train.group == g], train.hit[train.group == g])
        for g in np.unique(train.group)
        if g >= 0
    }


def _errors(
    curves: Blocks, sample: Sample, confidence: FloatArray
) -> tuple[FloatArray, FloatArray]:
    """Each observation's squared error against its group's curve, and its weight: the mean over
    the groups of each group's mean. Observations in no group weigh nothing."""
    mine = confidence[sample.row]
    error = np.zeros(len(mine))
    weight = np.zeros(len(mine))
    present = [g for g in curves if (sample.group == g).any()]
    for g in present:
        at = sample.group == g
        error[at] = (isotonic.predict(curves[g], mine[at]) - sample.hit[at]) ** 2
        weight[at] = 1.0 / (len(present) * int(at.sum()))
    return error, weight


def _loss(curves: Blocks, sample: Sample, confidence: FloatArray) -> float:
    error, weight = _errors(curves, sample, confidence)
    return float((error * weight).sum())


def _confidences(
    sample: Sample, weights: Mapping[Guideline, float], settings: WaveSettings
) -> FloatArray:
    return rescorer(sample.rows, weights, settings).confidences()


class _Search:
    """The coordinate search on the training loss. The loss of a set of weights does not depend on
    the cost per change, so it is computed once for all."""

    def __init__(
        self, train: Sample, run: Mapping[Guideline, float], settings: WaveSettings
    ) -> None:
        self.train = train
        self.settings = settings
        self.run = {g: float(run.get(g, 1.0)) for g in train.rows.guidelines}
        present = train.rows.present[train.row].sum(axis=0)
        self.free = [
            g for g, n in zip(train.rows.guidelines, present.tolist(), strict=True)
            if n >= MIN_PRESENT
        ]  # fmt: skip
        self.cache: dict[tuple[float, ...], float] = {}
        base = self._start()
        self.base_loss = self._train_loss(tuple(self.run.values()), base.confidences())

    def _start(self) -> Rescorer:
        return rescorer(self.train.rows, self.run, self.settings)

    def _train_loss(self, key: tuple[float, ...], confidence: FloatArray) -> float:
        found = _loss(_curves(self.train, confidence), self.train, confidence)
        self.cache[key] = found
        return found

    def objective(self, weights: Mapping[Guideline, float], loss: float, strength: float) -> float:
        changed = sum(abs(_position(w) - _position(self.run[g])) for g, w in weights.items())
        return loss / max(self.base_loss, 1e-12) + strength * changed

    def best(self, strength: float) -> tuple[dict[Guideline, float], float]:
        """The weights and their training loss."""
        scorer = self._start()
        weights = dict(self.run)
        loss = self.base_loss
        current = self.objective(weights, loss, strength)
        for _ in range(MAX_PASSES):
            changed = False
            for g in self.free:
                best: tuple[float, float, float] | None = None  # objective, weight, loss
                for value in GRID:
                    if value == weights[g]:
                        continue
                    trial = weights | {g: value}
                    key = tuple(trial.values())
                    found = self.cache.get(key)
                    if found is None:
                        found = self._train_loss(key, scorer.trial(g, value))
                    score = self.objective(trial, found, strength)
                    if best is None or score < best[0]:
                        best = (score, value, found)
                if best is not None and best[0] < current - EPS:
                    current, weights[g], loss = best[0], best[1], best[2]
                    scorer.accept(g, best[1])
                    changed = True
            if not changed:
                break
        return weights, loss


def choose(
    train: Sample,
    validation: Sample,
    run_weights: Mapping[Guideline, float],
    settings: WaveSettings,
) -> Choice:
    """Search on the training observations, then take the best result on validation, and only if
    it beats the run's weights there by more than one standard error."""
    training = int((train.group >= 0).sum())
    validating = int((validation.group >= 0).sum())
    run = canonical(run_weights)

    def kept(status: TuningStatus, detail: str, found: list[Candidate]) -> Choice:
        return Choice(status, detail, run, None, found, training, validating)

    if training < MIN_TRAINING or validating < MIN_VALIDATION:
        return kept(
            "not_enough_data",
            f"Tuning needs {MIN_TRAINING} training and {MIN_VALIDATION} validation counts: "
            f"this run has {training} and {validating}.",
            [],
        )
    search = _Search(train, run_weights, settings)
    run_curves = _curves(train, _confidences(train, search.run, settings))
    run_validation = _confidences(validation, search.run, settings)
    run_error, weight = _errors(run_curves, validation, run_validation)

    candidates: list[Candidate] = []
    best: tuple[float, Candidate, Difference] | None = None
    for strength in STRENGTHS:
        weights, training_loss = search.best(strength)
        curves = _curves(train, _confidences(train, weights, settings))
        error, _ = _errors(curves, validation, _confidences(validation, weights, settings))
        loss = float((error * weight).sum())
        candidate = Candidate(
            strength=strength,
            weights=canonical(weights),
            training_loss=training_loss,
            validation_loss=loss,
        )
        candidates.append(candidate)
        if best is None or loss < best[0]:  # the stronger cost on a tie
            best = (
                loss,
                candidate,
                blocked_difference(error - run_error, weight, validation.month),
            )
    assert best is not None  # noqa: S101
    _, winner, difference = best
    if winner.weights == run or not difference.value < -difference.se:
        return kept(
            "kept",
            "No other weights beat the run's on the validation years by more than one standard "
            "error, so the run's weights stay.",
            candidates,
        )
    return Choice(
        "tuned",
        "These weights beat the run's on the validation years.",
        run,
        winner.weights,
        candidates,
        training,
        validating,
    )


def judge(choice: Choice, train: Sample, test: Sample, settings: WaveSettings) -> Judgement:
    """The chosen weights against the run's on the test years, both on curves fitted on training."""
    n = int((test.group >= 0).sum())
    if choice.weights_tuned is None:
        return Judgement(n)
    errors = []
    for weights in (choice.weights_run, choice.weights_tuned):
        curves = _curves(train, _confidences(train, weights, settings))
        errors.append(_errors(curves, test, _confidences(test, weights, settings)))
    (run_error, weight), (tuned_error, _) = errors
    difference = blocked_difference(tuned_error - run_error, weight, test.month)
    word = verdict(difference, n)
    if n == 0:
        return Judgement(n, verdict=word)
    measured = math.isfinite(difference.se)
    return Judgement(
        n,
        float((run_error * weight).sum()),
        float((tuned_error * weight).sum()),
        difference.value,
        difference.value - 2 * difference.se if measured else None,
        difference.value + 2 * difference.se if measured else None,
        word,
    )
