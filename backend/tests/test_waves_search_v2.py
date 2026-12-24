"""The v2 patterns in the search: seeds, corrective closes, twins, thrust and recovery."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

import polars as pl
import pytest

from swellchart.domain import Direction, Pattern, PivotKind, Sensitivity, Timeframe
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
from swellchart.waves.search import _rank as stored_set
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
from tests.scenario_fakes import (
    EMPTY_BARS,
    INSTRUMENT,
    level,
    pivots,
    search_input,
    synthetic_levels,
)
from tests.test_waves_search import COARSE, STEP, as_of_after, candidates_for, search
from tests.wave_fakes import ALL_FAMILIES, moved_on, threes_in_diagonal, triangle_in_four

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
    s = settings or ALL_FAMILIES
    anchors = select_anchors(
        dict(inp.levels), s.max_anchors_per_timeframe, s.recent_anchors_per_level
    )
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
    zones = c.targets or target_zones(c.count, ALL_FAMILIES, thrust=c.thrust)
    return [b for z in zones for b in z.basis]


def test_the_impulse_with_a_triangle_in_four_carries_the_thrust() -> None:
    out, wave = _run(ImpulseShape(w4=0.236), Direction.UP, 5, child=triangle_in_four)
    c = _rank(out, wave, Direction.UP, 5)
    assert c is not None
    assert c.thrust is not None
    assert "5 = 1 × widest of 4" in _basis(c)
    zone = next(
        z
        for z in c.targets or target_zones(c.count, ALL_FAMILIES, thrust=c.thrust)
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
    out = search(list(prices), settings=settings or ALL_FAMILIES)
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
        off = {e.pattern for e in _beam(prices, ALL_FAMILIES.model_copy(update={field: False}))}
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
        settings=ALL_FAMILIES.model_copy(update={"triangles": False}),
    )
    assert _rank(off, wave, Direction.UP, 5) is None


def test_disabled_families_are_not_seeded() -> None:
    off = WaveSettings(diagonals=False, triangles=False, combinations=False)
    out, wave = _run(DiagonalShape(kind="leading"), Direction.UP, 5, settings=off)
    assert all(
        c.count.pattern in (Pattern.IMPULSE, Pattern.ZIGZAG, Pattern.FLAT) for c in out.candidates
    )
    assert _rank(out, wave, Direction.UP, 5) is None
    for state in out.levels.values():
        assert all(FAMILY[e.pattern] == 0 for e in state.beam)


def test_readings_of_the_same_points_take_one_place() -> None:
    zig = next(c for c in candidates_for([100, 120, 108, 130]) if c.count.pattern is Pattern.ZIGZAG)
    combo = replace(zig, count=replace(zig.count, pattern=Pattern.COMBINATION))
    merged = merge_duplicates([combo, zig], STEP, INSTRUMENT.tick_size)
    assert [c.count.pattern for c in merged] == [Pattern.ZIGZAG]  # equal: the pattern order
    better = replace(combo, score=zig.score + 0.1)
    merged = merge_duplicates([better, zig], STEP, INSTRUMENT.tick_size)
    assert [c.count.pattern for c in merged] == [Pattern.COMBINATION]  # the best reading
    # Impulses, zigzags and flats at the same points stay apart, as before.
    flat = replace(zig, count=replace(zig.count, pattern=Pattern.FLAT))
    assert len(merge_duplicates([flat, zig], STEP, INSTRUMENT.tick_size)) == 2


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


def _moved_on(
    shape: Shape, direction: Direction, cut: int, move: float, child: object = None
) -> tuple[SearchOutput, SyntheticWave]:
    """The finished pattern, then six bars against its last wave, up to `move` of the end price."""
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
            **({"child": child} if child is not None else {}),  # type: ignore[arg-type]
        )
    )
    moved = moved_on(wave.bars, wave.points[cut], wave.points[cut - 1], move, STEP)
    wave = replace(wave, bars=moved)
    # The triangle ends in a small leg: finer levels let a 2% move confirm its end.
    fine = {Sensitivity.COARSE: "3%", Sensitivity.MEDIUM: "1%", Sensitivity.FINE: "0.4%"}
    levels = fine if isinstance(shape, TriangleShape) else THRESHOLDS
    inp = synthetic_levels(wave, levels, moved["ts_open"][-1])
    s = ALL_FAMILIES
    anchors = select_anchors(
        dict(inp.levels), s.max_anchors_per_timeframe, s.recent_anchors_per_level
    )
    return run_search(inp, s, None, anchors, clock=lambda: 0.0, deadline=1e9), wave


@pytest.mark.parametrize("direction", [Direction.UP, Direction.DOWN])
@pytest.mark.parametrize(
    ("shape", "cut", "move"),
    [
        (TriangleShape(), 5, 0.02),
        (DiagonalShape(kind="leading"), 5, 0.06),
        (DiagonalShape(kind="leading", subwaves="3-3-3-3-3"), 5, 0.06),
        (DiagonalShape(kind="ending", subwaves="3-3-3-3-3"), 5, 0.06),
        (CombinationShape(kind="double_zigzag", x=0.85), 3, 0.06),
        (CombinationShape(kind="double_three", x=0.85, y=1.0), 3, 0.06),
        (CombinationShape(kind="triple_three", x=0.8, y=0.8, x2=0.8, z=0.8), 5, 0.06),
    ],
    ids=["triangle", "leading", "leading_333", "ending", "dz", "double_three", "triple_three"],
)
def test_a_finished_pattern_is_read_as_complete(
    shape: Shape, cut: int, move: float, direction: Direction
) -> None:
    threes = isinstance(shape, DiagonalShape) and shape.kind == "leading" and shape.subwaves
    child = threes_in_diagonal if threes == "3-3-3-3-3" else None
    out, wave = _moved_on(shape, direction, cut, move, child)
    truth = wave.points[: cut + 1]
    readings = [
        c
        for c in out.candidates
        if len(c.count.points) == len(truth)
        and all(
            abs(p.ts - q.ts) <= STEP and abs(p.price - q.price) <= 0.01
            for p, q in zip(c.count.points, truth, strict=True)
        )
    ]
    assert wave.pattern in {c.count.pattern for c in readings}
    assert not any(c.count.last_in_progress for c in readings)
    if isinstance(shape, TriangleShape):
        thrust = next(c.thrust for c in readings if c.count.pattern is wave.pattern)
        assert thrust is not None
        assert thrust.e_complete


@pytest.mark.parametrize("direction", [Direction.UP, Direction.DOWN])
@pytest.mark.parametrize(
    ("prices", "dip", "patterns"),
    [
        (
            [100, 120, 108, 138, 126],
            80.0,
            {Pattern.IMPULSE, Pattern.ZIGZAG, Pattern.FLAT},
        ),
        ([100, 130, 105, 128], 140.0, {Pattern.CONTRACTING_TRIANGLE}),
        ([100, 120, 103, 123, 110], 99.0, {Pattern.COMBINATION}),
        ([100, 130, 112, 137, 121], 99.0, {Pattern.LEADING_DIAGONAL, Pattern.ENDING_DIAGONAL}),
    ],
    ids=["motive_and_abc", "triangle", "combination", "diagonals"],
)
def test_no_count_in_progress_is_stored_past_its_hard_level(
    prices: list[float], dip: float, patterns: set[Pattern], direction: Direction
) -> None:
    """A wave that starts at a finer pivot can be crossed by a move too small to make a pivot
    here: the walk does not see it, the bars do."""
    up = direction is Direction.UP
    if not up:
        prices, dip = [220 - p for p in prices], 220 - dip
    pivs = pivots(prices, first=PivotKind.LOW if up else PivotKind.HIGH)
    as_of = as_of_after(pivs, 3)
    ts = pivs[-1].ts + STEP
    spike = pl.DataFrame(
        [{"ts_open": ts, "o": dip, "h": dip, "l": dip, "c": dip, "v": 1.0, "is_spike": False}],
        schema=EMPTY_BARS.schema,
    )

    def run(bars: pl.DataFrame) -> set[Pattern]:
        inp = search_input({COARSE: level(COARSE, pivs)}, as_of, bars)
        out = run_search(
            inp, ALL_FAMILIES, None, {COARSE: (pivs[0],)}, clock=lambda: 0.0, deadline=1e9
        )
        return {c.count.pattern for c in out.candidates if c.count.last_in_progress}

    assert patterns <= run(EMPTY_BARS)
    assert not patterns & run(spike)


@pytest.mark.parametrize("e", [0.6, 0.85, 0.9])
def test_a_finished_triangle_wins_over_its_unfinished_reading_whatever_the_scores(
    e: float,
) -> None:
    # A wave E away from 0.7 x D scores worse once it is complete than while it is left unscored.
    out, wave = _moved_on(TriangleShape(e=e), Direction.DOWN, 5, 0.02)
    readings = [
        c
        for c in out.candidates
        if c.count.pattern is Pattern.CONTRACTING_TRIANGLE
        and len(c.count.points) == 6
        and all(
            abs(p.ts - q.ts) <= STEP and abs(p.price - q.price) <= 0.01
            for p, q in zip(c.count.points, wave.points, strict=True)
        )
    ]
    assert [c.count.last_in_progress for c in readings] == [False]
    assert readings[0].thrust is not None
    assert readings[0].thrust.e_complete


def _reading(pattern: Pattern, score: float, *, in_progress: bool) -> Candidate:
    """A candidate with that pattern, score and state; only those matter to the ranking."""
    zig = next(c for c in candidates_for([100, 120, 108, 130]) if c.count.pattern is Pattern.ZIGZAG)
    count = replace(zig.count, pattern=pattern, last_in_progress=in_progress)
    return replace(zig, count=count, score=score)


def test_a_new_pattern_in_progress_goes_last_below_the_shown_places() -> None:
    top = _reading(Pattern.ZIGZAG, 0.9, in_progress=True)
    weak = _reading(Pattern.COMBINATION, 0.8, in_progress=True)
    done = _reading(Pattern.COMBINATION, 0.75, in_progress=False)
    low = _reading(Pattern.IMPULSE, 0.7, in_progress=True)
    cands = [low, done, weak, top]
    assert stored_set(cands, limit=3, shown=1) == [top, done, low]
    assert stored_set(cands, limit=3, shown=2) == [top, weak, done]  # shown: by score alone


def test_counts_a_few_thousandths_apart_rank_by_score() -> None:
    higher = _reading(Pattern.ZIGZAG, 0.754, in_progress=True)
    lower = _reading(Pattern.IMPULSE, 0.75, in_progress=False)
    assert stored_set([lower, higher], limit=2, shown=2) == [higher, lower]
