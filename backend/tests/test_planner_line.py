"""A triangle's B-D line as an entry, and a plan read at a later bar."""

from __future__ import annotations

import math
from datetime import datetime

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.domain import Direction, Side
from swellchart.planner.line import BreakLine
from swellchart.planner.plans import (
    PlanDraft,
    _moved,
    clamp_bar,
    draft_at,
    net_reward_to_risk,
    order_end,
)
from swellchart.settings import PriceScale
from tests.plan_fakes import (
    HOUR,
    T0,
    THRUST_AS_OF,
    draft,
    plan,
    thrust_draft,
    thrust_setup,
    thrust_setups,
    triangle,
)

B, D = T0 + 20 * HOUR, T0 + 40 * HOUR


def line(up: bool, scale: PriceScale) -> BreakLine:
    b, d = (107.0, 105.0) if up else (103.0, 105.0)
    widest = math.log(1.1) if scale == "log" else 10.0
    return BreakLine(scale, up, B, b, D, d, 0.01, widest)


@pytest.mark.parametrize("up", [True, False])
def test_level_and_target_in_a_linear_scale(up: bool) -> None:
    sign = 1 if up else -1
    b, d = (107.0, 105.0) if up else (103.0, 105.0)
    found = line(up, "linear")
    assert found.level(B) == pytest.approx(b + sign * 0.01)
    assert found.level(D + 20 * HOUR) == pytest.approx(d + (d - b) + sign * 0.01)
    assert found.target(D) == pytest.approx(d + sign * 10.01)


@pytest.mark.parametrize("up", [True, False])
def test_level_and_target_in_a_log_scale(up: bool) -> None:
    sign = 1 if up else -1
    b, d = (107.0, 105.0) if up else (103.0, 105.0)
    found = line(up, "log")
    expected = math.exp(math.log(d) + (math.log(d) - math.log(b)) / 2) + sign * 0.01
    assert found.level(D + 10 * HOUR) == pytest.approx(expected)
    assert found.target(D + 10 * HOUR) == pytest.approx(expected * 1.1**sign)


def test_reached_reads_the_bars_own_level() -> None:
    up, down = line(True, "linear"), line(False, "linear")
    assert up.reached(105.01, 90, D)
    assert not up.reached(105.0, 90, D)
    assert up.reached(104.01, 90, D + 10 * HOUR)
    assert down.reached(120, 104.99, D)
    assert not down.reached(120, 105.0, D)


@pytest.mark.parametrize("direction", [Direction.DOWN, Direction.UP])
def test_a_later_bar_has_its_own_levels_at_the_same_size(direction: Direction) -> None:
    d = thrust_draft(
        thrust_setup(direction), last_close=103 if direction is Direction.DOWN else 107
    )
    long = direction is Direction.DOWN
    assert d.side is (Side.LONG if long else Side.SHORT)
    later = draft_at(d, THRUST_AS_OF + 5 * HOUR)
    step = -0.5 if long else 0.5
    assert later.entry.price.perp == pytest.approx(d.entry.price.perp + step)
    assert later.targets[0].low.perp == later.targets[0].high.perp
    assert later.targets[0].low.perp == pytest.approx(d.targets[0].low.perp + step)
    assert later.stop == d.stop
    assert (later.sizing.qty, later.sizing.leverage) == (d.sizing.qty, d.sizing.leverage)
    assert later.sizing.risk_usd < d.sizing.risk_usd
    assert later.rr_tp1 == later.targets[0].rr > d.rr_tp1
    assert later.sizing.notional_usd == pytest.approx(d.sizing.qty * later.entry.price.perp)
    assert later.sizing.margin_usd == pytest.approx(later.sizing.notional_usd / d.sizing.leverage)
    assert later.expires_at == d.expires_at
    assert d.sizing.funding_estimate_usd != 0
    assert later.sizing.funding_estimate_usd == pytest.approx(
        d.sizing.funding_estimate_usd * later.sizing.notional_usd / d.sizing.notional_usd
    )
    assert later.sizing.funding_estimate_usd != d.sizing.funding_estimate_usd


def test_the_arithmetic_gives_the_draft_itself_for_its_own_bar() -> None:
    d = thrust_draft()
    again = _moved(d, d.as_of)
    assert (again.entry, again.targets, again.rr_tp1) == (d.entry, d.targets, d.rr_tp1)
    for name in ("notional_usd", "margin_usd", "liquidation_price", "risk_usd", "fees_usd"):
        assert getattr(again.sizing, name) == pytest.approx(getattr(d.sizing, name))
    assert again.sizing.funding_estimate_usd == pytest.approx(d.sizing.funding_estimate_usd)


def test_a_fixed_entry_is_the_same_draft_at_every_bar() -> None:
    d = draft()
    assert draft_at(d, d.as_of + 5 * HOUR) is d


def test_bars_outside_the_plans_life_are_clamped() -> None:
    d = thrust_draft()
    assert clamp_bar(d, T0) == d.as_of
    assert clamp_bar(d, d.expires_at + 10 * HOUR) == order_end(d) - HOUR
    assert draft_at(d, T0) is d
    assert draft_at(d, d.expires_at + 10 * HOUR) == draft_at(d, order_end(d) - HOUR)


def _unrounded_rr(d: PlanDraft, bar: datetime) -> float:
    """Reward to risk at the bar's level before rounding to ticks."""
    moving = d.entry.moving
    assert moving is not None
    basis = d.basis.value
    return net_reward_to_risk(
        moving.line.level(bar) + basis,
        d.stop.perp,
        moving.line.target(bar) + basis,
        moving.fee_per_side,
        moving.slippage,
    )


def _check_never_worse(d: PlanDraft) -> None:
    before = d
    bar = d.as_of + HOUR
    long = d.side is Side.LONG
    tick = 0.1
    while bar < order_end(d):
        now = draft_at(d, bar)
        moved = now.entry.price.perp - before.entry.price.perp
        assert moved <= tick / 10 if long else moved >= -tick / 10
        assert now.sizing.risk_usd <= before.sizing.risk_usd + d.sizing.qty * tick
        # Rounding to ticks moves a large ratio by more than a bar of the line does.
        assert _unrounded_rr(d, bar) >= _unrounded_rr(d, bar - HOUR) - 1e-9
        before, bar = now, bar + HOUR


@settings(max_examples=60, deadline=None, derandomize=True)
@given(
    fall=st.floats(0, 3.5),
    direction=st.sampled_from([Direction.UP, Direction.DOWN]),
    scale=st.sampled_from(["linear", "log"]),
)
def test_while_d_stays_within_b_the_plan_never_gets_worse(
    fall: float, direction: Direction, scale: PriceScale
) -> None:
    prices = [110, 100, 107, 101, 107 - fall, 101.5]
    if direction is Direction.UP:
        prices = [210 - p for p in prices]
    s = triangle(direction, prices, scale=scale)
    last = 101.6 if direction is Direction.DOWN else 108.4
    found = thrust_setups(s, last_close=last)
    if not found:
        return
    made = plan(found[0], as_of=THRUST_AS_OF, last_close=last)
    if isinstance(made, PlanDraft):  # a wide triangle's reward to risk can be too low
        _check_never_worse(made)
