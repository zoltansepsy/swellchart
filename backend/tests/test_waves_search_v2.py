"""The v2 patterns in the search: seeds, corrective closes, twins, thrust and recovery."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

import pytest

from swellchart.domain import Direction, Pattern, Sensitivity, Timeframe
from swellchart.settings import WaveSettings
from swellchart.waves.position import target_zones
from swellchart.waves.search import (
    FAMILY,
    PATTERN_ORDER,
    Candidate,
    Partial,
    SearchOutput,
    merge_duplicates,
    run_search,
    select_anchors,
)
from swellchart.waves.synthetic import (
    CombinationShape,
    DiagonalShape,
    ImpulseShape,
    Shape,
    SyntheticSpec,
    SyntheticWave,
    TriangleShape,
    ZigzagShape,
    generate,
)
from tests.scenario_fakes import INSTRUMENT, synthetic_levels
from tests.test_waves_search import COARSE, STEP, candidates_for, search
from tests.wave_fakes import triangle_in_four

THRESHOLDS = {Sensitivity.COARSE: "5%", Sensitivity.MEDIUM: "3%", Sensitivity.FINE: "1%"}


def test_every_pattern_has_an_order_and_a_family() -> None:
    assert set(PATTERN_ORDER) == set(Pattern)
    assert set(FAMILY) == set(Pattern)


def _run(
    shape: Shape,
    direction: Direction,
    cut: int,
    child: object = None,
    settings: WaveSettings | None = None,
    after: int = 0,
) -> tuple[SearchOutput, SyntheticWave]:
    kwargs: dict[str, object] = {"child": child} if child is not None else {}
    wave = generate(
        SyntheticSpec(
            shape=shape,
            direction=direction,
            depth=3,
            bars=1200,
            timeframe=Timeframe.H4,
            ratio_noise=0.0,
            path_noise=0.0,
            seed=0,
            **kwargs,  # type: ignore[arg-type]
        )
    )
    inp = synthetic_levels(wave, THRESHOLDS, wave.points[cut].ts + after * STEP)
    s = settings or WaveSettings()
    anchors = select_anchors(dict(inp.levels), s.max_anchors_per_timeframe)
    out = run_search(inp, s, None, anchors, clock=lambda: 0.0, deadline=1e9)
    return out, wave


def _rank(out: SearchOutput, wave: SyntheticWave, direction: Direction, n: int) -> Candidate | None:
    truth = wave.points[: n + 1]
    for c in out.candidates[:3]:
        pts = c.count.points
        if (
            c.count.pattern == wave.pattern
            and c.count.direction == direction
            and len(pts) == len(truth)
            and all(
                abs(p.ts - q.ts) <= timedelta(hours=4) and abs(p.price - q.price) <= 0.01
                for p, q in zip(pts, truth, strict=True)
            )
        ):
            return c
    return None


@pytest.mark.parametrize("direction", [Direction.UP, Direction.DOWN])
@pytest.mark.parametrize(
    ("name", "shape", "cut"),
    [
        ("leading", DiagonalShape(kind="leading"), 5),
        ("ending", DiagonalShape(kind="ending", subwaves="3-3-3-3-3"), 5),
        ("triangle", TriangleShape(), 4),
        ("double_zigzag", CombinationShape(kind="double_zigzag", x=0.85), 3),
        ("double_three", CombinationShape(kind="double_three", x=0.85, y=1.0), 3),
    ],
)
def test_each_new_pattern_is_recovered(
    name: str, shape: Shape, cut: int, direction: Direction
) -> None:
    # The corrective patterns end in a small leg: read them once the tail has confirmed the end.
    out, wave = _run(shape, direction, cut, after=20 if cut == 3 else 0)
    assert _rank(out, wave, direction, cut) is not None, name


def _basis(c: Candidate) -> list[str]:
    zones = c.targets or target_zones(c.count, WaveSettings(), thrust=c.thrust)
    return [b for z in zones for b in z.basis]


def test_the_impulse_with_a_triangle_in_four_carries_the_thrust() -> None:
    out, wave = _run(ImpulseShape(w4=0.236), Direction.UP, 5, child=triangle_in_four)
    c = _rank(out, wave, Direction.UP, 5)
    assert c is not None
    assert c.thrust is not None
    assert "5 = 1 × widest of 4" in _basis(c)
    zone = next(
        z
        for z in c.targets or target_zones(c.count, WaveSettings(), thrust=c.thrust)
        if "5 = 1 × widest of 4" in z.basis
    )
    assert zone.low == pytest.approx(c.thrust.projection(), abs=1e-9)


def test_a_diagonal_projects_wave_five_from_wave_three() -> None:
    out, wave = _run(DiagonalShape(kind="leading"), Direction.UP, 5)
    c = _rank(out, wave, Direction.UP, 5)
    assert c is not None
    assert any(b in ("5 = 0.618 × 3", "5 = 0.786 × 3") for b in _basis(c))


def test_a_triangle_in_progress_projects_its_next_wave() -> None:
    out, wave = _run(TriangleShape(), Direction.UP, 4)
    c = _rank(out, wave, Direction.UP, 4)
    assert c is not None
    assert "D = 0.618–0.8 × C" in _basis(c)
    assert c.thrust is None  # the thrust needs the five legs


def _beam(prices: Sequence[float], settings: WaveSettings | None = None) -> list[Partial]:
    out = search(list(prices), settings=settings or WaveSettings())
    return list(out.levels[COARSE].beam)


def test_a_combination_closes_y_as_a_double_and_goes_on_to_the_next_x() -> None:
    beam = _beam([100, 120, 103, 123, 110])
    combos = [e for e in beam if e.pattern is Pattern.COMBINATION and len(e.points) == 4]
    assert any(e.complete for e in combos)  # the double W-X-Y, closed by the pivot at 110
    assert any(not e.complete and e.extreme is not None for e in combos)  # and the next X


def test_each_family_toggle_removes_its_seeds() -> None:
    prices = [100, 120, 103, 123, 110]
    for field, patterns in [
        ("diagonals", {Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL}),
        ("triangles", {Pattern.CONTRACTING_TRIANGLE}),
        ("combinations", {Pattern.COMBINATION}),
    ]:
        on = {e.pattern for e in _beam(prices)}
        off = {e.pattern for e in _beam(prices, WaveSettings(**{field: False}))}
        assert patterns <= on
        assert not patterns & off


def test_the_walk_closes_a_triangle_wave_at_its_own_end() -> None:
    # An impulse whose wave 4 is a triangle: P4 is the triangle's E, above A's low.
    out, wave = _run(ImpulseShape(w4=0.236), Direction.UP, 5, child=triangle_in_four)
    c = _rank(out, wave, Direction.UP, 5)
    assert c is not None
    low = min(p.price for p in wave.points[3:5])
    assert c.count.points[4].price >= low
    off, _ = _run(
        ImpulseShape(w4=0.236),
        Direction.UP,
        5,
        child=triangle_in_four,
        settings=WaveSettings(triangles=False),
    )
    assert _rank(off, wave, Direction.UP, 5) is None


def test_disabled_families_are_not_seeded() -> None:
    off = WaveSettings(diagonals=False, triangles=False, combinations=False)
    out, wave = _run(DiagonalShape(kind="leading"), Direction.UP, 5, settings=off)
    assert all(
        c.count.pattern in (Pattern.IMPULSE, Pattern.ZIGZAG, Pattern.FLAT) for c in out.candidates
    )
    assert _rank(out, wave, Direction.UP, 5) is None
    for level in out.levels.values():
        assert all(FAMILY[e.pattern] == 0 for e in level.beam)


def test_twin_combination_is_dropped_when_a_zigzag_scores_at_least_as_well() -> None:
    zig = next(c for c in candidates_for([100, 120, 108, 130]) if c.count.pattern is Pattern.ZIGZAG)
    count = replace(zig.count, pattern=Pattern.COMBINATION)
    combo = replace(zig, count=count, score=zig.score)
    merged = merge_duplicates([combo, zig], STEP, INSTRUMENT.tick_size)
    assert [c.count.pattern for c in merged] == [Pattern.ZIGZAG]
    better = replace(combo, score=zig.score + 0.1)
    merged = merge_duplicates([better, zig], STEP, INSTRUMENT.tick_size)
    assert {c.count.pattern for c in merged} == {Pattern.ZIGZAG, Pattern.COMBINATION}


def test_a_zigzag_is_a_zigzag_in_synthetic_data() -> None:
    out, wave = _run(ZigzagShape(), Direction.UP, 3)
    assert _rank(out, wave, Direction.UP, 3) is not None


def test_triangle_and_combination_partials_survive_the_store() -> None:
    from swellchart.waves.store import _partial_from_json, _partial_to_json

    beam = _beam([100, 120, 103, 123, 110])
    kept = [e for e in beam if e.pattern in (Pattern.CONTRACTING_TRIANGLE, Pattern.COMBINATION)]
    assert kept
    for e in kept:
        assert _partial_from_json(_partial_to_json(e)) == e
