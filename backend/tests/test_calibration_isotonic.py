"""The isotonic curve and the pooling rule."""

from __future__ import annotations

import itertools
import random

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.calibration.isotonic import (
    MIN_BLOCK,
    curve_for,
    fit_blocks,
    fit_curves,
    lookup,
    predict,
    wilson,
)
from swellchart.calibration.model import CurveBlock, Observation
from swellchart.domain import CalibrationBasis, Timeframe
from tests.calibration_fakes import observation


def blocks_of(data: list[tuple[float, int, int]], min_block: int = 1) -> tuple[CurveBlock, ...]:
    """`data`: (confidence, n, hits)."""
    confidence = np.array([c for c, n, _ in data for _ in range(n)])
    hit = np.array([i < h for _, n, h in data for i in range(n)], dtype=np.bool_)
    return fit_blocks(confidence, hit, min_block)


def test_known_data_pools_the_violators() -> None:
    out = blocks_of([(0.1, 10, 1), (0.2, 10, 5), (0.3, 10, 3), (0.4, 10, 8)])
    assert [(b.low, b.high, b.n, b.hits) for b in out] == [
        (0.1, 0.1, 10, 1),
        (0.2, 0.3, 20, 8),
        (0.4, 0.4, 10, 8),
    ]
    assert [b.rate for b in out] == [0.1, 0.4, 0.8]


def test_equal_rates_and_exact_ties_merge() -> None:
    out = blocks_of([(0.1, 3, 1), (0.2, 6, 2)])
    assert [(b.n, b.hits) for b in out] == [(9, 3)]


def test_one_class_only_is_one_block() -> None:
    for hits in (0, 10):
        (block,) = blocks_of([(0.1, 5, hits // 2), (0.9, 5, hits // 2)])
        assert (block.n, block.hits, block.low, block.high) == (10, hits, 0.1, 0.9)
    assert fit_blocks(np.array([]), np.array([], dtype=np.bool_)) == ()


def test_small_blocks_join_the_nearer_neighbour() -> None:
    out = blocks_of([(0.1, 40, 4), (0.5, 5, 2), (0.9, 40, 36)], MIN_BLOCK)
    # 0.4 is nearer to 0.1 than to 0.9.
    assert [(b.n, b.hits) for b in out] == [(45, 6), (40, 36)]


def test_recovers_a_monotone_curve() -> None:
    rng = np.random.default_rng(7)
    confidence = rng.uniform(0, 1, 5000)
    hit = rng.uniform(0, 1, 5000) < 0.2 + 0.6 * confidence
    blocks = fit_blocks(confidence, hit, 200)
    grid = np.linspace(0.1, 0.9, 50)
    assert np.mean(np.abs(predict(blocks, grid) - (0.2 + 0.6 * grid))) < 0.05


def test_lookup_boundaries_and_range() -> None:
    low, high = blocks_of([(0.25, 10, 2), (0.75, 10, 8)])
    blocks = [low, high]
    assert lookup(blocks, 0.25) == low
    assert lookup(blocks, 0.49) == low
    assert lookup(blocks, 0.5) == high  # the midpoint belongs to the upper block
    assert lookup(blocks, 0.75) == high
    assert lookup(blocks, 0.24) is None
    assert lookup(blocks, 0.76) is None
    assert lookup([], 0.5) is None
    assert predict(blocks, np.array([0.0, 1.0])).tolist() == [0.2, 0.8]


def test_wilson() -> None:
    low, high = wilson(5, 10)
    assert low == pytest.approx(0.2366, abs=1e-4)
    assert high == pytest.approx(0.7634, abs=1e-4)
    assert wilson(0, 10)[0] == 0.0
    assert wilson(10, 10)[1] == pytest.approx(1.0)


def sample(tf: Timeframe, n: int) -> list[Observation]:
    return [observation(0.2 + 0.6 * i / n, i % 2 == 0, tf=tf) for i in range(n)]


def test_pooling_rule() -> None:
    replayed = [Timeframe.H1, Timeframe.H4, Timeframe.D1]
    data = sample(Timeframe.H1, 100) + sample(Timeframe.H4, 99)
    curves = fit_curves(data, CalibrationBasis.COUNTS, replayed)
    own, pooled = curves
    assert (own.pooled, own.covers, own.n) == (False, [Timeframe.H1], 100)
    assert pooled.pooled
    assert pooled.covers == [Timeframe.H4, Timeframe.D1]
    # Only the timeframes that gave the pooled curve data; it still covers the one that gave none.
    assert pooled.timeframes == [Timeframe.H1, Timeframe.H4]
    assert pooled.samples == {Timeframe.H1: 100, Timeframe.H4: 99}
    assert pooled.n == 199
    assert curve_for(curves, CalibrationBasis.COUNTS, Timeframe.H1) == own
    assert curve_for(curves, CalibrationBasis.COUNTS, Timeframe.D1) == pooled
    assert curve_for(curves, CalibrationBasis.COUNTS, Timeframe.W1) is None
    assert curve_for(curves, CalibrationBasis.PLANS, Timeframe.H1) is None


def test_too_few_in_all_gives_no_curve() -> None:
    data = sample(Timeframe.H1, 50) + sample(Timeframe.H4, 49)
    assert fit_curves(data, CalibrationBasis.PLANS, [Timeframe.H1, Timeframe.H4]) == []


rows = st.lists(
    st.tuples(st.sampled_from([0.1, 0.2, 0.25, 0.5, 0.7, 0.9]), st.booleans()),
    min_size=1,
    max_size=150,
)


@settings(max_examples=100, deadline=None)
@given(rows, st.integers(1, 40), st.randoms())
def test_properties(data: list[tuple[float, bool]], min_block: int, rng: random.Random) -> None:
    def fit(found: list[tuple[float, bool]]) -> tuple[CurveBlock, ...]:
        return fit_blocks(
            np.array([c for c, _ in found]),
            np.array([h for _, h in found], dtype=np.bool_),
            min_block,
        )

    blocks = fit(data)
    assert all(a.rate < b.rate for a, b in itertools.pairwise(blocks))
    assert sum(b.n for b in blocks) == len(data)
    assert sum(b.hits for b in blocks) == sum(h for _, h in data)
    assert len(blocks) == 1 or all(b.n >= min_block for b in blocks)
    shuffled = list(data)
    rng.shuffle(shuffled)
    assert fit(shuffled) == blocks
    for c, _ in data:
        found = lookup(blocks, c)
        assert found is not None
        assert predict(blocks, np.array([c]))[0] == min(0.99, max(0.01, found.rate))
