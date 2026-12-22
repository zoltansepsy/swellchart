"""A count that leaves the stored set is followed on by price (`replay.ScenarioTracker`), so what a
calibration calls a hit or a miss is decided by price alone, and never by data that came later."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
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
    ScenarioEnd,
    ScenarioEventType,
    Timeframe,
)
from swellchart.waves.lifecycle import EventRow
from swellchart.waves.position import Zone
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.step import WaveResult
from swellchart.waves.store import ScenarioStore
from tests.plan_fakes import HOUR, T0, snapshot

FIRST = T0 + 10 * HOUR  # the close the count is created and first shown at
COUNT = snapshot(
    Pattern.IMPULSE,
    Direction.UP,
    [100, 110, 104, 112],
    targets=(Zone(130, 140, ("x",), 1.0, ()),),
    scenario_id="c",
)
LEVEL = COUNT.invalidation.price
QUIET = (115.0, 111.0)
HIT = (131.0, 120.0)
BROKE = (115.0, LEVEL - 1)
BOTH = (131.0, LEVEL - 1)


class Store:
    def get(self, scenario_id: str) -> Snapshot:
        return COUNT


def close(n: int) -> datetime:
    return FIRST + n * HOUR


def follow(
    bars: Sequence[tuple[float, float]],
    present: Sequence[bool],
    events: dict[int, ScenarioEventType] | None = None,
    skipped: frozenset[int] = frozenset(),  # closes the waves step did not run
) -> ScenarioOutcome:
    """The count is created at close 0; `bars[i]` and `present[i]` are close i + 1."""
    tracker = ScenarioTracker(T0, T0 + 1000 * HOUR, shown=5)
    rows: list[dict[str, object]] = []
    for n, ((high, low), there) in enumerate(zip([QUIET, *bars], [True, *present], strict=True)):
        rows.append(
            {"ts_open": close(n) - HOUR, "o": low, "h": high, "l": low, "c": (high + low) / 2}
        )
        kind = ScenarioEventType.CREATED if n == 0 else (events or {}).get(n)
        result = WaveResult(
            "i",
            Timeframe.H1,
            close(n),
            "skipped" if n in skipped else "searched",
            "",
            False,
            False,
            (COUNT,) if there else (),
            () if kind is None else (EventRow("c", close(n), kind, {}),),
        )
        tracker.observe(
            result,
            cast(ScenarioStore, Store()),
            pl.DataFrame(rows),
            InvalidationTrigger.TRADE_THROUGH,
        )
    (out,) = tracker.outcomes({"c"} if present[-1] else set())
    return out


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
    bar: tuple[float, float], expected: CountResolution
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


def test_the_bar_it_left_on_counts() -> None:
    assert decided(follow([HIT, QUIET], [False, False])) == (CountResolution.TARGET, close(1), True)


def test_neither_before_the_replay_ends_is_unresolved() -> None:
    out = follow([QUIET] * 3, [False] * 3)
    assert decided(out) == (CountResolution.UNRESOLVED, None, None)
    observations, excluded = count_observations([out])
    assert (observations, excluded["unresolved"]) == ([], 1)


@pytest.mark.parametrize("events", [None, {4: ScenarioEventType.TARGET_HIT}])
def test_a_count_that_comes_back_keeps_what_price_decided_while_it_was_away(
    events: dict[int, ScenarioEventType] | None,
) -> None:
    out = follow([QUIET, HIT, QUIET, QUIET], [False, False, False, True], events)
    assert decided(out) == (CountResolution.TARGET, close(2), True)
    assert out.open


def test_the_bar_it_comes_back_on_was_still_followed() -> None:
    """The engine says nothing about a target the returning count's new reading does not have."""
    out = follow([QUIET, HIT], [False, True])
    assert decided(out) == (CountResolution.TARGET, close(2), True)


def test_back_and_undecided_it_goes_on_with_its_events() -> None:
    out = follow(
        [QUIET, QUIET, QUIET, HIT],
        [False, True, True, True],
        {4: ScenarioEventType.TARGET_HIT},
    )
    assert decided(out) == (CountResolution.TARGET, close(4), False)


def test_a_count_ended_while_stored_was_not_followed() -> None:
    out = follow([QUIET, BOTH], [True, False], {2: ScenarioEventType.INVALIDATED})
    assert decided(out) == (CountResolution.BROKEN, close(2), False)
    assert out.ended is ScenarioEnd.INVALIDATED
    out = follow([BROKE], [False], {1: ScenarioEventType.SUPERSEDED})
    assert decided(out) == (CountResolution.BROKEN, close(1), False)


def test_rows_from_before_it_was_kept_are_not_recorded() -> None:
    old = replace(follow([HIT], [False]), resolution=None, resolved_at=None, resolved_away=None)
    assert count_observations([old]) == ([], {"not_recorded": 1})


def test_an_end_the_engine_reports_late_does_not_overrule_the_bar_that_decided() -> None:
    """A count that is away ends at a search, which can come closes after the bar that did it."""
    out = follow(
        [QUIET, QUIET, HIT, BROKE],
        [False] * 4,
        {4: ScenarioEventType.INVALIDATED},
        skipped=frozenset({3}),
    )
    assert decided(out) == (CountResolution.TARGET, close(3), True)
    assert out.ended is ScenarioEnd.INVALIDATED
