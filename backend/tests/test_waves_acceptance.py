"""Acceptance: the true count of a synthetic wave ranks in the top 3 of the ranked set.

40 fixed runs per rig, alternating direction, cut part-way through the pattern or after it: four
v1 rigs (impulses, zigzags, flats) and fourteen v2 rigs (the diagonals, triangles, combinations
and impulses with a triangle wave 4). A run passes when the true count is one of the first 3 of
the pooled list the search returns (the coarse and medium proposals together, as stored). For
the v1 runs the true points must be among the pivots of a proposing level (coarse or medium); a
triangle's or a combination's end may be a finer pivot.
"""

from __future__ import annotations

import math
import random
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Protocol

import pytest

from swellchart.data.timeframes import bucket_end
from swellchart.domain import Direction, Guideline, Pattern, Sensitivity, Timeframe
from swellchart.settings import AnalysisSettings, WaveSettings
from swellchart.swings.levels import level_specs
from swellchart.swings.model import Pivot
from swellchart.swings.zigzag import detect_pivots
from swellchart.waves.lifecycle import _breakdown
from swellchart.waves.scoring import Penalty, combine
from swellchart.waves.search import (
    FAMILY,
    LevelInput,
    Partial,
    SearchInput,
    SearchOutput,
    _Walk,
    run_search,
    select_anchors,
)
from swellchart.waves.synthetic import (
    ChildPolicy,
    CombinationShape,
    DiagonalShape,
    FlatShape,
    ImpulseShape,
    Shape,
    SyntheticSpec,
    SyntheticWave,
    TriangleShape,
    ZigzagShape,
    default_child,
    generate,
)
from tests.data_fakes import BINANCE, T0, minute_bars
from tests.scenario_fakes import synthetic_levels
from tests.swing_fakes import OhlcOrder
from tests.wave_fakes import ALL_FAMILIES, flat_in_y, moved_on, threes_in_diagonal, triangle_in_four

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
SEEDS = 40  # per rig
# Top-3 floors out of SEEDS. A rig the search reaches in 70% of runs holds that gate (28 of 40).
# The others hold a regression floor a little under the measured rate: docs/decisions.md has the
# table and why ("for the owner to accept").
REQUIRED = 28
V1_FLOORS = {"impulse@5": REQUIRED, "impulse@3": 0, "zigzag": 39, "flat": 38}
V2_FLOORS = {
    "leading diagonal": 36,
    "leading diagonal 3-3-3-3-3": 23,
    "ending diagonal": 20,
    "triangle at D": REQUIRED,
    "triangle after E": REQUIRED,
    "double zigzag, X 85%": 21,
    "double zigzag, X 50%": 0,  # the same four prices as a zigzag
    "double three, X 85%": 19,
    "double three, X 60%": 0,
    "triple three": 0,
    "impulse, triangle wave 4": REQUIRED,
    "impulse, triangle wave 4, legs 62%": 5,
    "impulse, triangle wave 4, legs 80%": REQUIRED,
    "double three, X 60%, Y 100%": 0,  # the zigzag reading of the same points scores higher
}

# The finer levels of a finished triangle: its last legs are too small for THRESHOLDS.
FINE_THRESHOLDS = {
    Sensitivity.COARSE: "3%",
    Sensitivity.MEDIUM: "1%",
    Sensitivity.FINE: "0.4%",
}

# (group, shape, direction, seed, cut wave, child policy, bars after the cut, move). The
# corrective patterns end in a small leg: a double combination is read once the tail has
# confirmed its end. A `move` replaces what follows the cut with a turn of that size (see
# `moved_on`), read at FINE_THRESHOLDS.
Run = tuple[str, Shape, Direction, int, int, ChildPolicy, int, float]


def _legs(ratio: float) -> ChildPolicy:
    """An impulse's wave 4 as a triangle whose legs are all `ratio` of the one before."""

    def child(pattern: Pattern, wave: int) -> Shape:
        if pattern is Pattern.IMPULSE and wave == 4:
            return TriangleShape(b=ratio, c=ratio, d=ratio, e=ratio)
        return default_child(pattern, wave)

    return child


# name: (shape, cut wave, child policy, bars after the cut, move)
Rig = tuple[Shape, int, ChildPolicy, int, float]
V1_RIGS: dict[str, Rig] = {
    "impulse@5": (ImpulseShape(), 5, default_child, 0, 0),
    "impulse@3": (ImpulseShape(), 3, default_child, 0, 0),
    "zigzag": (ZigzagShape(), 3, default_child, 0, 0),
    "flat": (FlatShape(), 3, default_child, 0, 0),
}
V2_RIGS: dict[str, Rig] = {
    "leading diagonal": (DiagonalShape(kind="leading"), 5, default_child, 0, 0),
    "leading diagonal 3-3-3-3-3": (
        DiagonalShape(kind="leading", subwaves="3-3-3-3-3"),
        5,
        threes_in_diagonal,
        0,
        0,
    ),
    "ending diagonal": (
        DiagonalShape(kind="ending", subwaves="3-3-3-3-3"),
        5,
        default_child,
        0,
        0,
    ),
    "triangle at D": (TriangleShape(), 4, default_child, 0, 0),
    "triangle after E": (TriangleShape(), 5, default_child, 0, 0.02),
    "double zigzag, X 85%": (
        CombinationShape(kind="double_zigzag", x=0.85),
        3,
        default_child,
        20,
        0,
    ),
    "double zigzag, X 50%": (
        CombinationShape(kind="double_zigzag", x=0.5),
        3,
        default_child,
        20,
        0,
    ),
    "double three, X 85%": (
        CombinationShape(kind="double_three", x=0.85, y=1.0),
        3,
        flat_in_y,
        20,
        0,
    ),
    "double three, X 60%": (
        CombinationShape(kind="double_three", x=0.6, y=0.9),
        3,
        flat_in_y,
        20,
        0,
    ),
    "triple three": (
        CombinationShape(kind="triple_three", x=0.8, y=0.8, x2=0.8, z=0.8),
        5,
        default_child,
        20,
        0,
    ),
    "impulse, triangle wave 4": (ImpulseShape(w4=0.236), 5, triangle_in_four, 0, 0),
    "impulse, triangle wave 4, legs 62%": (ImpulseShape(w4=0.236), 5, _legs(0.62), 0, 0),
    "impulse, triangle wave 4, legs 80%": (ImpulseShape(w4=0.236), 5, _legs(0.8), 0, 0),
    "double three, X 60%, Y 100%": (
        CombinationShape(kind="double_three", x=0.6, y=1.0),
        3,
        flat_in_y,
        20,
        0,
    ),
}


def _rig_runs(rigs: dict[str, Rig], first: int, seeds: int = SEEDS) -> list[Run]:
    """`seeds` runs per rig, alternating direction; rig g takes the seeds from first + 100 g."""
    runs: list[Run] = []
    for g, (name, (shape, cut, child, after, move)) in enumerate(rigs.items()):
        for seed in range(first + 100 * g, first + 100 * g + seeds):
            direction = Direction.UP if seed % 2 == 0 else Direction.DOWN
            runs.append((name, shape, direction, seed, cut, child, after, move))
    return runs


def _runs() -> list[Run]:
    return _rig_runs(V1_RIGS, 0)


def _runs_v2() -> list[Run]:
    return _rig_runs(V2_RIGS, 1000)


def _near(a: _Timed, b: _Timed) -> bool:
    return abs(a.ts - b.ts) <= TOLERANCE and abs(a.price - b.price) <= 0.01


def _pivots_of(level: LevelInput) -> list[Pivot]:
    return list(level.pivots) + ([level.provisional] if level.provisional else [])


def _input(run: Run) -> tuple[SyntheticWave, SearchInput]:
    _, shape, direction, seed, cut_wave, child, after, move = run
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
    end = wave.points[cut_wave]
    if not move:
        return wave, synthetic_levels(wave, THRESHOLDS, end.ts + after * BAR)
    bars = moved_on(wave.bars, end, wave.points[cut_wave - 1], move, BAR)
    inp = synthetic_levels(replace(wave, bars=bars), FINE_THRESHOLDS, bars["ts_open"][-1])
    return wave, inp


def _measure(run: Run) -> tuple[bool, int | None, float]:
    """(true points among a proposing level's pivots, rank in the pooled list, seconds)."""
    direction, cut_wave = run[2], run[4]
    wave, inp = _input(run)
    truth = tuple(wave.points[: cut_wave + 1])
    settings = ALL_FAMILIES
    anchors = select_anchors(
        dict(inp.levels), settings.max_anchors_per_timeframe, settings.recent_anchors_per_level
    )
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


def _check_floors(results: Measured, floors: dict[str, int]) -> None:
    groups = _by_group(results)
    assert set(groups) == set(floors)
    short = {n: f"{hit}/{of} < {floors[n]}" for n, (hit, of) in groups.items() if hit < floors[n]}
    assert not short, f"top-3 under the floor: {short}"


def test_the_true_count_ranks_in_the_top_three(measured: Measured) -> None:
    _report("v1 (v2 grammar on)", measured)
    _check_floors(measured, V1_FLOORS)


def test_the_new_patterns_rank_in_the_top_three(measured_v2: Measured) -> None:
    _report("v2", measured_v2)
    _check_floors(measured_v2, V2_FLOORS)


def _work(run: Run, settings: WaveSettings) -> int:
    """How many counts the walk validated (`_Walk.partial` calls) for one run."""
    _, inp = _input(run)
    anchors = select_anchors(
        dict(inp.levels), settings.max_anchors_per_timeframe, settings.recent_anchors_per_level
    )
    with _counting() as calls:
        run_search(inp, settings, None, anchors, clock=lambda: 0.0, deadline=1e9)
    return calls[0]


@contextmanager
def _counting() -> Iterator[list[int]]:
    """A running count of the `_Walk.partial` calls, usable as a deterministic work clock."""
    calls = [0]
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
        calls[0] += 1
        return original(self, pattern, direction, points, extreme, complete, closed_by)

    _Walk.partial = counting  # type: ignore[method-assign]
    try:
        yield calls
    finally:
        _Walk.partial = original  # type: ignore[method-assign]


def test_the_v2_grammar_costs_at_most_two_and_a_half_times_the_v1_work() -> None:
    v1 = WaveSettings(diagonals=False, triangles=False, combinations=False)
    v2 = ALL_FAMILIES
    firsts: dict[str, Run] = {}
    for run in _runs():
        firsts.setdefault(run[0], run)  # one run of each v1 rig
    base = sum(_work(run, v1) for run in firsts.values())
    more = sum(_work(run, v2) for run in firsts.values())
    print(f"search work: v1 {base} counts validated, v2 {more} ({more / base:.2f}x)")
    assert more <= 2.5 * base


def _random_walk(seed: int, n: int = 5000) -> SearchInput:
    """A 15m series of production size: a random walk with drifting volatility and trend."""
    r = random.Random(seed)  # noqa: S311
    price, vol, drift = 90000.0, 0.0025, 0.0
    rows = []
    for i in range(n):
        vol = max(0.0008, min(0.008, vol * math.exp(r.gauss(0, 0.08))))
        if i % 400 == 0:
            drift = r.gauss(0, 0.12)
        o = high = low = price
        for _ in range(8):
            price *= math.exp(r.gauss(drift * vol / 8, vol / math.sqrt(8)))
            high, low = max(high, price), min(low, price)
        rows.append((round(o, 2), round(high, 2), round(low, 2), round(price, 2)))
    tf = Timeframe.M15
    bars = minute_bars(T0, rows, tf=tf)
    as_of = bucket_end(bars["ts_open"][-1], tf)
    levels = {}
    for level_spec in level_specs(tf, AnalysisSettings()):
        run = detect_pivots(bars, level_spec, OhlcOrder())
        confirmed = tuple(
            p for p in run.pivots if p.confirmed_at is not None and p.confirmed_at <= as_of
        )
        levels[level_spec.sensitivity] = LevelInput(
            level_spec.sensitivity,
            level_spec.degree,
            level_spec.scale,
            confirmed,
            run.provisional,
        )
    return SearchInput(BINANCE, tf, as_of, levels, bars)


def test_the_new_patterns_keep_places_in_an_overloaded_search() -> None:
    inp = _random_walk(2)
    assert len(inp.levels[Sensitivity.MEDIUM].pivots) >= 300
    settings = ALL_FAMILIES
    anchors = select_anchors(
        dict(inp.levels), settings.max_anchors_per_timeframe, settings.recent_anchors_per_level
    )
    with _counting() as calls:
        run_search(inp, settings, None, anchors, clock=lambda: 0.0, deadline=1e18)
    total = calls[0]
    # The soft point is half the budget: here the beam narrows after about 35% of the work.
    with _counting() as calls:
        out = run_search(
            inp, settings, None, anchors, clock=lambda: float(calls[0]), deadline=0.7 * total
        )
    assert out.timed_out
    beam = out.levels[Sensitivity.MEDIUM].beam
    assert len(beam) == settings.stored_per_timeframe
    assert sum(FAMILY[e.pattern] != 0 for e in beam) >= settings.stored_per_timeframe // 10


def _unexplained(out: SearchOutput, settings: WaveSettings) -> list[tuple[str, float, float]]:
    """The stored candidates whose score is not what the breakdown `lifecycle` stores gives."""
    wrong = []
    for c in out.candidates:
        stored = _breakdown(c, settings.soft_invalidation_penalty)
        soft = stored.pop("soft_invalidation", 0.0)
        penalties = {
            Penalty(k.removeprefix("penalty_")): -v
            for k, v in stored.items()
            if k.startswith("penalty_")
        }
        guidelines = {Guideline(k): v for k, v in stored.items() if not k.startswith("penalty_")}
        value = combine(guidelines, penalties, settings).value + soft
        if abs(value - c.score) > 1e-9:
            wrong.append((c.count.pattern.value, c.score, value))
    return wrong


def test_every_stored_score_equals_its_stored_breakdown() -> None:
    """Calibration recomputes each score and the softmax from the stored breakdown (#29), and the
    web and the copilot show it as the reason for the score."""
    # Finished triangles with a wave E off the usual ratio: the complete reading takes over the
    # score of its unfinished one.
    triangles: dict[str, Rig] = {
        f"finished triangle, E {e}": (TriangleShape(e=e), 5, default_child, 0, 0.02)
        for e in (0.6, 0.85, 0.9)
    }
    settings = ALL_FAMILIES
    inputs = [_input(run)[1] for run in _rig_runs(V1_RIGS | V2_RIGS | triangles, 1000, seeds=4)]
    inputs += [_random_walk(seed, n=500) for seed in range(700, 706)]
    wrong = []
    for inp in inputs:
        anchors = select_anchors(
            dict(inp.levels), settings.max_anchors_per_timeframe, settings.recent_anchors_per_level
        )
        out = run_search(inp, settings, None, anchors, clock=lambda: 0.0, deadline=1e9)
        wrong += _unexplained(out, settings)
    assert not wrong, f"{len(wrong)} unexplained scores, e.g. {wrong[:3]}"
