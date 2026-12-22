"""Acceptance: the true count of a synthetic wave ranks in the top 3 of the ranked set.

36 fixed runs (12 impulses, 12 zigzags, 12 flats, alternating direction) are cut part-way
through the pattern. A run passes when the true count is one of the first 3 of the pooled list
the search returns (the coarse and medium proposals together, as stored). The true points must
be among the pivots of a proposing level (coarse or medium) in every run.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol

import pytest

from swellchart.domain import Direction, Sensitivity, Timeframe
from swellchart.settings import WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.search import LevelInput, run_search, select_anchors
from swellchart.waves.synthetic import (
    FlatShape,
    ImpulseShape,
    SyntheticSpec,
    ZigzagShape,
    generate,
)
from tests.scenario_fakes import synthetic_levels

THRESHOLDS = {
    Sensitivity.COARSE: "5%",
    Sensitivity.MEDIUM: "3%",
    Sensitivity.FINE: "1%",
}


class _Timed(Protocol):
    @property
    def ts(self) -> datetime: ...
    @property
    def price(self) -> float: ...


TOLERANCE = timedelta(hours=4)
REQUIRED_RATE = 0.70

Run = tuple[str, object, Direction, int, int]


def _runs() -> list[Run]:
    runs: list[Run] = []
    for seed in range(12):
        direction = Direction.UP if seed % 2 == 0 else Direction.DOWN
        runs.append(("impulse", ImpulseShape(), direction, seed, 5 if seed < 6 else 3))
    for seed in range(100, 112):
        direction = Direction.UP if seed % 2 == 0 else Direction.DOWN
        runs.append(("zigzag", ZigzagShape(), direction, seed, 3))
    for seed in range(200, 212):
        direction = Direction.UP if seed % 2 == 0 else Direction.DOWN
        runs.append(("flat", FlatShape(), direction, seed, 3))
    return runs


def _near(a: _Timed, b: _Timed) -> bool:
    return abs(a.ts - b.ts) <= TOLERANCE and abs(a.price - b.price) <= 0.01


def _pivots_of(level: LevelInput) -> list[Pivot]:
    return list(level.pivots) + ([level.provisional] if level.provisional else [])


def _measure(run: Run) -> tuple[bool, int | None, float]:
    """(true points among a proposing level's pivots, rank in the pooled list, seconds)."""
    _, shape, direction, seed, cut_wave = run
    wave = generate(
        SyntheticSpec(
            shape=shape,  # type: ignore[arg-type]
            direction=direction,
            scale="linear",
            depth=3,
            bars=1200,
            timeframe=Timeframe.H4,
            ratio_noise=0.05,
            path_noise=0.1,
            seed=seed,
        )
    )
    truth = tuple(wave.points[: cut_wave + 1])
    inp = synthetic_levels(wave, THRESHOLDS, wave.points[cut_wave].ts)
    settings = WaveSettings()
    anchors = select_anchors(dict(inp.levels), settings.max_anchors_per_timeframe)
    started = time.perf_counter()
    out = run_search(inp, settings, None, anchors, clock=lambda: 0.0, deadline=1e9)
    seconds = time.perf_counter() - started

    present = any(
        all(any(_near(p, q) for q in _pivots_of(inp.levels[sens])) for p in truth)
        for sens in (Sensitivity.COARSE, Sensitivity.MEDIUM)
    )

    rank: int | None = None
    for i, candidate in enumerate(out.candidates, start=1):
        count = candidate.count
        if (
            count.pattern == wave.pattern
            and count.direction == direction
            and len(count.points) == len(truth)
            and all(_near(p, q) for p, q in zip(count.points, truth, strict=True))
        ):
            rank = i
            break
    return present, rank, seconds


@pytest.fixture(scope="module")
def measured() -> list[tuple[Run, bool, int | None, float]]:
    results = []
    for run in _runs():
        present, rank, seconds = _measure(run)
        results.append((run, present, rank, seconds))
    return results


def test_the_true_points_are_among_the_pivots_of_a_proposing_level(
    measured: list[tuple[Run, bool, int | None, float]],
) -> None:
    missing = [(r[0], r[3]) for r, present, _, _ in measured if not present]
    assert not missing, f"the truth is not among the pivots in {missing}"


def test_the_true_count_ranks_in_the_top_three(
    measured: list[tuple[Run, bool, int | None, float]],
) -> None:
    top3 = sum(1 for _, _, r, _ in measured if r is not None and r <= 3)
    total = sum(s for *_, s in measured)
    slowest = max(s for *_, s in measured)
    groups: dict[str, Callable[[Run], bool]] = {
        "impulse (cut at wave 5)": lambda r: r[0] == "impulse" and r[4] == 5,
        "impulse (cut at wave 3)": lambda r: r[0] == "impulse" and r[4] == 3,
        "zigzag": lambda r: r[0] == "zigzag",
        "flat": lambda r: r[0] == "flat",
    }
    per_pattern = {
        name: (
            sum(1 for r, _, rank, _ in measured if match(r) and rank is not None and rank <= 3),
            sum(1 for r, *_ in measured if match(r)),
        )
        for name, match in groups.items()
    }
    print(
        f"acceptance: top-3 {top3}/{len(measured)} {per_pattern}, "
        f"search {total:.1f}s total, {slowest:.2f}s max"
    )
    assert top3 / len(measured) >= REQUIRED_RATE, f"top-3 in {top3}/{len(measured)} runs"
