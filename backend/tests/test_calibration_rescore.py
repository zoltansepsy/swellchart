"""Rescoring agrees with the engine's own formula."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.calibration.rescore import (
    RescoreMismatch,
    ScoreRows,
    check_reproduces,
    rescorer,
)
from swellchart.domain import Guideline
from swellchart.settings import WaveSettings
from swellchart.waves.scoring import Penalty, combine
from swellchart.waves.search import softmax

unit = st.floats(0, 1)
breakdowns = st.dictionaries(st.sampled_from(list(Guideline)), unit, max_size=len(Guideline))
counts = st.tuples(breakdowns, st.floats(0, 0.5))
sets = st.lists(st.lists(counts, min_size=1, max_size=5), min_size=1, max_size=5)
weights = st.dictionaries(st.sampled_from(list(Guideline)), st.sampled_from([0, 0.25, 1, 4.0]))

Sets = list[list[tuple[dict[Guideline, float], float]]]
Weights = dict[Guideline, float]


def engine(data: Sets, chosen: Weights, waves: WaveSettings) -> list[float]:
    mine = waves.model_copy(update={"guideline_weights": chosen})
    out: list[float] = []
    for one in data:
        scores = [combine(b, {Penalty.RUNNING_FLAT: p} if p else {}, mine).value for b, p in one]
        out += softmax(scores, mine.confidence_temperature)
    return out


def rows_of(data: Sets, stored: list[float]) -> ScoreRows:
    flat = [(i, b, p) for i, one in enumerate(data) for b, p in one]
    guidelines = tuple(Guideline)
    values = np.array([[b.get(g, 0.0) for g in guidelines] for _, b, _ in flat])
    present = np.array([[g in b for g in guidelines] for _, b, _ in flat])
    set_of = np.array([i for i, _, _ in flat], dtype=np.int64)
    first = np.ones(len(flat), dtype=np.bool_)
    first[1:] = set_of[1:] != set_of[:-1]
    return ScoreRows(
        guidelines,
        values,
        present,
        np.array([p for _, _, p in flat]),
        np.array(stored),
        np.flatnonzero(first),
        set_of,
    )


@settings(max_examples=150, deadline=None)
@given(sets, weights, weights, st.sampled_from(list(Guideline)), st.sampled_from([0.0, 2.0]))
def test_equals_the_engine(
    data: Sets, run: Weights, other: Weights, changed: Guideline, prior: float
) -> None:
    waves = WaveSettings(guideline_weights=run, score_prior_weight=prior)
    rows = rows_of(data, engine(data, run, waves))
    check_reproduces(rows, waves)
    found = rescorer(rows, other, waves)
    assert found.confidences() == pytest.approx(engine(data, other, waves), abs=1e-6)
    wanted = engine(data, {**other, changed: 2.0}, waves)
    assert found.trial(changed, 2.0) == pytest.approx(wanted, abs=1e-6)
    found.accept(changed, 2.0)
    assert found.confidences() == pytest.approx(wanted, abs=1e-6)


def test_a_changed_value_does_not_reproduce() -> None:
    data: Sets = [[({Guideline.CHANNEL: 0.9}, 0.0), ({Guideline.CHANNEL: 0.1}, 0.0)]]
    waves = WaveSettings()
    stored = engine(data, {}, waves)
    check_reproduces(rows_of(data, stored), waves)
    with pytest.raises(RescoreMismatch, match="2 of 2"):
        check_reproduces(rows_of(data, [stored[0] - 0.01, stored[1] + 0.01]), waves)
