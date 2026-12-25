"""A count that leaves the stored set is followed on by price (`replay.ScenarioTracker`), so what a
calibration calls a hit or a miss is decided by price alone, and never by data that came later."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from types import SimpleNamespace
from typing import cast

import polars as pl
import pytest

from swellchart.backtest.model import ScenarioOutcome
from swellchart.backtest.replay import ScenarioTracker
from swellchart.calibration.observations import count_observations
from swellchart.domain import (
    CountResolution,
    Direction,
    InvalidationTrigger,
    Pattern,
    PivotKind,
    ScenarioEnd,
    ScenarioEventType,
    Timeframe,
)
from swellchart.settings import WaveSettings
from swellchart.waves.lifecycle import EventRow
from swellchart.waves.position import Zone
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.step import WaveResult
from swellchart.waves.store import ScenarioStore
from tests.plan_fakes import HOUR, T0, snapshot
from tests.scenario_fakes import T0 as LIFECYCLE_T0
from tests.test_waves_lifecycle import STEP, Harness, bar_rows, bars_of

FIRST = T0 + 10 * HOUR  # the close the count is created and first shown at
MIRROR = 300.0  # a falling count is the rising one seen from here
UP_COUNT = snapshot(
    Pattern.IMPULSE,
    Direction.UP,
    [100, 110, 104, 112],
    targets=(Zone(130, 140, ("x",), 1.0, ()),),
    scenario_id="c",
)
LEVEL = UP_COUNT.invalidation.price
# Bars as (high, low), written for the rising count.
QUIET = (115.0, 111.0)
HIT = (131.0, 120.0)
BROKE = (115.0, LEVEL - 1)
BOTH = (131.0, LEVEL - 1)


def close(n: int) -> datetime:
    return FIRST + n * HOUR


class Store:
    def __init__(self, count: Snapshot) -> None:
        self.count = count

    def get(self, scenario_id: str) -> Snapshot:
        return self.count


@dataclass(frozen=True)
class Follower:
    direction: Direction
    move_on: bool = False

    @property
    def count(self) -> Snapshot:
        if self.direction is Direction.UP:
            return UP_COUNT
        return snapshot(
            Pattern.IMPULSE,
            Direction.DOWN,
            [MIRROR - p for p in (100, 110, 104, 112)],
            targets=(Zone(MIRROR - 140, MIRROR - 130, ("x",), 1.0, ()),),
            scenario_id="c",
        )

    def price(self, rising: float) -> float:
        return rising if self.direction is Direction.UP else MIRROR - rising

    def __call__(
        self,
        bars: Sequence[tuple[float, float]],
        present: Sequence[bool],
        events: dict[int, ScenarioEventType] | None = None,
        skipped: frozenset[int] = frozenset(),  # closes the waves step did not run
        later: Snapshot | None = None,  # what the store holds while present, after the creation
        payload: dict[str, object] | None = None,  # of the events after the creation
    ) -> ScenarioOutcome:
        """The count is created at close 0; `bars[i]` and `present[i]` are close i + 1."""
        count = self.count
        tracker = ScenarioTracker(T0, T0 + 1000 * HOUR, shown=5, move_on=self.move_on)
        rows: list[dict[str, object]] = []
        for n, ((up_high, up_low), there) in enumerate(
            zip([QUIET, *bars], [True, *present], strict=True)
        ):
            low, high = sorted((self.price(up_high), self.price(up_low)))
            rows.append(
                {"ts_open": close(n) - HOUR, "o": low, "h": high, "l": low, "c": (high + low) / 2}
            )
            kind = ScenarioEventType.CREATED if n == 0 else (events or {}).get(n)
            current = count if n == 0 or later is None else later
            result = WaveResult(
                "i",
                Timeframe.H1,
                close(n),
                "skipped" if n in skipped else "searched",
                "",
                False,
                False,
                (current,) if there else (),
                ()
                if kind is None
                else (EventRow("c", close(n), kind, (payload or {}) if n else {}),),
            )
            tracker.observe(
                result,
                cast(ScenarioStore, Store(count)),
                pl.DataFrame(rows),
                InvalidationTrigger.TRADE_THROUGH,
            )
        (out,) = tracker.outcomes({"c"} if present[-1] else set())
        return out


@pytest.fixture(params=[Direction.UP, Direction.DOWN], ids=["rising", "falling"])
def follow(request: pytest.FixtureRequest) -> Follower:
    return Follower(request.param)


def test_the_two_counts_break_on_opposite_sides() -> None:
    sides = {Follower(d).count.invalidation.side for d in Direction}
    assert sides == {"above", "below"}


def decided(out: ScenarioOutcome) -> tuple[CountResolution | None, datetime | None, bool | None]:
    return out.resolution, out.resolved_at, out.resolved_away


@pytest.mark.parametrize(
    ("bar", "expected"),
    [
        (HIT, CountResolution.TARGET),
        (BROKE, CountResolution.BROKEN),
        (BOTH, CountResolution.BROKEN),
    ],
)
def test_a_count_that_left_is_decided_by_price_at_that_bars_close(
    follow: Follower, bar: tuple[float, float], expected: CountResolution
) -> None:
    out = follow([QUIET, QUIET, bar, QUIET], [False] * 4)
    assert decided(out) == (expected, close(3), True)
    # The backtest report's own fields are as before: it dropped, and nothing was recorded on it.
    assert (out.ended, out.ended_at) == (ScenarioEnd.DROPPED, close(1))
    assert (out.target_hit_at, out.invalidated_at) == (None, None)
    (observation,), _ = count_observations([out])
    assert (observation.hit, observation.resolved_at, observation.away) == (
        expected is CountResolution.TARGET,
        close(3),
        True,
    )


def test_the_bar_it_left_on_counts(follow: Follower) -> None:
    assert decided(follow([HIT, QUIET], [False, False])) == (CountResolution.TARGET, close(1), True)


def test_neither_before_the_replay_ends_is_unresolved(follow: Follower) -> None:
    out = follow([QUIET] * 3, [False] * 3)
    assert decided(out) == (CountResolution.UNRESOLVED, None, None)
    observations, excluded = count_observations([out])
    assert (observations, excluded["unresolved"]) == ([], 1)


@pytest.mark.parametrize("events", [None, {4: ScenarioEventType.TARGET_HIT}])
def test_a_count_that_comes_back_keeps_what_price_decided_while_it_was_away(
    follow: Follower, events: dict[int, ScenarioEventType] | None
) -> None:
    out = follow([QUIET, HIT, QUIET, QUIET], [False, False, False, True], events)
    assert decided(out) == (CountResolution.TARGET, close(2), True)
    assert out.open


def test_the_bar_it_comes_back_on_was_still_followed(follow: Follower) -> None:
    """The engine says nothing about a target the returning count's new reading does not have."""
    out = follow([QUIET, HIT], [False, True])
    assert decided(out) == (CountResolution.TARGET, close(2), True)


def test_back_and_undecided_it_goes_on_with_its_events(follow: Follower) -> None:
    out = follow(
        [QUIET, QUIET, QUIET, HIT],
        [False, True, True, True],
        {4: ScenarioEventType.TARGET_HIT},
    )
    assert decided(out) == (CountResolution.TARGET, close(4), False)


def test_a_count_ended_while_stored_was_not_followed(follow: Follower) -> None:
    out = follow([QUIET, BOTH], [True, False], {2: ScenarioEventType.INVALIDATED})
    assert decided(out) == (CountResolution.BROKEN, close(2), False)
    assert out.ended is ScenarioEnd.INVALIDATED
    out = follow([BROKE], [False], {1: ScenarioEventType.SUPERSEDED})
    assert decided(out) == (CountResolution.BROKEN, close(1), False)


def test_rows_from_before_it_was_kept_are_not_recorded(follow: Follower) -> None:
    old = replace(follow([HIT], [False]), resolution=None, resolved_at=None, resolved_away=None)
    assert count_observations([old]) == ([], {"not_recorded": 1})


def test_an_end_the_engine_reports_late_does_not_overrule_the_bar_that_decided(
    follow: Follower,
) -> None:
    """A count that is away ends at a search, which can come closes after the bar that did it."""
    out = follow(
        [QUIET, QUIET, HIT, BROKE],
        [False] * 4,
        {4: ScenarioEventType.INVALIDATED},
        skipped=frozenset({3}),
    )
    assert decided(out) == (CountResolution.TARGET, close(3), True)
    assert out.ended is ScenarioEnd.INVALIDATED


def test_a_target_that_moved_before_it_left_is_the_one_followed(follow: Follower) -> None:
    low, high = sorted((follow.price(150), follow.price(160)))
    far = (Zone(low, high, ("x",), 1.0, ()),)
    later = replace(follow.count, targets=far)
    there = [True, False, False]
    out = follow([QUIET, HIT, QUIET], there, later=later)
    assert decided(out) == (CountResolution.UNRESOLVED, None, None)
    out = follow([QUIET, HIT, (151.0, 140.0)], there, later=later)
    assert decided(out) == (CountResolution.TARGET, close(3), True)


def test_a_level_that_moved_before_it_left_is_the_one_followed(follow: Follower) -> None:
    moved = replace(follow.count.invalidation, price=follow.price(LEVEL + 5))
    later = replace(follow.count, invalidation=moved)
    out = follow([QUIET, (115.0, LEVEL + 4), QUIET], [True, False, False], later=later)
    assert decided(out) == (CountResolution.BROKEN, close(2), True)


def test_a_correction_zone_does_not_decide_the_target_the_count_was_shown_with(
    follow: Follower,
) -> None:
    hit = {3: ScenarioEventType.TARGET_HIT}
    out = follow([QUIET] * 3, [True] * 3, hit, payload={"correction": True})
    assert decided(out) == (CountResolution.UNRESOLVED, None, None)
    assert out.target_hit_at is None
    assert follow([QUIET] * 3, [True] * 3, hit).target_hit_at == close(3)


@pytest.mark.parametrize(
    ("bar", "expected"), [(BROKE, CountResolution.BROKEN), (HIT, CountResolution.TARGET)]
)
@pytest.mark.parametrize("stays", [True, False], ids=["stored", "leaves"])
def test_a_count_that_moved_on_is_still_judged_as_it_was_shown(
    follow: Follower, bar: tuple[float, float], expected: CountResolution, stays: bool
) -> None:
    moving = replace(follow, move_on=True)
    finished = replace(moving.count, in_progress=False)
    # The finished count's own events speak of other levels, and decide nothing.
    out = moving(
        [QUIET, bar, QUIET],
        [True, stays, stays],
        {2: ScenarioEventType.SUPERSEDED},
        later=finished,
    )
    assert decided(out) == (expected, close(2), not stays)


@pytest.mark.parametrize(
    "path",
    [[270, 245, 290], [270, 245, 195, 290]],
    ids=["straight", "below wave 4's level first"],
)
def test_a_count_that_went_on_to_wave_four_is_judged_by_its_wave_three(path: list[float]) -> None:
    """Through the search and `reconcile`: wave 3 is shown with its first target open at 285 and
    its level at 185, ends, and the count carries on as wave 4 under the same id."""
    default = WaveSettings()
    h = Harness(
        move_on_retrace=0.236,
        diagonals=default.diagonals,
        triangles=default.triangles,
        combinations=default.combinations,
    )
    tracker = ScenarioTracker(LIFECYCLE_T0, LIFECYCLE_T0 + 100 * STEP, shown=5, move_on=True)
    prices: list[float] = [100, 200, 185]
    shown = None
    for n, extreme in enumerate(path):
        if n:
            prices.append(path[n - 1])
        written = h.run(prices, provisional=extreme, as_of_offset=0).write
        current = h.current()
        if shown is None:
            shown = h.find([100, 200, 185, 270])
            assert shown is not None
            assert (shown.rank, shown.invalidation.price, shown.targets[0].low) == (1, 185, 285)
        elif n == 1:
            moved = next(s for s in current if s.id == shown.id)
            assert (moved.position, moved.invalidation.price) == ("wave 4 in progress", 200)
        rows = bar_rows(prices)
        kind = PivotKind.LOW if len(prices) % 2 == 0 else PivotKind.HIGH
        rows += bar_rows([extreme], kind)
        result = WaveResult(
            "i",
            Timeframe.H4,
            LIFECYCLE_T0 + len(rows) * STEP,
            "searched",
            "",
            False,
            False,
            tuple(current),
            tuple(written.events),
        )
        by_id = {s.id: s for s in current}
        tracker.observe(
            result,
            cast(ScenarioStore, SimpleNamespace(get=by_id.get)),
            bars_of(rows),
            InvalidationTrigger.TRADE_THROUGH,
        )
    assert shown is not None
    assert tracker.records[shown.id].resolution is CountResolution.TARGET


def test_a_later_waves_zone_is_not_the_target_the_count_was_shown_with(follow: Follower) -> None:
    moving = replace(follow, move_on=True)
    prices = [100, 110, 104, 125, 120]
    low, high = sorted((follow.price(114), follow.price(116)))
    wave_four = snapshot(
        Pattern.IMPULSE,
        follow.direction,
        prices if follow.direction is Direction.UP else [MIRROR - p for p in prices],
        targets=(Zone(low, high, ("x",), 1.0, ()),),
        scenario_id="c",
    )
    out = moving(
        [(124.0, 120.0), (124.0, 114.0)],
        [True, True],
        {2: ScenarioEventType.TARGET_HIT},
        later=wave_four,
    )
    assert decided(out) == (CountResolution.UNRESOLVED, None, None)
