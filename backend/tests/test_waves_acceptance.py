"""Acceptance: the true count of a synthetic wave ranks in the top 3 of the ranked set.

36 fixed v1 runs (12 impulses, 12 zigzags, 12 flats, alternating direction) and 36 fixed v2
runs (6 each of leading diagonals, ending diagonals, triangles, double zigzags, double threes and
impulses with a triangle wave 4) are cut part-way through the pattern. A run passes when the true
count is one of the first 3 of the pooled list the search returns (the coarse and medium
proposals together, as stored). For the v1 runs the true points must be among the pivots of a
proposing level (coarse or medium); a triangle's or a combination's end may be a finer pivot.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Protocol

import pytest

from swellchart.domain import Direction, Pattern, Sensitivity, Timeframe
from swellchart.settings import WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.search import LevelInput, Partial, _Walk, run_search, select_anchors
from swellchart.waves.synthetic import (
    ChildPolicy,
    CombinationShape,
    DiagonalShape,
    FlatShape,
    ImpulseShape,
    Shape,
    SyntheticSpec,
    TriangleShape,
    ZigzagShape,
    default_child,
    generate,
)
from tests.scenario_fakes import synthetic_levels
from tests.wave_fakes import flat_in_y, triangle_in_four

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
BAR = timedelta(hours=4)
REQUIRED_RATE = 0.70
# The v1 groups must not lose to the v2 grammar: floors per group and 30 of 36 pooled.
V1_FLOOR = {"impulse@5": 6, "impulse@3": 0, "zigzag": 12, "flat": 12}
V1_POOLED = 30
V2_REQUIRED_RATE = 0.70
V2_GROUP_FLOOR = 0.5  # each v2 group: at least half of its runs

# (group, shape, direction, seed, cut wave, child policy, bars after the cut). The corrective
# patterns end in a small leg: a double combination is read once the tail has confirmed its end.
Run = tuple[str, Shape, Direction, int, int, ChildPolicy, int]


def _runs() -> list[Run]:
    runs: list[Run] = []
    for seed in range(12):
        direction = Direction.UP if seed % 2 == 0 else Direction.DOWN
        cut = 5 if seed < 6 else 3
        runs.append((f"impulse@{cut}", ImpulseShape(), direction, seed, cut, default_child, 0))
    for seed in range(100, 112):
        direction = Direction.UP if seed % 2 == 0 else Direction.DOWN
        runs.append(("zigzag", ZigzagShape(), direction, seed, 3, default_child, 0))
    for seed in range(200, 212):
        direction = Direction.UP if seed % 2 == 0 else Direction.DOWN
        runs.append(("flat", FlatShape(), direction, seed, 3, default_child, 0))
    return runs


def _runs_v2() -> list[Run]:
    shapes: list[tuple[str, Shape, int, ChildPolicy, int]] = [
        ("leading diagonal", DiagonalShape(kind="leading"), 5, default_child, 0),
        (
            "ending diagonal",
            DiagonalShape(kind="ending", subwaves="3-3-3-3-3"),
            5,
            default_child,
            0,
        ),
        ("triangle", TriangleShape(), 4, default_child, 0),
        ("double zigzag", CombinationShape(kind="double_zigzag", x=0.85), 3, default_child, 20),
        (
            "double three",
            CombinationShape(kind="double_three", x=0.85, y=1.0),
            3,
            flat_in_y,
            20,
        ),
        ("impulse, triangle wave 4", ImpulseShape(w4=0.236), 5, triangle_in_four, 0),
    ]
    runs: list[Run] = []
    for g, (name, shape, cut, child, after) in enumerate(shapes):
        for i in range(6):
            seed = 300 + 10 * g + i
            direction = Direction.UP if seed % 2 == 0 else Direction.DOWN
            runs.append((name, shape, direction, seed, cut, child, after))
    return runs


def _near(a: _Timed, b: _Timed) -> bool:
    return abs(a.ts - b.ts) <= TOLERANCE and abs(a.price - b.price) <= 0.01


def _pivots_of(level: LevelInput) -> list[Pivot]:
    return list(level.pivots) + ([level.provisional] if level.provisional else [])


def _measure(run: Run) -> tuple[bool, int | None, float]:
    """(true points among a proposing level's pivots, rank in the pooled list, seconds)."""
    _, shape, direction, seed, cut_wave, child, after = run
    wave = generate(
        SyntheticSpec(
            shape=shape,
            child=child,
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
    inp = synthetic_levels(wave, THRESHOLDS, wave.points[cut_wave].ts + after * BAR)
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


Measured = list[tuple[Run, bool, int | None, float]]


@pytest.fixture(scope="module")
def measured() -> Measured:
    results = []
    for run in _runs():
        present, rank, seconds = _measure(run)
        results.append((run, present, rank, seconds))
    return results


@pytest.fixture(scope="module")
def measured_v2() -> Measured:
    results = []
    for run in _runs_v2():
        present, rank, seconds = _measure(run)
        results.append((run, present, rank, seconds))
    return results


def _by_group(results: Measured) -> dict[str, tuple[int, int]]:
    groups: dict[str, list[bool]] = {}
    for run, _, rank, _ in results:
        groups.setdefault(run[0], []).append(rank is not None and rank <= 3)
    return {name: (sum(hits), len(hits)) for name, hits in groups.items()}


def _report(label: str, results: Measured) -> None:
    total = sum(s for *_, s in results)
    slowest = max(s for *_, s in results)
    top3 = sum(hit for hit, _ in _by_group(results).values())
    print(
        f"acceptance {label}: top-3 {top3}/{len(results)} {_by_group(results)}, "
        f"search {total:.1f}s total, {total / len(results):.2f}s mean, {slowest:.2f}s max"
    )


def test_the_true_points_are_among_the_pivots_of_a_proposing_level(measured: Measured) -> None:
    missing = [(r[0], r[3]) for r, present, _, _ in measured if not present]
    assert not missing, f"the truth is not among the pivots in {missing}"


def test_the_true_count_ranks_in_the_top_three(measured: Measured) -> None:
    _report("v1 (v2 grammar on)", measured)
    top3 = sum(1 for _, _, r, _ in measured if r is not None and r <= 3)
    assert top3 >= V1_POOLED, f"top-3 in {top3}/{len(measured)} runs"
    for name, (hit, _) in _by_group(measured).items():
        assert hit >= V1_FLOOR[name], f"{name}: top-3 in {hit} runs, floor {V1_FLOOR[name]}"


def test_the_new_patterns_rank_in_the_top_three(measured_v2: Measured) -> None:
    _report("v2", measured_v2)
    top3 = sum(1 for _, _, r, _ in measured_v2 if r is not None and r <= 3)
    assert top3 / len(measured_v2) >= V2_REQUIRED_RATE, f"top-3 in {top3}/{len(measured_v2)} runs"
    for name, (hit, n) in _by_group(measured_v2).items():
        assert hit / n >= V2_GROUP_FLOOR, f"{name}: top-3 in {hit}/{n} runs"


def _work(run: Run, settings: WaveSettings) -> int:
    """How many counts the walk validated (`_Walk.partial` calls) for one run."""
    _, shape, direction, seed, cut_wave, child, after = run
    wave = generate(
        SyntheticSpec(
            shape=shape,
            child=child,
            direction=direction,
            depth=3,
            bars=1200,
            timeframe=Timeframe.H4,
            ratio_noise=0.05,
            path_noise=0.1,
            seed=seed,
        )
    )
    inp = synthetic_levels(wave, THRESHOLDS, wave.points[cut_wave].ts + after * BAR)
    anchors = select_anchors(dict(inp.levels), settings.max_anchors_per_timeframe)
    calls = 0
    original = _Walk.partial

    def counting(
        self: _Walk,
        pattern: Pattern,
        direction: Direction,
        points: tuple[Pivot, ...],
        extreme: Pivot | None,
        complete: bool,
        closed_by: Pivot | None,
    ) -> Partial | None:
        nonlocal calls
        calls += 1
        return original(self, pattern, direction, points, extreme, complete, closed_by)

    _Walk.partial = counting  # type: ignore[method-assign]
    try:
        run_search(inp, settings, None, anchors, clock=lambda: 0.0, deadline=1e9)
    finally:
        _Walk.partial = original  # type: ignore[method-assign]
    return calls


def test_the_v2_grammar_costs_at_most_two_and_a_half_times_the_v1_work() -> None:
    v1 = WaveSettings(diagonals=False, triangles=False, combinations=False)
    v2 = WaveSettings()
    firsts: dict[str, Run] = {}
    for run in _runs():
        firsts.setdefault(run[0], run)
    base = sum(_work(run, v1) for run in firsts.values())
    more = sum(_work(run, v2) for run in firsts.values())
    print(f"search work: v1 {base} counts validated, v2 {more} ({more / base:.2f}x)")
    assert more <= 2.5 * base
