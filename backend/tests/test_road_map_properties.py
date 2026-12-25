"""Properties of the road map rules over random maps and random bars."""

from __future__ import annotations

from itertools import pairwise

from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.domain import Direction, RoadMapStatus
from swellchart.roadmap import rules
from swellchart.roadmap.model import MinuteBar, Stage, State, Transition
from tests.road_map_fakes import MINUTE, T0

PRICES = st.integers(min_value=20, max_value=400).map(float)


@st.composite
def road_maps(draw: st.DrawFn) -> tuple[Stage, ...]:
    count = draw(st.integers(1, 5))
    up = draw(st.booleans())
    stages = []
    for _ in range(count):
        direction = Direction.UP if up else Direction.DOWN
        centre = draw(st.integers(250, 350) if up else st.integers(60, 150))
        stages.append(Stage(direction, centre - 10.0, centre + 10.0))
        up = not up
    return tuple(stages)


@st.composite
def bars(draw: st.DrawFn) -> list[MinuteBar]:
    out = []
    price = draw(PRICES)
    for i in range(1, draw(st.integers(1, 40)) + 1):
        close = draw(PRICES)
        high = max(price, close) + draw(st.integers(0, 20))
        low = max(1.0, min(price, close) - draw(st.integers(0, 20)))
        out.append(MinuteBar(T0 + i * MINUTE, high, low, close))
        price = close
    return out


def fold(
    stages: tuple[Stage, ...], found: list[MinuteBar], state: State
) -> tuple[State, list[Transition]]:
    after, transitions = rules.fold(stages, 0.1, state, found, found[-1].close_at if found else T0)
    return after, list(transitions)


@settings(max_examples=200, deadline=None)
@given(road_maps(), bars(), st.data())
def test_any_split_gives_the_same_and_replaying_changes_nothing(
    stages: tuple[Stage, ...], found: list[MinuteBar], data: st.DataObject
) -> None:
    start = rules.start(len(stages), T0)
    whole, transitions = fold(stages, found, start)
    cut = data.draw(st.integers(0, len(found)))
    part, first = fold(stages, found[:cut], start)
    part, second = fold(stages, found[cut:], part)
    assert part == whole
    assert first + second == transitions
    again, more = fold(stages, found, whole)
    assert again == whole
    assert not more


@settings(max_examples=200, deadline=None)
@given(road_maps(), bars())
def test_what_holds_after_every_bar(stages: tuple[Stage, ...], found: list[MinuteBar]) -> None:
    state = rules.start(len(stages), T0)
    seen: set[tuple[int, str, int]] = set()
    since_entry: list[MinuteBar] = []
    for bar in found:
        before = state
        state, transition = rules.step(stages, 0.1, before, bar)
        if before.status is not RoadMapStatus.ACTIVE:
            assert state == before
            assert transition is None
            continue
        assert state.active >= before.active
        # Earlier stages are done and later ones untouched.
        assert all(p.done_at is not None for p in state.progress[: state.active])
        assert all(p == rules.start(1, T0).progress[0] for p in state.progress[state.active + 1 :])
        for old, new in pairwise([before, state]):
            assert new.progress[: before.active] == old.progress[: before.active]
        if state.active != before.active:
            since_entry = []
        current = state.progress[state.active]
        if current.entered_at is not None and state.status is RoadMapStatus.ACTIVE:
            since_entry.append(bar)
            down = stages[state.active].direction is Direction.DOWN
            extremes = [b.low if down else b.high for b in since_entry]
            assert current.extreme == (min(extremes) if down else max(extremes))
        if transition is not None:
            key = (transition.stage, transition.kind, transition.visit)
            assert key not in seen
            seen.add(key)
