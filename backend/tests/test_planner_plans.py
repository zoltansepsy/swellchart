"""The per-user plan: basis, tick rounding, filters, stop, targets, sizing and warnings."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from swellchart.domain import (
    Direction,
    EntryKind,
    GapKind,
    GapTier,
    Pattern,
    ScenarioStatus,
    Side,
    Timeframe,
)
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP
from swellchart.planner.plans import (
    Basis,
    PlanDraft,
    PlanSizing,
    Skip,
    atr_value,
    make_plan,
    net_reward_to_risk,
    opposing,
    order_end,
    perp_basis,
    to_tick,
)
from swellchart.planner.sizing import SizingInputs, size_position, stop_price
from swellchart.waves.position import Zone
from swellchart.waves.refs import GapLevel, RawGap
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.trees import Conflict
from tests.plan_fakes import (
    HOUR,
    T0,
    THRUST_AS_OF,
    bars,
    context,
    draft,
    flat_rows,
    long_setup,
    minutes,
    plan,
    risk,
    snapshot,
    thrust_context,
    thrust_draft,
    thrust_setup,
    thrust_setups,
    triangle,
)

END = T0 + 40 * HOUR


def test_the_basis_is_the_newest_common_minute() -> None:
    perp = minutes([110, 111, 112], END)
    spot = minutes([100, 100.5, 101], END)
    basis = perp_basis(perp, spot)
    assert basis == Basis(11.0, END)
    shorter = minutes([100.5, 101], END)
    assert perp_basis(perp, shorter) == Basis(11.0, END)


def test_a_spike_minute_is_not_a_basis() -> None:
    perp = minutes([110, 111, 500], END, spikes=[2])
    spot = minutes([100, 100.5, 101], END)
    assert perp_basis(perp, spot) == Basis(10.5, END - timedelta(minutes=1))


def test_no_common_minute_has_no_basis() -> None:
    assert perp_basis(minutes([1, 2], END), minutes([1, 2], END - timedelta(hours=1))) is None


def test_atr_is_the_last_value() -> None:
    frame = bars([(100 + i, 101 + i, 99 + i, 100.5 + i) for i in range(30)])
    value = atr_value(frame, 14)
    assert value is not None
    assert 1.9 < value < 2.1
    assert atr_value(bars([]), 14) is None
    assert atr_value(bars(flat_rows(100, 3)), 14) is None


@pytest.mark.parametrize(
    ("x", "mode", "expected"),
    [
        (116.04, "nearest", 116.0),
        (116.05, "nearest", 116.1),
        (116.01, "up", 116.1),
        (116.0, "up", 116.0),
        (116.09, "down", 116.0),
        (116.1, "down", 116.1),
        (0.1 + 0.2, "up", 0.3),  # 0.30000000000000004 must not become 0.4
        (0.3 - 1e-12, "down", 0.3),
    ],
)
def test_to_tick(x: float, mode: str, expected: float) -> None:
    assert to_tick(x, Decimal("0.1"), mode) == expected  # type: ignore[arg-type]


def test_net_reward_to_risk() -> None:
    assert net_reward_to_risk(100, 95, 112, 0.0005, 0.0002) == pytest.approx(2.32026, abs=1e-4)


def test_both_prices_are_kept_and_the_stop_is_buffered() -> None:
    d = draft(basis=Basis(12.3, END), atr=2.0)
    assert d.entry.price.perp == 116.1
    assert d.entry.price.spot == pytest.approx(103.8)
    assert d.entry.zone is not None
    assert d.invalidation.perp == pytest.approx(112.3)
    assert d.invalidation.spot == 100.0
    expected = stop_price(
        Side.LONG, 112.3, 2.0, atr_multiple=0.25, min_pct=0.001, tick_size=Decimal("0.1")
    )
    assert d.stop.perp == expected == 111.8
    assert d.stop.spot == pytest.approx(111.8 - 12.3)
    assert d.targets[0].low.perp == pytest.approx(126.1)
    assert d.basis.value == 12.3
    assert d.instrument == "BTCUSDT@bybit-perp"
    assert d.analysis_instrument == "BTCUSDT@binance-spot"


def test_without_atr_the_percent_minimum_applies() -> None:
    d = draft(atr=None)
    assert d.stop.perp == stop_price(
        Side.LONG, 100.0, 0.0, atr_multiple=0.25, min_pct=0.001, tick_size=Decimal("0.1")
    )
    assert d.stop.perp == 99.9


def test_the_confidence_floor_is_inclusive() -> None:
    assert plan(long_setup(confidence=0.049)) == Skip(long_setup(confidence=0.049), "confidence")
    assert isinstance(plan(long_setup(confidence=0.05)), PlanDraft)
    assert isinstance(plan(long_setup(confidence=0.05 - 1e-12)), PlanDraft)  # float noise


def test_reward_to_risk_below_the_minimum_is_skipped() -> None:
    setup = long_setup(zones=(Zone(113.82, 114.5, ("x",), 1.0),))
    d = draft(setup)
    exact = risk(account_equity_usd=10_000, min_reward_to_risk=d.rr_tp1)
    assert isinstance(make_plan(setup, exact, 10_000, context()), PlanDraft)
    higher = risk(account_equity_usd=10_000, min_reward_to_risk=d.rr_tp1 + 0.001)
    result = make_plan(setup, higher, 10_000, context())
    assert isinstance(result, Skip)
    assert result.reason == "reward_to_risk"


def parent(
    confidence: float,
    direction: Direction,
    *,
    rank: int = 1,
    prices: Sequence[float] | None = None,
) -> Snapshot:
    prices = prices or ([100, 130, 110] if direction is Direction.UP else [130, 100, 120])
    return snapshot(
        Pattern.IMPULSE,
        direction,
        prices,
        tf=Timeframe.H4,
        confidence=confidence,
        rank=rank,
        scenario_id=f"p{rank}",
    )


def test_an_opposing_parent_count_is_dropped_unless_counter_trend_is_on() -> None:
    # an up impulse in wave 2 has its next move down: opposes a long
    opp = parent(0.6, Direction.UP)
    found = opposing([opp], Side.LONG, 0.5)
    assert found is not None
    assert (found.share, found.leading) == (1.0, opp)
    result = plan(parent=(opp,))
    assert isinstance(result, Skip)
    assert result.reason == "opposing"
    allowed = make_plan(
        long_setup(),
        risk(account_equity_usd=10_000, propose_counter_trend=True),
        10_000,
        context(parent=(opp,)),
    )
    assert isinstance(allowed, PlanDraft)
    assert allowed.counter_trend
    assert [w.code for w in allowed.warnings].count("counter_trend") == 1
    assert allowed.warnings[0].message == (
        "Against the 4h counts: 100% of their likelihood points down, led by p1 (impulse, 60%)"
    )


def test_a_single_parent_count_holds_all_of_the_likelihood() -> None:
    found = opposing([parent(0.05, Direction.UP)], Side.LONG, 0.5)
    assert found is not None
    assert found.share == 1.0
    assert opposing([parent(0.9, Direction.DOWN)], Side.LONG, 0.5) is None  # moves up in wave 2...
    assert isinstance(plan(parent=()), PlanDraft)  # no parent timeframe (1w): nothing opposes


def test_the_opposing_counts_add_up_and_the_best_ranked_leads() -> None:
    against = [parent(0.2, Direction.UP, rank=r) for r in (3, 2, 4)]
    other = parent(0.4, Direction.DOWN, rank=1)
    found = opposing([other, *against], Side.LONG, 0.5)
    assert found is not None
    assert found.share == pytest.approx(0.6)
    assert found.leading.rank == 2


def test_exactly_at_the_limit_is_not_opposed() -> None:
    half = [parent(0.1, Direction.UP, rank=r) for r in (1, 2, 3)]
    rest = [parent(0.1, Direction.DOWN, rank=r) for r in (4, 5, 6)]
    assert opposing([*half, *rest], Side.LONG, 0.5) is None
    assert isinstance(plan(parent=(*half, *rest)), PlanDraft)


def test_a_share_at_the_limit_is_not_pushed_over_by_float_noise() -> None:
    against = [parent(c, Direction.UP, rank=r) for r, c in ((1, 0.1), (2, 0.2))]
    other = parent(0.3, Direction.DOWN, rank=3)
    assert math.fsum([0.1, 0.2]) / math.fsum([0.1, 0.2, 0.3]) > 0.5  # by one bit
    assert opposing([*against, other], Side.LONG, 0.5) is None


def test_a_parent_set_that_does_not_sum_to_one_is_normalised() -> None:
    found = opposing(
        [parent(0.03, Direction.UP, rank=1), parent(0.01, Direction.DOWN, rank=2)],
        Side.LONG,
        0.5,
    )
    assert found is not None
    assert found.share == pytest.approx(0.75)


def test_targets_behind_the_entry_are_dropped() -> None:
    setup = long_setup(zones=(Zone(100.5, 101.0, ("x",), 1.0), Zone(113.82, 114.5, ("y",), 1.0)))
    d = draft(setup)
    assert len(d.targets) == 1
    assert d.targets[0].basis == ("y",)
    only_behind = long_setup(zones=(Zone(100.5, 101.0, ("x",), 1.0),))
    result = plan(only_behind)
    assert isinstance(result, Skip)
    assert result.reason == "no_targets"


def test_a_zone_a_negative_basis_takes_to_or_below_zero_is_no_target() -> None:
    zones = (
        Zone(100.0, 104.0, ("kept",), 1.0),
        Zone(50.0, 60.0, ("to zero",), 1.0),
        Zone(20.0, 30.0, ("below zero",), 1.0),
    )
    s = snapshot(Pattern.ZIGZAG, Direction.DOWN, [130, 110, 120, 118])
    setup = replace(
        long_setup(),
        scenario=s,
        side=Side.SHORT,
        entry=116.0,
        entry_zone=None,
        entry_kind=EntryKind.STOP,
        stop_level=120.0,
        targets=zones,
    )
    d = draft(setup, basis=Basis(-50.0, END), last_close=117.0)
    assert [t.basis for t in d.targets] == [("kept",)]


def test_a_tiny_account_cannot_meet_the_minimum_order() -> None:
    result = make_plan(long_setup(), risk(account_equity_usd=10), 10, context())
    assert isinstance(result, Skip)
    assert result.reason == "below_min_order"


def test_a_stop_not_below_the_entry_is_skipped() -> None:
    result = plan(long_setup(entry=99.5))
    assert isinstance(result, Skip)
    assert result.reason == "stop_side"


def gap_at(price: float, gap_id: int = 7) -> GapLevel:
    raw = RawGap(gap_id, 1, GapKind.CME_SESSION, GapTier.PRIMARY, None, T0, None, price, None, None)
    return GapLevel(raw, price, None, None, False, f"CME gap fill target (gap {gap_id})")


def gap_warnings(d: PlanDraft) -> list[str]:
    return [w.message for w in d.warnings if w.code == "gap_beyond_invalidation"]


def test_an_open_gap_beyond_the_stop_level_warns_at_the_perpetual_price() -> None:
    d = draft(gap_levels=(gap_at(99.6),), gap_warning_pct=0.01, basis=Basis(12.3, END))
    (message,) = gap_warnings(d)
    assert "111.9" in message
    assert "0.4%" in message
    assert "stop" in message
    # a gap that has been filled since is not warned about
    gone = draft(gap_levels=(gap_at(99.6),), gap_warning_pct=0.01, open_gaps=frozenset())
    assert gap_warnings(gone) == []
    still = draft(gap_levels=(gap_at(99.6),), gap_warning_pct=0.01, open_gaps=frozenset({7}))
    assert len(gap_warnings(still)) == 1
    # one farther than the warning distance is not
    assert gap_warnings(draft(gap_levels=(gap_at(95.0),), gap_warning_pct=0.01)) == []


def test_the_gap_warning_is_measured_from_the_stop_of_a_wave_3_stop_setup() -> None:
    # The count is in wave 3 (hard level 104, end of wave 2) but the plan's stop is beyond the
    # start of wave 1 (100): the gap just below 100 is warned about, the one between entry and the
    # stop (103.5) is not.
    stop = long_setup(
        kind=EntryKind.STOP,
        entry=106.1,
        stop_level=100.0,
        zones=(Zone(120.0, 121.0, ("x",), 1.0),),
    )
    d = draft(
        stop,
        gap_levels=(gap_at(99.5, 1), gap_at(103.5, 2)),
        gap_warning_pct=0.01,
        open_gaps=frozenset({1, 2}),
    )
    (message,) = gap_warnings(d)
    assert "gap 1" in message
    assert "gap 2" not in message


def test_the_gap_warning_of_a_limit_setup_follows_its_stop_level_on_the_far_side() -> None:
    d = draft(gap_levels=(gap_at(99.5, 1), gap_at(103.5, 2)), gap_warning_pct=0.01)
    (message,) = gap_warnings(d)
    assert "gap 1" in message
    # a long's stop is below: a gap above the stop level is never beyond it
    assert gap_warnings(draft(gap_levels=(gap_at(100.5, 3),), gap_warning_pct=0.01)) == []


def conflict(high: Timeframe, low: Timeframe) -> Conflict:
    return Conflict(high, low, "h", "l", Direction.UP, Direction.DOWN, "top", "a summary")


def test_a_conflict_on_the_plans_timeframe_warns() -> None:
    d = draft(conflicts=(conflict(Timeframe.H4, Timeframe.H1),))
    assert [w.message for w in d.warnings if w.code == "conflicting_timeframe"] == ["a summary"]
    elsewhere = draft(conflicts=(conflict(Timeframe.W1, Timeframe.D1),))
    assert all(w.code != "conflicting_timeframe" for w in elsewhere.warnings)


def test_a_missing_funding_rate_is_assumed() -> None:
    d = draft(funding_rate=None)
    assert any(w.code == "funding_rate_assumed" for w in d.warnings)
    assert all(w.code != "funding_rate_assumed" for w in draft(funding_rate=0.0001).warnings)


def test_a_limit_is_armed_when_the_last_close_is_already_in() -> None:
    assert draft(last_close=103.0).armed_on_creation
    assert draft(last_close=103.8).armed_on_creation
    assert not draft(last_close=104.0).armed_on_creation
    stop = long_setup(kind=EntryKind.STOP, entry=106.01, zones=(Zone(120.0, 121.0, ("x",), 1.0),))
    assert not draft(stop, last_close=100.0).armed_on_creation


def test_the_plan_expires_after_its_bar_limit() -> None:
    assert draft().expires_at == END + timedelta(hours=20)
    d = make_plan(
        long_setup(), risk(account_equity_usd=10_000, plan_expiry_bars=5), 10_000, context()
    )
    assert isinstance(d, PlanDraft)
    assert d.expires_at == END + timedelta(hours=5)


def test_scenario_status_does_not_change_the_plan() -> None:
    setup = long_setup()
    candidate = replace(setup, scenario=replace(setup.scenario, status=ScenarioStatus.CANDIDATE))
    assert isinstance(plan(candidate), PlanDraft)


def test_the_counter_trend_warning_writes_the_patterns_name_in_words() -> None:
    opp = snapshot(
        Pattern.CONTRACTING_TRIANGLE,
        Direction.UP,
        [100, 130, 110],
        tf=Timeframe.H4,
        confidence=0.6,
        rank=1,
        scenario_id="p1",
    )
    allowed = make_plan(
        long_setup(),
        risk(account_equity_usd=10_000, propose_counter_trend=True),
        10_000,
        context(parent=(opp,)),
    )
    assert isinstance(allowed, PlanDraft)
    assert "(contracting triangle, " in allowed.warnings[0].message


# The triangle thrust: a moving entry ------------------------------------------------------------


def test_the_first_entry_is_rounded_outward_and_keeps_the_line() -> None:
    long = thrust_draft()
    assert long.entry.price.perp == 103.1  # 103.01 up to the tick
    assert long.entry.moving is not None
    assert long.entry.moving.tick == 0.1
    costs = (long.entry.moving.fee_per_side, long.entry.moving.slippage)
    assert costs == (risk().fee_per_side, risk().slippage)
    assert long.targets[0].low.perp == 113.0
    short = thrust_draft(thrust_setup(Direction.UP), last_close=107)
    assert short.entry.price.perp == 106.9  # 106.99 down


def test_the_order_expires_when_the_line_reaches_wave_e() -> None:
    # The level is 103.01 - 0.1 an hour and the stop's level 102: 101.91 at the eleventh bar.
    assert order_end(thrust_draft()) == THRUST_AS_OF + 11 * HOUR
    assert thrust_draft().expires_at == THRUST_AS_OF + 20 * HOUR  # the plan's bar limit
    flat = triangle(Direction.DOWN, [110, 100, 107, 101, 106.9, 105])
    (setup,) = thrust_setups(flat, last_close=106)
    made = thrust_draft(setup, last_close=106)
    assert order_end(made) == made.expires_at == THRUST_AS_OF + 20 * HOUR


def test_a_thrust_is_sized_at_its_first_level() -> None:
    d = thrust_draft()
    expected = size_position(
        SizingInputs.from_settings(
            risk(),
            side=Side.LONG,
            entry=103.1,
            stop=d.stop.perp,
            equity_usd=10_000,
            funding_rate=0.0001,
        ),
        BYBIT_BTCUSDT_PERP,
    )
    assert d.sizing == PlanSizing.of(expected)


def test_a_setup_skipped_for_reward_to_risk_can_pass_at_a_later_bar() -> None:
    s = triangle()
    (first,) = thrust_setups(s)
    later = THRUST_AS_OF + 5 * HOUR
    (then,) = thrust_setups(s, as_of=later, last_close=102.4)
    strict = risk(min_reward_to_risk=7.0, account_equity_usd=10_000)
    one = make_plan(first, strict, 10_000, thrust_context())
    two = make_plan(then, strict, 10_000, thrust_context(as_of=later, last_close=102.4))
    assert isinstance(one, Skip)
    assert one.reason == "reward_to_risk"
    assert isinstance(two, PlanDraft)
