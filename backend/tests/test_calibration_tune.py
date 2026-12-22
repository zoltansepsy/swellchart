"""The weight search: finds what is there, keeps the run's weights when nothing is."""

from __future__ import annotations

import math

import numpy as np
import pytest

from swellchart.calibration import tune
from swellchart.calibration.model import Tuning
from swellchart.calibration.report import build_fit_report
from swellchart.domain import Guideline
from tests.calibration_fakes import PLANTED, SyntheticRun, synthetic_run


def tuned(run: SyntheticRun) -> Tuning:
    found = build_fit_report(run.inputs, run.features, tune_weights=True, earlier_fits=0).tuning
    assert found is not None
    return found


def test_finds_the_planted_guideline_and_it_holds_on_the_test_years() -> None:
    found = tuned(synthetic_run(signal=True))
    assert found.status == "tuned"
    assert found.weights_tuned is not None
    assert found.weights_tuned[PLANTED] > 1
    assert found.verdict == "better"
    assert found.difference is not None
    assert found.high is not None
    assert found.high < 0
    assert found.test_brier_tuned < found.test_brier_run  # type: ignore[operator]
    assert [c.strength for c in found.candidates] == list(tune.STRENGTHS)


def test_noise_keeps_the_runs_weights() -> None:
    found = tuned(synthetic_run(signal=False))
    assert (found.status, found.weights_tuned, found.verdict) == ("kept", None, None)
    assert found.test > 0


def test_the_same_data_gives_the_same_result() -> None:
    assert tuned(synthetic_run(seed=4)) == tuned(synthetic_run(seed=4))


def test_too_little_data_is_said_with_the_counts() -> None:
    found = tuned(synthetic_run(sets_per_year=20))
    assert (found.status, found.candidates) == ("not_enough_data", [])
    assert (found.training, found.validation) == (500, 200)
    assert "500 and 200" in found.detail


def test_a_guideline_in_few_training_counts_keeps_its_weight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tune, "MIN_PRESENT", 100_000)
    found = tuned(synthetic_run())
    assert found.status == "kept"
    assert all(c.weights == {} for c in found.candidates)


def test_weights_of_one_are_left_out() -> None:
    assert tune.canonical({Guideline.CHANNEL: 1.0, Guideline.VOLUME: 0.0}) == {Guideline.VOLUME: 0}


def test_blocked_difference_by_hand() -> None:
    diff = np.array([-1.0, -1.0, 0.5, 0.5])
    weight = np.full(4, 0.25)
    month = np.array([1, 1, 2, 2])
    found = tune.blocked_difference(diff, weight, month)
    # Month sums -0.5 and 0.25, each of weight 0.5, around a total of -0.25.
    assert (found.value, found.months) == (-0.25, 2)
    assert found.se == pytest.approx(math.sqrt(2 * (0.375**2 + 0.375**2)))
    assert tune.blocked_difference(diff[:2], weight[:2], month[:2]).se == math.inf
