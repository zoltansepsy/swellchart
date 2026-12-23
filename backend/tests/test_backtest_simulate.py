"""The plan simulation on 1m paths with known outcomes."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.backtest.model import PlannedTrade, TradeResult
from swellchart.backtest.simulate import (
    Costs,
    FundingModel,
    funding_per_unit,
    planned_trades,
    pnl_per_unit,
    risk_per_unit,
    simulate,
)
from swellchart.data.exchanges import FundingRate
from swellchart.domain import EntryKind, PlanStatus, SetupType, Side, Timeframe, TradeOutcome
from swellchart.planner.lifecycle import LINE_REACHED_STOP, StoredPlan, advance
from swellchart.planner.plans import net_reward_to_risk
from swellchart.planner.store import MemoryPlanStore
from tests.backtest_fakes import ALICE, draft
from tests.data_fakes import minute_bars
from tests.plan_fakes import bars as hourly_bars
from tests.plan_fakes import thrust_draft, triangle

T0 = datetime(2024, 3, 1, 10, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
COSTS = Costs(0.0005, 0.0002)
NO_FUNDING = FundingModel((), 1e-12, 8)  # settles nothing inside a test's first 8 hours
RR = net_reward_to_risk(100, 95, 112, 0.0005, 0.0002)


def trade(**kw: Any) -> PlannedTrade:
    values: dict[str, Any] = {
        "plan_id": 1,
        "scenario_id": "s",
        "timeframe": Timeframe.H1,
        "setup_type": SetupType.WAVE_3,
        "side": Side.LONG,
        "entry_kind": EntryKind.LIMIT,
        "counter_trend": False,
        "confidence": 0.6,
        "scenario_rank": 1,
        "made_at": T0,
        "window_end": T0 + timedelta(hours=1),
        "entry": 100.0,
        "stop": 95.0,
        "target": 112.0,
        "rr_planned": RR,
        "qty": 2.0,
        "risk_usd": 10.0,
        "proxy": False,
    }
    return PlannedTrade(**{**values, **kw})


def bars(
    rows: Sequence[tuple[float, float, float, float]], *, spikes: Sequence[int] = ()
) -> pl.DataFrame:
    return minute_bars(T0, rows, spikes=spikes)


def run(
    rows: Sequence[tuple[float, float, float, float]],
    t: PlannedTrade | None = None,
    *,
    funding: FundingModel = NO_FUNDING,
    max_holding: timedelta = timedelta(days=1),
    spikes: Sequence[int] = (),
) -> TradeResult:
    frame = bars(rows, spikes=spikes)
    (result,) = simulate(
        [t or trade()],
        lambda a, b: iter([frame]),
        COSTS,
        funding,
        max_holding=max_holding,
        data_end=T0 + len(rows) * MINUTE,
    )
    return result


FILL = (101.0, 101.0, 99.9, 100.5)  # touches a long limit at 100
UP = (100.5, 112.5, 100.0, 112.0)
QUIET = (101.0, 102.0, 100.5, 101.5)


def test_a_long_limit_that_reaches_its_target() -> None:
    r = run([QUIET, FILL, QUIET, UP])
    assert r.outcome is TradeOutcome.TARGET
    assert r.filled_at == T0 + MINUTE
    assert r.exit_at == T0 + 3 * MINUTE
    assert r.exit_price == 112
    assert r.r == pytest.approx(RR, rel=1e-12)
    assert r.pnl_usd == pytest.approx(2 * 11.8716, rel=1e-9)


def test_a_stop_exit_at_the_stop_is_minus_one() -> None:
    r = run([FILL, (100.0, 100.0, 95.0, 96.0)])
    assert r.outcome is TradeOutcome.STOP
    assert r.r == pytest.approx(-1, rel=1e-12)


def test_the_stop_comes_first_when_one_bar_holds_both() -> None:
    r = run([FILL, (100.0, 113.0, 94.0, 100.0)])
    assert r.outcome is TradeOutcome.STOP
    assert r.exit_price == 95
    assert r.r == pytest.approx(-1, rel=1e-12)


def test_in_the_fill_bar_only_the_stop_counts() -> None:
    both = run([(101.0, 113.0, 94.0, 100.0)])
    assert both.outcome is TradeOutcome.STOP
    assert both.exit_at == both.filled_at
    target_only = run([(101.0, 113.0, 99.0, 100.0), (100.0, 101.0, 94.0, 95.0)])
    assert target_only.outcome is TradeOutcome.STOP
    assert target_only.exit_at == T0 + MINUTE


def test_a_gap_through_the_stop_exits_at_the_open() -> None:
    r = run([FILL, (94.0, 94.5, 93.0, 94.0)])
    assert r.exit_price == 94
    assert r.r is not None
    assert r.r < -1


def test_the_target_before_the_entry_is_missed() -> None:
    r = run([(101.0, 112.0, 101.0, 111.0), FILL])
    assert r.outcome is TradeOutcome.MISSED
    assert r.filled_at is None


def test_no_touch_before_the_window_ends_is_expired() -> None:
    r = run([QUIET, QUIET, FILL], trade(window_end=T0 + 2 * MINUTE))
    assert r.outcome is TradeOutcome.EXPIRED
    # The data ends while the order still waits: whether it would have filled is not known.
    assert run([QUIET, QUIET]).outcome is TradeOutcome.UNKNOWN


def test_a_short_stop_entry() -> None:
    short = trade(side=Side.SHORT, entry_kind=EntryKind.STOP, entry=100.0, stop=105.0, target=88.0)
    r = run(
        [(101.0, 101.5, 100.5, 101.0), (101.0, 101.0, 99.0, 99.5), (99.0, 99.0, 87.0, 88.0)], short
    )
    assert r.outcome is TradeOutcome.TARGET
    assert r.r == pytest.approx(net_reward_to_risk(100, 105, 88, 0.0005, 0.0002), rel=1e-12)
    gap = run([(101.0, 101.0, 99.0, 99.5), (107.0, 108.0, 106.0, 107.0)], short)
    assert gap.outcome is TradeOutcome.STOP
    assert gap.exit_price == 107


def test_spike_bars_neither_fill_nor_exit() -> None:
    r = run([FILL, QUIET], trade(window_end=T0 + 2 * MINUTE), spikes=[0])
    assert r.outcome is TradeOutcome.EXPIRED
    r = run([FILL, (100.0, 100.0, 90.0, 95.0), UP], spikes=[1])
    assert r.outcome is TradeOutcome.TARGET


def test_the_holding_cap_and_the_data_end_leave_a_trade_open() -> None:
    capped = run([FILL, QUIET, QUIET, UP], max_holding=2 * MINUTE)
    assert capped.outcome is TradeOutcome.OPEN
    assert capped.r is None
    assert capped.exit_at is None
    assert capped.mark_r == pytest.approx(
        (101.5 - 100 - 0.05 - 0.0007 * 101.5) / risk_per_unit(100, 95, COSTS), rel=1e-9
    )
    assert run([FILL, QUIET]).outcome is TradeOutcome.OPEN


def test_funding_is_stored_rates_and_the_baseline_before_them() -> None:
    at = datetime(2024, 3, 1, 8, 0, tzinfo=UTC)
    model = FundingModel((FundingRate(at + timedelta(hours=8), 0.0001),), 0.0002, 8)
    # 00:00, 08:00 are before the history: baseline; 16:00 is stored.
    start = datetime(2024, 2, 29, 23, 0, tzinfo=UTC)
    assert funding_per_unit(Side.LONG, 100, start, at + timedelta(hours=8), model) == pytest.approx(
        100 * (0.0002 + 0.0002 + 0.0001)
    )
    assert funding_per_unit(Side.SHORT, 100, at, at + timedelta(hours=8), model) == pytest.approx(
        -100 * 0.0001
    )
    assert funding_per_unit(Side.LONG, 100, at, at, model) == 0
    # A long pays a positive rate: the closed trade's R drops by it.
    held = FundingModel((FundingRate(T0 + MINUTE, 0.001),), 0.0001, 8)
    r = run([FILL, QUIET, UP], funding=held)
    assert r.funding_usd == pytest.approx(2 * 100 * 0.001)
    assert r.r == pytest.approx(RR - 0.1 / risk_per_unit(100, 95, COSTS), rel=1e-9)


def test_months_are_streamed_and_not_read_after_the_last_trade_is_done() -> None:
    rows = [QUIET, FILL, QUIET, UP, QUIET, QUIET]
    frame = bars(rows)
    pulled: list[int] = []

    def months(a: datetime, b: datetime) -> Iterator[pl.DataFrame]:
        for i, part in enumerate([frame.slice(0, 2), frame.slice(2, 2), frame.slice(4, 2)]):
            pulled.append(i)
            yield part

    kw: dict[str, Any] = {"max_holding": timedelta(days=1), "data_end": T0 + 6 * MINUTE}
    split = simulate([trade()], months, COSTS, NO_FUNDING, **kw)
    whole = simulate([trade()], lambda a, b: iter([frame]), COSTS, NO_FUNDING, **kw)
    assert split == whole
    assert pulled == [0, 1]


def test_planned_trades_take_the_near_edge_and_the_expiry() -> None:
    d = draft(T0, side=Side.SHORT, entry=100, stop=105, target=88)
    open_plan = StoredPlan(1, ALICE, d, PlanStatus.ARMED, T0, T0, T0, None)
    expired = StoredPlan(
        2, ALICE, d, PlanStatus.EXPIRED, T0, None, T0 + MINUTE, "bar limit reached"
    )
    first, second = planned_trades([open_plan, expired], T0 + MINUTE)
    assert first.window_end == d.expires_at
    assert second.window_end == T0 + MINUTE
    assert first.target == d.targets[0].high.perp
    assert first.proxy
    assert not planned_trades([open_plan], T0)[0].proxy
    assert planned_trades([open_plan], None)[0].proxy


@settings(max_examples=100, deadline=None)
@given(
    st.lists(st.integers(-6, 6), min_size=2, max_size=60),
    st.sampled_from([Side.LONG, Side.SHORT]),
    st.sampled_from([EntryKind.LIMIT, EntryKind.STOP]),
    st.integers(1, 40),
)
def test_random_paths_keep_the_rules(
    steps: list[int], side: Side, kind: EntryKind, window: int
) -> None:
    price = 100.0
    rows = []
    for i, step in enumerate(steps):
        o = price
        price = max(50.0, price + step)
        rows.append((o, max(o, price) + i % 3, min(o, price) - i % 2, price))
    long = side is Side.LONG
    entry = 99.0 if (kind is EntryKind.LIMIT) == long else 101.0
    stop, target = (entry - 4, entry + 6) if long else (entry + 4, entry - 6)
    rr = net_reward_to_risk(entry, stop, target, COSTS.fee_per_side, COSTS.slippage)
    t = trade(
        side=side,
        entry_kind=kind,
        entry=entry,
        stop=stop,
        target=target,
        rr_planned=rr,
        window_end=T0 + window * MINUTE,
    )
    r = run(rows, t)
    if r.filled_at is not None:
        assert r.filled_at >= t.made_at
        assert r.filled_at < t.window_end
        filled = int((r.filled_at - T0) / MINUTE)
        _, fh, flow, _ = rows[filled]
        after = [] if (flow <= stop if long else fh >= stop) else rows[filled + 1 :]
        for _, h, low, _ in after:
            stopped = low <= stop if long else h >= stop
            reached = h >= target if long else low <= target
            if stopped or reached:
                assert r.outcome is (TradeOutcome.STOP if stopped else TradeOutcome.TARGET)
                break
    if r.exit_at is not None:
        assert r.filled_at is not None
        assert r.exit_at >= r.filled_at
        assert r.r is not None
        if r.outcome is TradeOutcome.TARGET:
            assert r.r == pytest.approx(rr, rel=1e-12)
        else:
            assert r.r <= -1 + 1e-9


def stop_entry(side: Side) -> PlannedTrade:
    if side is Side.LONG:
        return trade(entry_kind=EntryKind.STOP)
    return trade(side=side, entry_kind=EntryKind.STOP, entry=100.0, stop=105.0, target=88.0)


def mirrored(row: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    o, h, low, c = (200 - x for x in row)
    return o, low, h, c


@pytest.mark.parametrize("side", [Side.LONG, Side.SHORT])
def test_a_gapped_stop_entry_fills_at_the_open(side: Side) -> None:
    rows = [(99.0, 99.5, 98.0, 99.0), (104.0, 105.0, 103.0, 104.0), (104.0, 113.0, 104.0, 112.0)]
    if side is Side.SHORT:
        rows = [mirrored(r) for r in rows]
    r = run(rows, stop_entry(side))
    assert r.outcome is TradeOutcome.TARGET
    assert r.fill_price == (104 if side is Side.LONG else 96)
    # 8 points won instead of the plan's 12, over the planned risk; fees on the real fill.
    exit_price = 112.0 if side is Side.LONG else 88.0
    assert r.r == pytest.approx(
        pnl_per_unit(side, r.fill_price, exit_price, COSTS)
        / risk_per_unit(100, 95 if side is Side.LONG else 105, COSTS)
    )
    assert r.r is not None
    assert r.r < RR


@pytest.mark.parametrize("side", [Side.LONG, Side.SHORT])
def test_a_stop_entry_gapped_beyond_the_target_is_missed(side: Side) -> None:
    rows = [(99.0, 99.5, 98.0, 99.0), (113.0, 114.0, 112.5, 113.0)]
    if side is Side.SHORT:
        rows = [mirrored(r) for r in rows]
    r = run(rows, stop_entry(side))
    assert r.outcome is TradeOutcome.MISSED
    assert r.filled_at is None


def test_a_window_without_a_single_bar_is_unknown() -> None:
    later = minute_bars(T0 + timedelta(hours=5), [QUIET])
    (r,) = simulate(
        [trade()],
        lambda a, b: iter([later]),
        COSTS,
        NO_FUNDING,
        max_holding=timedelta(days=1),
        data_end=T0 + timedelta(hours=6),
    )
    assert r.outcome is TradeOutcome.UNKNOWN


def holed(
    rows: Sequence[tuple[float, float, float, float]],
    missing: tuple[int, int],
    t: PlannedTrade,
    **kw: Any,
) -> TradeResult:
    """`run` with the bars [missing[0], missing[1]) not there."""
    a, b = (T0 + i * MINUTE for i in missing)
    frame = bars(rows).filter(~pl.col("ts_open").is_between(a, b, "left"))
    (result,) = simulate(
        [t],
        lambda x, y: iter([frame]),
        COSTS,
        NO_FUNDING,
        max_holding=timedelta(days=1),
        data_end=T0 + len(rows) * MINUTE,
        **kw,
    )
    return result


LONG_WINDOW = trade(window_end=T0 + timedelta(hours=3))
CRASH = (100.0, 100.0, 90.0, 96.0)


def test_a_trade_whose_stop_fell_into_a_hole_is_unknown() -> None:
    rows = [QUIET, FILL, *[QUIET] * 40, CRASH, *[QUIET] * 80, UP]
    assert holed(rows, (0, 0), LONG_WINDOW).outcome is TradeOutcome.STOP
    r = holed(rows, (10, 100), LONG_WINDOW)  # without the hole's bars it would be a target
    assert (r.outcome, r.filled_at, r.r) == (TradeOutcome.UNKNOWN, None, None)


def test_an_order_that_may_have_filled_in_a_hole_is_unknown() -> None:
    rows = [*[QUIET] * 40, FILL, CRASH, *[QUIET] * 200]
    assert holed(rows, (0, 0), LONG_WINDOW).outcome is TradeOutcome.STOP
    assert holed(rows, (10, 100), LONG_WINDOW).outcome is TradeOutcome.UNKNOWN  # not expired


@pytest.mark.parametrize("missing", [(20, 21), (20, 80)])
def test_a_short_gap_is_read_over(missing: tuple[int, int]) -> None:
    rows = [QUIET, FILL, *[QUIET] * 100, UP]
    assert holed(rows, missing, LONG_WINDOW).outcome is TradeOutcome.TARGET


def test_a_hole_after_the_result_changes_nothing() -> None:
    rows = [QUIET, FILL, UP, *[QUIET] * 200]
    assert holed(rows, (10, 150), LONG_WINDOW).outcome is TradeOutcome.TARGET


def test_a_hole_in_the_analysed_series_hides_a_waiting_order_only() -> None:
    hole = (T0 + 10 * MINUTE, T0 + 100 * MINUTE)
    waiting = [*[QUIET] * 120, FILL, UP]
    assert holed(waiting, (0, 0), LONG_WINDOW, blind=[hole]).outcome is TradeOutcome.UNKNOWN
    filled_first = [QUIET, FILL, *[QUIET] * 120, UP]
    assert holed(filled_first, (0, 0), LONG_WINDOW, blind=[hole]).outcome is TradeOutcome.TARGET


def test_a_hole_over_a_month_border_is_seen() -> None:
    made = datetime(2024, 3, 31, 22, 0, tzinfo=UTC)
    march = minute_bars(made, [QUIET, FILL, QUIET])
    april = minute_bars(datetime(2024, 4, 1, 1, 0, tzinfo=UTC), [UP])
    t = trade(made_at=made, window_end=made + timedelta(hours=1))
    (r,) = simulate(
        [t],
        lambda a, b: iter([march, april]),
        COSTS,
        NO_FUNDING,
        max_holding=timedelta(days=1),
        data_end=datetime(2024, 4, 1, 1, 1, tzinfo=UTC),
    )
    assert r.outcome is TradeOutcome.UNKNOWN


def test_data_that_stops_long_before_the_end_of_the_window_is_a_hole() -> None:
    (r,) = simulate(
        [LONG_WINDOW],
        lambda a, b: iter([bars([QUIET, FILL, QUIET])]),
        COSTS,
        NO_FUNDING,
        max_holding=timedelta(days=1),
        data_end=T0 + timedelta(hours=4),  # the series goes on, these months do not
    )
    assert r.outcome is TradeOutcome.UNKNOWN


class Closed:
    """A market that was shut for the whole of every gap."""

    def is_open(self, ts: datetime) -> bool:
        return False

    def trading_time_between(self, start: datetime, end: datetime) -> timedelta:
        return timedelta(0)


def test_time_the_market_was_shut_is_not_a_hole() -> None:
    rows = [QUIET, FILL, *[QUIET] * 100, UP]
    assert holed(rows, (5, 90), LONG_WINDOW, hours=Closed()).outcome is TradeOutcome.TARGET


def test_a_settlement_the_history_lacks_is_charged_at_the_baseline() -> None:
    start = datetime(2024, 3, 1, 0, 0, tzinfo=UTC)
    step = timedelta(hours=8)
    # Stored for the first 10 of 30 days only, a few milliseconds late as exchanges stamp them.
    rates = tuple(
        FundingRate(start + i * step + timedelta(milliseconds=5), 0.0001) for i in range(1, 31)
    )
    model = FundingModel(rates, 0.0001, 8)
    paid = funding_per_unit(Side.LONG, 100, start, start + timedelta(days=30), model)
    assert paid == pytest.approx(0.9)
    frame = minute_bars(T0, [FILL, QUIET])
    later = minute_bars(T0 + timedelta(days=12), [UP])
    (r,) = simulate(
        [trade()],
        lambda a, b: iter([frame, later]),
        COSTS,
        model,
        max_holding=timedelta(days=30),
        data_end=T0 + timedelta(days=12, minutes=1),
        hours=None,
    )
    assert r.outcome is TradeOutcome.TARGET
    assert r.funding_filled == 7  # the settlements after the last stored rate


@pytest.mark.parametrize("made", [45, 89])
def test_a_plan_made_inside_a_long_hole_is_unknown(made: int) -> None:
    rows = [QUIET] * 200
    t = trade(made_at=T0 + made * MINUTE, window_end=T0 + timedelta(hours=3))
    assert holed(rows, (0, 0), t).outcome is TradeOutcome.EXPIRED
    before = minute_bars(T0 - 30 * MINUTE, [QUIET] * 30)  # the bars up to the hole
    after = minute_bars(T0 + 90 * MINUTE, [QUIET] * 110)
    (r,) = simulate(
        [t],
        # Like the real reader: only the range asked for.
        lambda a, b: iter(
            [pl.concat([before, after]).filter(pl.col("ts_open").is_between(a, b, "left"))]
        ),
        COSTS,
        NO_FUNDING,
        max_holding=timedelta(days=1),
        data_end=T0 + 200 * MINUTE,
    )
    assert r.outcome is TradeOutcome.UNKNOWN


# A moving entry: the levels of the plan's bar each 1m bar falls in ------------------------------


def moving_trade(side: Side = Side.LONG, **kw: Any) -> PlannedTrade:
    """Entry 100 in the first hour and 99 in the second (101 for a short), targets 12 away."""
    sign = 1.0 if side is Side.LONG else -1.0
    entries = [100.0, 100.0 - sign, 100.0 - 2 * sign]
    steps = tuple((e, e + 12 * sign) for e in entries)
    values: dict[str, Any] = {
        "side": side,
        "entry_kind": EntryKind.STOP,
        "entry": entries[0],
        "stop": 100.0 - 5 * sign,
        "target": entries[0] + 12 * sign,
        "window_end": T0 + timedelta(hours=3),
        "steps": steps,
    }
    return trade(**{**values, **kw})


# Under the first hour's order, at the second's.
UNDER = (98.0, 99.5, 97.0, 98.0)


@pytest.mark.parametrize("side", [Side.LONG, Side.SHORT])
def test_each_minute_is_read_against_its_bars_level(side: Side) -> None:
    rows = [UNDER] * 61
    if side is Side.SHORT:
        rows = [mirrored(r) for r in rows]
    r = run(rows, moving_trade(side))
    assert r.filled_at == T0 + 60 * MINUTE
    assert r.fill_price == (99 if side is Side.LONG else 101)


@pytest.mark.parametrize("side", [Side.LONG, Side.SHORT])
def test_the_target_is_the_filling_bars_and_a_gap_fills_at_the_open(side: Side) -> None:
    gap = (103.0, 104.0, 102.0, 103.0)
    hit = (103.0, 111.0, 103.0, 111.0)  # the second bar's target, not the first's
    rows = [(96.0, 96.5, 95.5, 96.0)] * 60 + [gap, hit]
    if side is Side.SHORT:
        rows = [mirrored(r) for r in rows]
    r = run(rows, moving_trade(side))
    assert r.fill_price == (103 if side is Side.LONG else 97)
    assert r.outcome is TradeOutcome.TARGET
    assert r.exit_price == (111 if side is Side.LONG else 89)


def test_an_open_beyond_the_bars_target_is_missed() -> None:
    rows = [(96.0, 96.5, 95.5, 96.0)] * 60 + [(111.5, 112.0, 111.0, 111.5)]
    r = run(rows, moving_trade())
    assert r.outcome is TradeOutcome.MISSED


def test_a_later_fill_closer_to_the_stop_loses_less_than_one_r() -> None:
    r = run([UNDER] * 61 + [(98.0, 98.0, 94.0, 94.0)], moving_trade())
    assert r.outcome is TradeOutcome.STOP
    assert r.r == pytest.approx(
        pnl_per_unit(Side.LONG, 99, 95, COSTS) / risk_per_unit(100, 95, COSTS)
    )
    assert r.r is not None
    assert r.r > -1


def test_a_hole_in_the_minutes_keeps_each_one_in_its_bar() -> None:
    first = minute_bars(T0, [(96.0, 96.5, 95.5, 96.0)])
    later = minute_bars(T0 + 60 * MINUTE, [UNDER])
    frame = pl.concat([first, later])
    (r,) = simulate(
        [moving_trade()],
        lambda a, b: iter([frame]),
        COSTS,
        NO_FUNDING,
        max_holding=timedelta(days=1),
        data_end=T0 + 61 * MINUTE,
        hours=None,
    )
    assert r.filled_at == T0 + 60 * MINUTE
    assert r.fill_price == 99


@settings(max_examples=50, deadline=None)
@given(
    st.lists(st.integers(-6, 6), min_size=2, max_size=90),
    st.sampled_from([Side.LONG, Side.SHORT]),
)
def test_levels_that_do_not_move_give_the_same_result(changes: list[int], side: Side) -> None:
    price, rows = 100.0, []
    for i, change in enumerate(changes):
        o, price = price, max(50.0, price + change)
        rows.append((o, max(o, price) + i % 3, min(o, price) - i % 2, price))
    fixed = moving_trade(side, steps=None)
    constant = moving_trade(side, steps=((fixed.entry, fixed.target),) * 3)
    a, b = run(rows, fixed), run(rows, constant)
    assert replace(b, trade=a.trade) == a


def test_planned_trades_give_a_moving_plan_its_levels() -> None:
    d = thrust_draft()
    plan = StoredPlan(1, ALICE, d, PlanStatus.PROPOSED, d.as_of, None, None, None)
    (t,) = planned_trades([plan], None)
    assert t.steps is not None
    assert len(t.steps) == 11
    assert t.steps[0] == (t.entry, t.target) == (103.1, 113.0)
    assert t.steps[1] == (103.0, 112.9)


# The live lifecycle and the simulation on the same prices. The thrust's level is 103.1 - 0.1 per
# hour, its line reaches wave E after 11 bars, its bar limit is 20.

HELD = (102.0, 102.0, 102.0, 102.0)


@pytest.mark.parametrize(
    ("fill_hour", "armed", "filled"),
    [
        (0, True, True),  # filled at once, then price stays under the line's end
        (10, True, True),  # filled in the line's last bar
        (11, False, False),  # after the line reached wave E
    ],
)
def test_the_lines_end_is_the_same_live_and_in_the_backtest(
    fill_hour: int, armed: bool, filled: bool
) -> None:
    d = thrust_draft()
    reach = (102.0, 103.2 - 0.1 * fill_hour - 0.05, 102.0, 102.0)
    rows = [HELD] * 22
    rows[fill_hour] = reach
    if fill_hour == 0:
        rows[15] = (104.0, 114.0, 104.0, 113.5)  # the target, long after the line's end

    store = MemoryPlanStore()
    store.apply(ALICE, [], [d], d.as_of, None)
    armed_events = []
    for n in range(1, 21):
        (plan,) = store.plans.values()
        frame = hourly_bars(rows[:n], t0=d.as_of)
        step = advance(plan, triangle(), None, frame, d.as_of + timedelta(hours=n))
        if step is not None:
            store.apply(ALICE, [step], [], d.as_of + timedelta(hours=n), None)
            armed_events += [n] if step.armed_at is not None else []
    (plan,) = store.plans.values()
    assert plan.status is PlanStatus.EXPIRED
    assert plan.status_reason == ("bar limit reached" if armed else LINE_REACHED_STOP)
    assert armed_events == ([fill_hour + 1] if armed else [])

    minutes = pl.concat(
        [minute_bars(d.as_of + timedelta(hours=n), [row]) for n, row in enumerate(rows)]
    )
    (result,) = simulate(
        planned_trades([plan], None),
        lambda a, b: iter([minutes]),
        COSTS,
        NO_FUNDING,
        max_holding=timedelta(days=1),
        data_end=d.as_of + timedelta(hours=22),
        hours=None,
    )
    assert (result.filled_at is not None) is filled
    if filled:
        assert result.filled_at == d.as_of + timedelta(hours=fill_hour)
    else:
        assert result.outcome is TradeOutcome.EXPIRED
    if fill_hour == 0:
        assert result.outcome is TradeOutcome.TARGET
