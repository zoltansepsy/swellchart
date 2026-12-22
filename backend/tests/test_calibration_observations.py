"""Which plans and counts are observations, and what each says."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

from swellchart.backtest.metrics import scenario_stats
from swellchart.backtest.model import ScenarioOutcome, TradeResult
from swellchart.calibration.observations import (
    count_observations,
    plan_observations,
    reliability,
)
from swellchart.domain import (
    Degree,
    Direction,
    Pattern,
    ScenarioEnd,
    Timeframe,
    TradeOutcome,
)
from tests.calibration_fakes import at, observation
from tests.test_backtest_simulate import trade

SHOWN = at(2024, 3, 1)
H = timedelta(hours=1)


def count(
    target: int | None = None,
    invalidated: int | None = None,
    ended: int | None = None,
    *,
    open_: bool = False,
    open_target: bool | None = True,
    sid: str = "s",
) -> ScenarioOutcome:
    def when(hours: int | None) -> object:
        return None if hours is None else SHOWN + hours * H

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
        when(target),  # type: ignore[arg-type]
        when(invalidated),  # type: ignore[arg-type]
        None,
        None if ended is None else ScenarioEnd.SUPERSEDED,
        when(ended),  # type: ignore[arg-type]
        open_,
        open_target,
    )


def test_every_count_ending() -> None:
    cases = {
        "target": count(2, open_=True),
        "target_then_invalidated": count(2, 3, 3),
        "invalidated": count(None, 2, 2),
        "tie": count(2, 2, 2),
        "superseded": count(None, None, 5),
    }
    found, excluded = count_observations([replace(s, scenario_id=k) for k, s in cases.items()])
    assert not excluded
    assert {o.key: (o.hit, o.resolved_at - SHOWN) for o in found} == {
        "target": (True, 2 * H),
        "target_then_invalidated": (True, 2 * H),
        "invalidated": (False, 2 * H),
        "tie": (False, 2 * H),
        "superseded": (False, 5 * H),
    }
    # The chunk that recorded it is the year it was created in.
    assert {o.year for o in found} == {2023}
    assert {o.made_at for o in found} == {SHOWN}


def test_counts_that_cannot_tell_are_left_out_by_reason() -> None:
    found, excluded = count_observations(
        [
            count(2, open_target=None),
            count(2, open_target=False),
            count(0),
            count(-1),
            count(open_=True),
            count(),
        ]
    )
    assert not found
    assert excluded == {
        "not_recorded": 1,
        "no_open_target": 1,
        "target_before_shown": 2,
        "unresolved": 2,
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
    counts = [count(2, sid="a"), count(None, 2, 2, sid="b"), count(None, None, 3, sid="c")]
    found = reliability(*count_observations(counts))
    stats = scenario_stats(counts)
    assert (found.n, found.hits) == (stats.resolved, stats.target_first)


def test_bin_edges() -> None:
    data = [observation(c, c > 0.5) for c in (0.0, 0.05, 0.0999, 1.0)]
    found = reliability(*(data, count_observations([])[1]))
    assert [(b.low, b.high, b.n, b.hits) for b in found.bins] == [
        (0.0, 0.05, 1, 0),
        (0.05, 0.1, 2, 0),
        (0.95, 1.0, 1, 1),
    ]
    assert list(found.by_timeframe) == [Timeframe.H1]
