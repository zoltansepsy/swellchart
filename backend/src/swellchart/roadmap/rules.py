"""The state rules of a road map (#105). Pure: no clock and no database.

One closed 1m bar at a time, oldest first, at most one transition a bar: cancelled, else reached,
else done. Dates never matter here.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta

from swellchart.domain import Direction, RoadMapDoneBy, RoadMapStatus
from swellchart.roadmap.model import (
    MAX_STAGES,
    CancelLevels,
    Crossed,
    Level,
    MinuteBar,
    Progress,
    RoadMapDraft,
    Stage,
    State,
    Transition,
)


def problem(stages: Sequence[Stage]) -> str | None:
    """The first thing wrong with the stages, as a sentence, or None."""
    if not stages:
        return "A road map needs at least one stage"
    if len(stages) > MAX_STAGES:
        return f"A road map has at most {MAX_STAGES} stages"
    for number, stage in enumerate(stages, 1):
        previous = stages[number - 2] if number > 1 else None
        found = _stage_problem(number, stage, previous)
        if found is not None:
            return found
    return None


def _stage_problem(number: int, stage: Stage, previous: Stage | None) -> str | None:
    up = stage.direction is Direction.UP
    if up and stage.low is None:
        return f"Stage {number} goes up: give it a lower price"
    if not up and stage.high is None:
        return f"Stage {number} goes down: give it an upper price"
    if stage.low is not None and stage.high is not None and stage.low >= stage.high:
        return f"Stage {number}: the lower price must be below the upper price"
    if previous is not None:
        if previous.direction is stage.direction:
            other = "down" if up else "up"
            return (
                f"Stage {number} goes {stage.direction.value} as stage {number - 1} does: after a "
                f"stage {stage.direction.value} comes a stage {other}"
            )
        if up and stage.low is not None and previous.high is not None and stage.low < previous.high:
            return (
                f"Stage {number} goes up: its zone must not start below stage {number - 1}'s zone"
            )
        if (
            not up
            and stage.high is not None
            and previous.low is not None
            and stage.high > previous.low
        ):
            return f"Stage {number} goes down: its zone must not reach above stage {number - 1}'s"
    if stage.window_from and stage.window_to and stage.window_from > stage.window_to:
        return f"Stage {number}: the latest date is before the earliest"
    if (
        previous is not None
        and previous.window_from
        and stage.window_from
        and stage.window_from < previous.window_from
    ):
        return f"Stage {number} starts before stage {number - 1} does"
    if stage.cancel_below is not None and (stage.low is None or stage.cancel_below >= stage.low):
        return f"Stage {number}: the level to cancel below must be under the zone"
    if stage.cancel_above is not None and (stage.high is None or stage.cancel_above <= stage.high):
        return f"Stage {number}: the level to cancel above must be over the zone"
    return None


def next_minute(at: datetime) -> datetime:
    """`at` rounded up to the whole minute."""
    floor = at.replace(second=0, microsecond=0)
    return floor if floor == at else floor + timedelta(minutes=1)


def start(n_stages: int, now: datetime) -> State:
    """A new road map's state: no price from before it existed counts."""
    return State(
        status=RoadMapStatus.ACTIVE,
        active=0,
        progress=(Progress(),) * n_stages,
        evaluated_through=next_minute(now),
        visit=1,
        status_at=now,
    )


def cancel_levels(
    stages: Sequence[Stage], progress: Sequence[Progress], active: int
) -> CancelLevels:
    """The levels in force while stage `active` waits or is reached. A typed level wins; else a
    stage up is cancelled below the previous stage's low (or the price really reached, when that
    is further), and a stage down above its high. Overshooting a zone cancels nothing."""
    stage = stages[active]
    below = None if stage.cancel_below is None else Level(stage.cancel_below, own=True)
    above = None if stage.cancel_above is None else Level(stage.cancel_above, own=True)
    if active > 0:
        previous, reached = stages[active - 1], progress[active - 1].extreme
        if below is None and stage.direction is Direction.UP:
            found = [p for p in (previous.low, reached) if p is not None]
            below = Level(min(found), own=False) if found else None
        if above is None and stage.direction is Direction.DOWN:
            found = [p for p in (previous.high, reached) if p is not None]
            above = Level(max(found), own=False) if found else None
    return CancelLevels(below, above)


def entry_price(stage: Stage) -> float:
    """The near edge of the zone: touching it reaches the stage."""
    price = stage.high if stage.direction is Direction.DOWN else stage.low
    if price is None:
        raise ValueError("A stage needs the near edge of its zone")
    return price


def done_level(stage: Stage, extreme: float, reversal: float) -> float:
    """The close that ends a reached stage: `reversal` back from the extreme, and out of the zone
    towards the next stage. For an open-ended zone the turn alone."""
    if stage.direction is Direction.DOWN:
        turned = extreme * (1 + reversal)
        return turned if stage.low is None or stage.high is None else max(turned, stage.high)
    turned = extreme * (1 - reversal)
    return turned if stage.high is None or stage.low is None else min(turned, stage.low)


def _with(state: State, index: int, progress: Progress) -> tuple[Progress, ...]:
    return (*state.progress[:index], progress, *state.progress[index + 1 :])


def step(
    stages: Sequence[Stage], reversal: float, state: State, bar: MinuteBar
) -> tuple[State, Transition | None]:
    if state.status is not RoadMapStatus.ACTIVE:
        return state, None
    active = state.active
    stage, done_so_far = stages[active], state.progress[active]
    down = stage.direction is Direction.DOWN
    levels = cancel_levels(stages, state.progress, active)

    crossed = None
    if levels.below is not None and bar.low < levels.below.price:
        crossed, price = Crossed("below", levels.below.price, levels.below.own), bar.low
    elif levels.above is not None and bar.high > levels.above.price:
        crossed, price = Crossed("above", levels.above.price, levels.above.own), bar.high
    if crossed is not None:
        cancelled = replace(
            state, status=RoadMapStatus.CANCELLED, status_at=bar.close_at, cancelled=crossed
        )
        return cancelled, Transition(
            "cancelled",
            active,
            bar.close_at,
            price,
            state.visit,
            crossed.price,
            done_so_far.extreme,
            crossed,
        )

    far = bar.low if down else bar.high
    if done_so_far.entered_at is None or done_so_far.extreme is None:
        edge = entry_price(stage)
        if not (bar.low <= edge if down else bar.high >= edge):
            return state, None
        reached = Progress(entered_at=bar.close_at, extreme=far, extreme_at=bar.close_at)
        return replace(state, progress=_with(state, active, reached)), Transition(
            "entered", active, bar.close_at, far, state.visit, edge, far
        )

    extreme = done_so_far.extreme
    if far < extreme if down else far > extreme:
        # The order inside a minute is unknown: this bar cannot also end the stage.
        deeper = replace(done_so_far, extreme=far, extreme_at=bar.close_at)
        return replace(state, progress=_with(state, active, deeper)), None
    level = done_level(stage, extreme, reversal)
    if not (bar.close >= level if down else bar.close <= level):
        return state, None
    done = replace(done_so_far, done_at=bar.close_at, done_by=RoadMapDoneBy.PRICE)
    progress = _with(state, active, done)
    last = active + 1 == len(stages)
    after = (
        replace(state, status=RoadMapStatus.DONE, status_at=bar.close_at, progress=progress)
        if last
        else replace(state, active=active + 1, visit=state.visit + 1, progress=progress)
    )
    return after, Transition(
        "completed" if last else "stage_done",
        active,
        bar.close_at,
        bar.close,
        state.visit,
        level,
        extreme,
    )


def fold(
    stages: Sequence[Stage],
    reversal: float,
    state: State,
    bars: Iterable[MinuteBar],
    through: datetime,
) -> tuple[State, tuple[Transition, ...]]:
    """`bars`, oldest first, applied to `state`. Bars already looked at are skipped, so folding
    the same bars again changes nothing."""
    seen = state.evaluated_through
    found: list[Transition] = []
    for bar in bars:
        if state.status is not RoadMapStatus.ACTIVE:
            break
        if bar.close_at <= seen:
            continue
        state, transition = step(stages, reversal, state, bar)
        if transition is not None:
            found.append(transition)
    return replace(state, evaluated_through=max(seen, through)), tuple(found)


def set_stage(state: State, stage: int, now: datetime) -> State:
    """Makes `stage` (0-based) the active one by hand; `len(progress)` marks all done. The same
    state is returned when the map is already there, so a request sent twice wipes nothing."""
    count = len(state.progress)
    if not 0 <= stage <= count:
        raise ValueError(f"A road map with {count} stages has no stage {stage + 1}")
    if (state.status is RoadMapStatus.ACTIVE and state.active == stage) or (
        state.status is RoadMapStatus.DONE and stage == count
    ):
        return state
    progress = list(state.progress)
    for i in range(state.active, stage):
        if progress[i].done_at is None:
            progress[i] = replace(progress[i], done_at=now, done_by=RoadMapDoneBy.MANUAL)
    progress[stage:] = [Progress()] * (count - stage)
    through = max(state.evaluated_through, next_minute(now))
    if stage == count:
        return replace(
            state,
            status=RoadMapStatus.DONE,
            active=count - 1,
            progress=tuple(progress),
            status_at=now,
            cancelled=None,
            evaluated_through=through,
        )
    return replace(
        state,
        status=RoadMapStatus.ACTIVE,
        active=stage,
        progress=tuple(progress),
        visit=state.visit + 1,
        status_at=state.status_at if state.status is RoadMapStatus.ACTIVE else now,
        cancelled=None,
        evaluated_through=through,
    )


def _followed(stage: Stage) -> tuple[object, ...]:
    """What, when changed on the active stage, restarts it. Not the note or the dates."""
    return (stage.direction, stage.low, stage.high, stage.cancel_below, stage.cancel_above)


def edited(old: Sequence[Stage], new: RoadMapDraft, state: State, now: datetime) -> State:
    """The state after the member's edit. Progress follows each stage by `was`; the first stage
    not done is the active one."""
    count = len(new.stages)
    progress = [Progress() if was is None else state.progress[was - 1] for was in new.was]
    open_ = next((i for i, p in enumerate(progress) if p.done_at is None), None)
    active = count - 1 if open_ is None else open_
    progress[active + 1 :] = [Progress()] * (count - active - 1)

    was = new.was[active]
    same = (
        state.status is not RoadMapStatus.DONE
        and was == state.active + 1
        and _followed(old[was - 1]) == _followed(new.stages[active])
    )
    visit, through = state.visit, state.evaluated_through
    if open_ is not None and not same:
        progress[active] = Progress()
        visit, through = visit + 1, max(through, next_minute(now))

    status = state.status
    if status is not RoadMapStatus.CANCELLED:
        status = RoadMapStatus.DONE if open_ is None else RoadMapStatus.ACTIVE
    return replace(
        state,
        status=status,
        active=active,
        progress=tuple(progress),
        visit=visit,
        evaluated_through=through,
        status_at=state.status_at if status is state.status else now,
    )
