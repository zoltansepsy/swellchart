"""The verdict of each kind of count against a road map stage (#105, #106)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

import pytest

from swellchart.domain import Direction, Pattern, ScenarioStatus
from swellchart.roadmap.agreement import agreement, compared, nearest_target, view
from swellchart.roadmap.model import Stage
from swellchart.settings import WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.position import Zone, zones_reached
from swellchart.waves.progress import Correction
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.targets import correction_zones
from swellchart.waves.trees import next_move
from tests.plan_fakes import T0, snapshot

UP, DOWN = Direction.UP, Direction.DOWN
FALL = Stage(DOWN, 31_000.0, 33_000.0)


def zones(*bounds: tuple[float, float]) -> tuple[Zone, ...]:
    return tuple(Zone(low, high, ("C = 1 × A",)) for low, high in bounds)


def falling(*bounds: tuple[float, float], to: float = 40_000) -> Snapshot:
    """A zigzag down in wave C that has reached `to`, with these targets, nearest first; which of
    them are hit is the engine's own answer."""
    made = zones(*bounds)
    s = snapshot(Pattern.ZIGZAG, DOWN, [70_000, 45_000, 58_000, to], targets=made)
    return replace(s, targets_hit=zones_reached(made, to, up=False))


@pytest.mark.parametrize(
    ("target", "verdict"),
    [
        ((32_000, 34_000), "agrees"),  # overlaps
        ((33_000, 33_000), "agrees"),  # on the edge
        ((35_000, 36_000), "short"),  # stops above the zone going down
        ((27_000, 28_000), "beyond"),
    ],
)
def test_a_wave_in_progress_by_where_its_target_lies(
    target: tuple[float, float], verdict: str
) -> None:
    got = view(falling(target), FALL, 40_000)

    assert (got.move, got.verdict) == (DOWN, verdict)
    assert got.target is not None
    assert (got.target.low, got.target.high) == target


@pytest.mark.parametrize(
    ("target", "verdict"),
    [
        ((90_000, 92_000), "agrees"),
        ((70_000, 75_000), "short"),
        ((120_000, 130_000), "beyond"),
    ],
)
def test_going_up_mirrors_it(target: tuple[float, float], verdict: str) -> None:
    s = snapshot(Pattern.ZIGZAG, UP, [20_000, 45_000, 30_000, 50_000], targets=zones(target))

    assert view(s, Stage(UP, 90_000.0, 100_000.0), 50_000).verdict == verdict


def test_an_open_ended_zone_is_never_passed() -> None:
    s = snapshot(
        Pattern.ZIGZAG, UP, [20_000, 45_000, 30_000, 50_000], targets=zones((500_000, 600_000))
    )

    assert view(s, Stage(UP, 126_199.0, None), 50_000).verdict == "agrees"


@pytest.mark.parametrize(
    ("direction", "prices", "move"),
    [
        (UP, [100, 120], UP),  # wave 1
        (UP, [100, 120, 110], DOWN),  # wave 2
        (UP, [100, 120, 110, 140], UP),  # wave 3
        (UP, [100, 120, 110, 140, 130], DOWN),  # wave 4
        (UP, [100, 120, 110, 140, 130, 150], UP),  # wave 5
    ],
)
def test_each_wave_of_an_impulse_moves_its_own_way(
    direction: Direction, prices: list[float], move: Direction
) -> None:
    s = snapshot(Pattern.IMPULSE, direction, prices)

    assert view(s, Stage(move, 1.0, 1_000.0), prices[-1]).move is move
    other = DOWN if move is UP else UP
    assert view(s, Stage(other, 1.0, 1_000.0), prices[-1]).verdict == "disagrees"


def test_the_targets_reached_are_left_out() -> None:
    s = falling((38_000, 39_000), (32_000, 33_000), to=37_000)
    assert s.targets_hit == 1

    got = view(s, FALL, 40_000)

    assert got.verdict == "agrees"
    assert got.target is not None
    assert got.target.high == 33_000


def test_all_targets_reached_and_left_is_no_target() -> None:
    assert view(falling((38_000, 39_000), to=37_000), FALL, 40_000).verdict == "no_target"


@pytest.mark.parametrize("second", [(), ((28_000, 28_500),)])
def test_a_reached_target_price_stands_in_still_agrees(
    second: tuple[tuple[float, float], ...],
) -> None:
    s = falling((32_000, 32_500), *second, to=32_400)
    assert s.targets_hit == 1  # hit at the next bar close, with price still in it

    got = view(s, FALL, 32_400)

    assert got.verdict == "agrees"
    assert got.target is not None
    assert got.target.high == 32_500


def test_the_state_the_screen_story_shows_can_occur() -> None:
    """Stage 1 reached at a low of 31,800, price back at 32,400, a target of 31,200-32,400."""
    s = falling((31_200, 32_400), to=31_800)
    assert s.targets_hit == 1

    assert view(s, FALL, 32_400).verdict == "agrees"


def test_a_target_price_has_passed_since_the_last_run_is_not_ahead() -> None:
    s = falling((38_000, 39_000), (30_000, 31_500))

    target = nearest_target(s, 36_000)

    assert target is not None
    assert target.low == 30_000


def test_without_a_price_the_first_unreached_target_is_read() -> None:
    target = nearest_target(falling((40_000, 41_000), (30_000, 31_000), to=39_000), None)

    assert target is not None
    assert target.low == 30_000


def _finished(correction: bool) -> Snapshot:
    """An impulse up, 100 to 200, complete; with the correction #106 reads after it."""
    s = snapshot(Pattern.IMPULSE, UP, [100, 130, 115, 170, 150, 200], in_progress=False)
    s = replace(s, status=ScenarioStatus.COMPLETED)
    if not correction:
        return s
    extreme = Pivot(T0 + timedelta(hours=8), 165.0, s.points[0].kind, None)
    found = Correction(extreme)
    made = correction_zones(s.count(), found, (), atr=None, settings=WaveSettings())
    return replace(
        s,
        correction=found,
        targets=made,
        targets_hit=zones_reached(made, extreme.price, up=False),
    )


def test_a_finished_pattern_targets_its_correction() -> None:
    s = _finished(correction=True)
    assert next_move(s) is DOWN
    assert s.targets
    assert s.targets_hit < len(s.targets)
    nearest = s.targets[s.targets_hit]

    got = view(s, Stage(DOWN, nearest.low - 1, nearest.high + 1), 165.0)

    assert (got.move, got.verdict) == (DOWN, "agrees")
    assert got.target == nearest
    assert view(s, Stage(UP, 100.0, 300.0), 165.0).verdict == "disagrees"


def test_a_finished_pattern_without_a_correction_has_no_target() -> None:
    got = view(_finished(correction=False), Stage(DOWN, 100.0, 150.0), 200.0)

    assert (got.move, got.verdict, got.target) == (DOWN, "no_target", None)


def test_a_finished_correction_moves_the_other_way() -> None:
    s = snapshot(Pattern.ZIGZAG, DOWN, [200, 150, 180, 120], in_progress=False)

    got = view(s, Stage(UP, 190.0, 250.0), 125.0)

    assert (got.move, got.verdict) == (UP, "no_target")


def ranked(
    rank: int,
    confidence: float,
    *bounds: tuple[float, float],
    status: ScenarioStatus = ScenarioStatus.ACTIVE,
) -> Snapshot:
    s = falling(*bounds)
    return replace(s, rank=rank, relative_confidence=confidence, id=f"c{rank}", status=status)


def test_only_shown_counts_that_have_not_ended_are_compared() -> None:
    counts = [
        ranked(3, 0.1),
        ranked(1, 0.5),
        ranked(2, 0.2, status=ScenarioStatus.INVALIDATED),
        ranked(4, 0.1, status=ScenarioStatus.SUPERSEDED),
        ranked(6, 0.1),
        replace(ranked(5, 0.0), current=False, rank=None),
    ]

    assert [s.rank for s in compared(counts, 5)] == [1, 3]


def test_a_timeframe_sums_the_shares_and_names_a_disagreeing_leader() -> None:
    leader = replace(
        snapshot(Pattern.ZIGZAG, UP, [20_000, 45_000, 30_000, 50_000]),
        rank=1,
        relative_confidence=0.4,
    )
    counts: Sequence[Snapshot] = [
        leader,
        ranked(2, 0.3, (32_000, 33_000)),
        ranked(3, 0.2, (20_000, 21_000)),  # the same way, past the zone
        ranked(4, 0.1, (31_000, 31_500)),
    ]

    got = agreement(counts, FALL, 40_000, 5)

    assert got.counts == 4
    assert [v.snapshot.rank for v in got.agreeing] == [2, 4]
    assert got.agreeing_likelihood == pytest.approx(0.4)
    assert got.same_direction_likelihood == pytest.approx(0.6)
    assert got.leading is not None
    assert got.leading.verdict == "disagrees"


def test_an_agreeing_leader_is_not_named_twice_and_no_counts_is_empty() -> None:
    assert agreement([ranked(1, 0.5, (32_000, 33_000))], FALL, 40_000, 5).leading is None
    empty = agreement([], FALL, 40_000, 5)
    assert (empty.counts, empty.agreeing, empty.leading) == (0, (), None)
