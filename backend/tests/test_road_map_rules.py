"""The state rules of a road map (#105), on the owner's own map."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest

from swellchart.domain import Direction, RoadMapDoneBy, RoadMapStatus
from swellchart.roadmap import rules
from swellchart.roadmap.model import Level, MinuteBar, Stage, State, Transition
from tests.road_map_fakes import OWNER_STAGES, T0, bar, draft, walk

NOW = T0


def run(
    bars: list[MinuteBar], state: State | None = None, stages: tuple[Stage, ...] = OWNER_STAGES
) -> tuple[State, tuple[Transition, ...]]:
    state = state or rules.start(len(stages), NOW)
    return rules.fold(stages, 0.10, state, bars, bars[-1].close_at)


def levels(state: State, stages: tuple[Stage, ...] = OWNER_STAGES) -> tuple[Level | None, ...]:
    found = rules.cancel_levels(stages, state.progress, state.active)
    return found.below, found.above


def test_the_owner_map_from_start_to_completed() -> None:
    state = rules.start(4, NOW)
    assert levels(state) == (None, Level(64_603.12, own=True))

    state, found = run([bar(1, 32_500, 40_000, 32_600)], state)
    assert [(t.kind, t.stage, t.price, t.level) for t in found] == [("entered", 0, 32_500, 33_000)]
    state, found = run([bar(2, 31_420, 32_000, 31_500)], state)
    assert not found
    assert state.progress[0].extreme == 31_420
    assert rules.done_level(OWNER_STAGES[0], 31_420, 0.10) == pytest.approx(34_562)
    state, found = run([bar(3, 31_500, 34_561, 34_561)], state)
    assert not found
    state, found = run([bar(4, 34_000, 34_600, 34_562.0000001)], state)
    assert [(t.kind, t.stage, t.visit) for t in found] == [("stage_done", 0, 1)]
    assert (state.active, state.visit) == (1, 2)
    assert state.progress[0].done_by is RoadMapDoneBy.PRICE

    assert levels(state) == (Level(31_000, own=False), Level(126_199.63, own=True))
    state, found = run([bar(5, 80_000, 95_000, 94_000)], state)
    assert [t.kind for t in found] == ["entered"]
    state, found = run([bar(6, 80_000, 90_000, 85_000)], state)
    assert [(t.kind, t.stage) for t in found] == [("stage_done", 1)]

    assert levels(state) == (None, Level(100_000, own=False))
    state, found = run(
        [bar(7, 3_200, 80_000, 3_200), bar(8, 3_000, 3_100, 3_050), bar(9, 3_100, 3_400, 3_301)],
        state,
    )
    assert [t.kind for t in found] == ["entered", "stage_done"]

    assert levels(state) == (Level(2_700, own=False), None)
    state, found = run([bar(10, 120_000, 130_000, 128_000)], state)
    assert [t.kind for t in found] == ["entered"]
    state, found = run([bar(11, 110_000, 130_000, 117_000)], state)
    assert [(t.kind, t.stage) for t in found] == [("completed", 3)]
    assert state.status is RoadMapStatus.DONE
    assert state.active == 3


def test_a_high_beyond_the_zone_moves_the_cancel_level() -> None:
    state, _ = run(walk([32_000, 36_000, 118_000, 90_000]))
    assert state.active == 2
    assert state.progress[1].extreme == 118_000
    assert levels(state) == (None, Level(118_000, own=False))


def test_the_edge_reaches_and_the_cancel_level_itself_does_not_cancel() -> None:
    state, found = run([bar(1, 33_000, 64_603.12, 40_000)])
    assert [t.kind for t in found] == ["entered"]
    assert state.status is RoadMapStatus.ACTIVE


def test_a_gap_through_the_zone_counts_as_reached() -> None:
    state, found = run([bar(1, 29_000, 30_000)])
    assert [t.kind for t in found] == ["entered"]
    assert state.progress[0].extreme == 29_000


def test_overshooting_a_zone_cancels_nothing_unless_a_level_is_typed_there() -> None:
    state, found = run([bar(1, 1_000, 2_000)])
    assert [t.kind for t in found] == ["entered"]
    typed = (replace(OWNER_STAGES[0], cancel_below=28_000.0), *OWNER_STAGES[1:])
    state, found = run([bar(1, 27_999, 30_000)], stages=typed)
    assert [(t.kind, t.price, t.level) for t in found] == [("cancelled", 27_999, 28_000)]
    assert state.cancelled is not None
    assert state.cancelled.own


def test_a_typed_level_beats_the_default() -> None:
    typed = (OWNER_STAGES[0], replace(OWNER_STAGES[1], cancel_below=25_000.0), *OWNER_STAGES[2:])
    state, _ = run(walk([32_000, 36_000]), stages=typed)
    assert levels(state, typed)[0] == Level(25_000, own=True)


def test_cancel_wins_when_one_bar_does_both() -> None:
    state, found = run([bar(1, 32_000, 65_000)])
    assert [t.kind for t in found] == ["cancelled"]
    assert found[0].price == 65_000
    assert state.cancelled is not None
    assert (state.cancelled.side, state.cancelled.price) == ("above", 64_603.12)
    again, more = run([bar(2, 32_000, 33_000)], state)
    assert not more
    assert again.status is RoadMapStatus.CANCELLED


def test_the_bar_that_makes_the_extreme_cannot_end_the_stage() -> None:
    state, _ = run([bar(1, 32_000)])
    state, found = run([bar(2, 31_000, 36_000, 36_000)], state)
    assert not found
    assert state.progress[0].extreme == 31_000


def test_ten_percent_back_but_still_in_the_zone_is_not_done() -> None:
    wide = (Stage(Direction.DOWN, 20_000.0, 33_000.0), Stage(Direction.UP, 90_000.0, None))
    state, _ = run([bar(1, 25_000)], stages=wide)
    state, found = run([bar(2, 26_000, 32_000, 32_000)], state, stages=wide)
    assert not found
    state, found = run([bar(3, 32_000, 33_000, 33_000)], state, stages=wide)
    assert [t.kind for t in found] == ["stage_done"]


def test_a_previous_stage_marked_done_without_an_extreme_gives_its_zone_edge() -> None:
    state = rules.set_stage(rules.start(4, NOW), 1, NOW)
    assert state.progress[0].done_by is RoadMapDoneBy.MANUAL
    assert state.progress[0].extreme is None
    assert levels(state)[0] == Level(31_000, own=False)


def test_the_first_stage_has_no_default_level() -> None:
    plain = (replace(OWNER_STAGES[0], cancel_above=None), *OWNER_STAGES[1:])
    state = rules.start(4, NOW)
    assert levels(state, plain) == (None, None)
    state, found = run([bar(1, 200_000)], stages=plain)
    assert not found


def test_a_window_long_past_changes_nothing() -> None:
    late = (replace(OWNER_STAGES[0], window_from=date(2020, 1, 1), window_to=date(2020, 2, 1)),)
    _, found = run([bar(1, 32_000)], stages=late)
    assert [t.kind for t in found] == ["entered"]


def test_no_price_from_before_the_map_existed_counts() -> None:
    state = rules.start(4, T0 + timedelta(seconds=30))
    assert state.evaluated_through == T0 + timedelta(minutes=1)
    after, found = run([bar(1, 1_000, 200_000)], state)
    assert not found
    assert after.status is RoadMapStatus.ACTIVE


# By hand ------------------------------------------------------------------------------------------


def test_marking_done_stepping_back_and_finishing() -> None:
    state, _ = run([bar(1, 32_000)])
    later = T0 + timedelta(hours=1, seconds=5)
    forward = rules.set_stage(state, 1, later)
    assert (forward.active, forward.visit, forward.status) == (1, 2, RoadMapStatus.ACTIVE)
    assert forward.progress[0].done_by is RoadMapDoneBy.MANUAL
    assert forward.progress[0].extreme == 32_000
    assert forward.evaluated_through == T0 + timedelta(hours=1, minutes=1)

    back = rules.set_stage(forward, 0, later)
    assert (back.active, back.visit) == (0, 3)
    assert back.progress[0] == rules.start(4, NOW).progress[0]

    done = rules.set_stage(back, 4, later)
    assert done.status is RoadMapStatus.DONE
    assert done.active == 3
    assert all(p.done_by is RoadMapDoneBy.MANUAL for p in done.progress)

    reopened = rules.set_stage(done, 3, later)
    assert (reopened.status, reopened.active) == (RoadMapStatus.ACTIVE, 3)
    assert reopened.progress[2].done_at is not None
    assert reopened.progress[3].done_at is None


def test_the_same_call_twice_changes_nothing() -> None:
    state, _ = run([bar(1, 32_000)])
    assert rules.set_stage(state, 0, T0) is state
    done = rules.set_stage(state, 4, T0)
    assert rules.set_stage(done, 4, T0 + timedelta(hours=1)) is done
    with pytest.raises(ValueError, match="no stage 6"):
        rules.set_stage(state, 5, T0)


def test_following_again_after_a_cancel() -> None:
    state, _ = run([bar(1, 65_000)])
    again = rules.set_stage(state, state.active, T0 + timedelta(hours=1))
    assert again.status is RoadMapStatus.ACTIVE
    assert again.cancelled is None
    assert again.visit == 2


# Edits --------------------------------------------------------------------------------------------


def test_a_note_or_dates_keep_the_state() -> None:
    state, _ = run([bar(1, 32_000)])
    stages = (replace(OWNER_STAGES[0], note="x", window_to=date(2027, 6, 1)), *OWNER_STAGES[1:])
    after = rules.edited(OWNER_STAGES, draft(stages, was=[1, 2, 3, 4]), state, T0)
    assert after == state


def test_a_changed_active_zone_restarts_it() -> None:
    state, _ = run([bar(1, 32_000)])
    stages = (replace(OWNER_STAGES[0], low=30_000.0), *OWNER_STAGES[1:])
    after = rules.edited(OWNER_STAGES, draft(stages, was=[1, 2, 3, 4]), state, T0 + timedelta(1))
    assert after.progress[0].entered_at is None
    assert after.visit == 2
    assert after.evaluated_through == T0 + timedelta(1)


def test_a_stage_inserted_or_removed_keeps_the_rest() -> None:
    state, _ = run(walk([32_000, 36_000, 95_000]))
    inserted = (
        OWNER_STAGES[0],
        OWNER_STAGES[1],
        Stage(Direction.DOWN, 40_000.0, 50_000.0),
        Stage(Direction.UP, 60_000.0, 70_000.0),
        *OWNER_STAGES[2:],
    )
    after = rules.edited(OWNER_STAGES, draft(inserted, was=[1, 2, None, None, 3, 4]), state, T0)
    assert after.active == 1
    assert after.progress[1].entered_at is not None
    assert after.visit == state.visit

    removed = OWNER_STAGES[1:]
    after = rules.edited(OWNER_STAGES, draft(removed, was=[2, 3, 4]), state, T0)
    assert after.active == 0
    assert after.progress[0].entered_at is not None
    assert after.visit == state.visit


def test_a_done_map_that_gains_a_stage_is_active_again() -> None:
    state = rules.set_stage(rules.start(4, NOW), 4, NOW)
    stages = (*OWNER_STAGES, Stage(Direction.DOWN, 50_000.0, 60_000.0))
    after = rules.edited(OWNER_STAGES, draft(stages, was=[1, 2, 3, 4, None]), state, T0)
    assert (after.status, after.active) == (RoadMapStatus.ACTIVE, 4)
    assert after.visit == state.visit + 1


def test_a_cancelled_map_stays_cancelled_after_an_edit() -> None:
    state, _ = run([bar(1, 65_000)])
    stages = (replace(OWNER_STAGES[0], cancel_above=70_000.0), *OWNER_STAGES[1:])
    after = rules.edited(OWNER_STAGES, draft(stages, was=[1, 2, 3, 4]), state, T0)
    assert after.status is RoadMapStatus.CANCELLED
    assert after.cancelled == state.cancelled


# What is refused ----------------------------------------------------------------------------------

DOWN = Stage(Direction.DOWN, 10.0, 20.0)
UP = Stage(Direction.UP, 30.0, 40.0)


@pytest.mark.parametrize(
    ("stages", "sentence"),
    [
        ((), "A road map needs at least one stage"),
        ((DOWN, UP) * 7, "A road map has at most 12 stages"),
        ((Stage(Direction.UP, None, 2.0),), "Stage 1 goes up: give it a lower price"),
        ((Stage(Direction.DOWN, 2.0, None),), "Stage 1 goes down: give it an upper price"),
        (
            (Stage(Direction.UP, 2.0, 2.0),),
            "Stage 1: the lower price must be below the upper price",
        ),
        ((DOWN, DOWN), "Stage 2 goes down as stage 1 does: after a stage down comes a stage up"),
        (
            (DOWN, Stage(Direction.UP, 19.0, 40.0)),
            "Stage 2 goes up: its zone must not start below stage 1's zone",
        ),
        (
            (UP, Stage(Direction.DOWN, 10.0, 31.0)),
            "Stage 2 goes down: its zone must not reach above stage 1's",
        ),
        (
            (replace(DOWN, window_from=date(2027, 2, 1), window_to=date(2027, 1, 1)),),
            "Stage 1: the latest date is before the earliest",
        ),
        (
            (
                replace(DOWN, window_from=date(2027, 2, 1)),
                replace(UP, window_from=date(2027, 1, 1)),
            ),
            "Stage 2 starts before stage 1 does",
        ),
        (
            (replace(DOWN, cancel_below=10.0),),
            "Stage 1: the level to cancel below must be under the zone",
        ),
        (
            (replace(DOWN, cancel_above=15.0),),
            "Stage 1: the level to cancel above must be over the zone",
        ),
        (
            (Stage(Direction.UP, 30.0, None, cancel_above=50.0),),
            "Stage 1: the level to cancel above must be over the zone",
        ),
    ],
)
def test_problem(stages: tuple[Stage, ...], sentence: str) -> None:
    assert rules.problem(stages) == sentence


def test_the_owner_map_and_equal_edges_are_fine() -> None:
    assert rules.problem(OWNER_STAGES) is None
    assert rules.problem((DOWN, Stage(Direction.UP, 20.0, None))) is None
