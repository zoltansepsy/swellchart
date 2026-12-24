"""Which plans and counts are observations, and what each says."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

from swellchart.backtest.metrics import scenario_stats
from swellchart.backtest.model import ScenarioOutcome, TradeResult
from swellchart.backtest.simulate import planned_trades
from swellchart.calibration.observations import (
    count_observations,
    plan_observations,
    reliability,
)
from swellchart.domain import (
    CountResolution,
    Degree,
    Direction,
    Pattern,
    ScenarioEnd,
    SetupType,
    Timeframe,
    TradeOutcome,
)
from swellchart.planner.store import MemoryPlanStore
from tests.calibration_fakes import at, observation
from tests.conftest import TRADER_ID
from tests.plan_fakes import thrust_draft
from tests.test_backtest_simulate import trade

SHOWN = at(2024, 3, 1)
H = timedelta(hours=1)


def count(
    resolution: CountResolution | None = CountResolution.UNRESOLVED,
    after: int | None = None,
    *,
    away: bool = False,
    open_target: bool | None = True,
    sid: str = "s",
) -> ScenarioOutcome:
    return ScenarioOutcome(
        sid,
        Timeframe.H1,
        Degree.MINOR,
        Pattern.IMPULSE,
        Direction.UP,
        at(2023, 12, 31),
        SHOWN,
        0.4,
        1,
        None,
        None,
        None,
        None,
        None,
        False,
        open_target,
        resolution,
        None if after is None else SHOWN + after * H,
        None if after is None else away,
    )


def test_every_way_a_count_resolves() -> None:
    cases = {
        "target": count(CountResolution.TARGET, 2),
        "broken": count(CountResolution.BROKEN, 3),
        "followed_to_target": count(CountResolution.TARGET, 4, away=True),
        "followed_to_a_break": count(CountResolution.BROKEN, 5, away=True),
    }
    found, excluded = count_observations([replace(s, scenario_id=k) for k, s in cases.items()])
    assert not excluded
    assert {o.key: (o.hit, o.resolved_at - SHOWN, o.away) for o in found} == {
        "target": (True, 2 * H, False),
        "broken": (False, 3 * H, False),
        "followed_to_target": (True, 4 * H, True),
        "followed_to_a_break": (False, 5 * H, True),
    }
    # The chunk that recorded it is the year it was created in.
    assert {o.year for o in found} == {2023}
    assert {o.made_at for o in found} == {SHOWN}


def test_counts_that_cannot_tell_are_left_out_by_reason() -> None:
    found, excluded = count_observations(
        [
            count(CountResolution.TARGET, 2, open_target=None),
            count(CountResolution.TARGET, 2, open_target=False),
            replace(count(), target_hit_at=SHOWN),
            replace(count(), target_hit_at=SHOWN - H),
            count(None),  # recorded before the backtest kept it
            count(),
        ]
    )
    assert not found
    assert excluded == {
        "not_recorded": 2,
        "no_open_target": 1,
        "target_before_shown": 2,
        "unresolved": 1,
    }


def test_plans_are_the_closed_ones() -> None:
    made = at(2024, 3, 1)

    def result(outcome: TradeOutcome) -> TradeResult:
        closed = outcome in (TradeOutcome.TARGET, TradeOutcome.STOP)
        exit_at = made + 3 * H if closed else None
        return TradeResult(
            trade(made_at=made), outcome, made, exit_at, None, None, None, None, None
        )

    results = [result(o) for o in TradeOutcome]
    found, excluded = plan_observations(results)
    assert [o.hit for o in found] == [True, False]
    assert excluded == {"missed": 1, "expired": 1, "open": 1, "unknown": 1}
    assert all(o.year == 2024 and o.key == "1" for o in found)


def test_reliability_agrees_with_the_report() -> None:
    """For counts that were never dropped, the two say the same."""
    counts = [
        replace(count(CountResolution.TARGET, 2, sid="a"), target_hit_at=SHOWN + 2 * H),
        replace(
            count(CountResolution.BROKEN, 2, sid="b"),
            invalidated_at=SHOWN + 2 * H,
            ended=ScenarioEnd.INVALIDATED,
        ),
        replace(count(CountResolution.BROKEN, 3, sid="c"), ended=ScenarioEnd.SUPERSEDED),
    ]
    found = reliability(*count_observations(counts))
    stats = scenario_stats(counts)
    assert (found.n, found.hits) == (stats.resolved, stats.target_first)


def test_bin_edges() -> None:
    data = [observation(c, c > 0.5) for c in (0.0, 0.04, 0.0599, 1.0)]
    found = reliability(*(data, count_observations([])[1]))
    assert [(b.low, b.high, b.n, b.hits) for b in found.bins] == [
        (0.0, 0.02, 1, 0),
        (0.04, 0.06, 2, 0),
        (0.98, 1.0, 1, 1),
    ]
    assert list(found.by_timeframe) == [Timeframe.H1]


def test_a_thrust_plan_is_an_observation_like_any_other_as_it_was_made() -> None:
    d = thrust_draft()
    plans = MemoryPlanStore(clock=lambda: d.as_of)
    plans.apply(TRADER_ID, [], [d], d.as_of, None)
    (made,) = planned_trades(list(plans.plans.values()), None)
    assert made.setup_type is SetupType.TRIANGLE_THRUST
    assert (made.confidence, made.rr_planned) == (d.scenario.relative_confidence, d.rr_tp1)
    exit_at = d.as_of + 3 * H
    results = [
        TradeResult(made, TradeOutcome.TARGET, d.as_of, exit_at, None, None, None, None, None),
        TradeResult(made, TradeOutcome.EXPIRED, None, None, None, None, None, None, None),
    ]
    (found,), excluded = plan_observations(results)
    assert (found.hit, found.confidence, found.made_at, found.resolved_at) == (
        True,
        d.scenario.relative_confidence,
        d.as_of,
        exit_at,
    )
    assert excluded == {"expired": 1}
