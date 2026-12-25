"""The plans step over in-memory stores: followers, isolation, idempotence and the lifecycle."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Collection
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, cast

import pytest

from swellchart.account.model import StoredConnection
from swellchart.data.frame import Instrument
from swellchart.data.perps import PerpFacts
from swellchart.data.step import BarData
from swellchart.domain import (
    Direction,
    GapKind,
    GapTier,
    MarginMode,
    Pattern,
    PivotKind,
    PlanStatus,
    ScenarioStatus,
    Sensitivity,
    Timeframe,
)
from swellchart.gaps.read_store import GapReader
from swellchart.pipeline import STEPS, BarClose
from swellchart.planner.lifecycle import StoredPlan
from swellchart.planner.step import PlanResult, PlanStepError, PlanTrades, plan_instrument_for
from swellchart.planner.store import MemoryPlanStore
from swellchart.settings import AnalysisSettings
from swellchart.swings.step import SwingLevel, SwingResult
from swellchart.waves.nest_store import NestInputs, NestReader, StateInfo
from swellchart.waves.position import Zone
from swellchart.waves.refs import RawGap
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.step import WaveResult
from swellchart.waves.store import ScenarioStore
from swellchart.waves.timing import TimeWindow
from tests.account_fakes import MemoryAccountStore
from tests.account_figure_fakes import connect, held, synced
from tests.conftest import MemoryUserSettingsStore
from tests.data_fakes import BINANCE, BITSTAMP, BYBIT, MemoryCandleStore, minute_bars
from tests.plan_fakes import (
    HOUR,
    T0,
    THRUST_AS_OF,
    FakeScenarios,
    bars,
    finer,
    snapshot,
    triangle,
)
from tests.swing_fakes import spec

AS_OF = T0 + 40 * HOUR
ALICE = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
BOB = uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
CAROL = uuid.UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc")
DAN = uuid.UUID("dddddddd-dddd-4ddd-8ddd-dddddddddddd")
SETTINGS = AnalysisSettings()


class FailingSettings(MemoryUserSettingsStore):
    def __init__(self, bad: uuid.UUID) -> None:
        super().__init__()
        self.bad = bad

    def load_overrides(self, user_id: uuid.UUID) -> dict[str, Any]:
        if user_id == self.bad:
            raise RuntimeError("the settings table is gone")
        return super().load_overrides(user_id)


class FakeNest:
    """The nest reader's two reads: wave states per timeframe and the gaps open at the bar."""

    def __init__(self) -> None:
        self.states: dict[Timeframe, StateInfo] = {}
        self.gaps: tuple[RawGap, ...] = ()

    def load(
        self, instrument: Instrument, tf: Timeframe, as_of: datetime, settings: AnalysisSettings
    ) -> NestInputs:
        return NestInputs(dict(self.states), {}, (), self.gaps, (), {})

    def states_of(self, instrument_id: int) -> dict[Timeframe, StateInfo]:
        return dict(self.states)


class AllOpen:
    """A gap reader for which every gap is still open."""

    def open_gap_ids(self, ids: Collection[int]) -> set[int]:
        return set(ids)


class FakePerps:
    def perp_facts(self, key: str) -> PerpFacts:
        return PerpFacts((), None)


class Rig:
    def __init__(self, users: MemoryUserSettingsStore | None = None) -> None:
        self.market = MemoryCandleStore()
        self.plans = MemoryPlanStore()
        self.scenarios = FakeScenarios()
        self.users = users or MemoryUserSettingsStore()
        self.gaps = AllOpen()
        self.nest = FakeNest()
        self.account = MemoryAccountStore()
        self.minutes(AS_OF, perp=110.0, spot=100.0)
        self.rebuild()

    def rebuild(self) -> None:
        self.step = PlanTrades(
            plans=self.plans,
            scenarios=cast(ScenarioStore, self.scenarios),
            market=self.market,
            perps=FakePerps(),
            user_settings=self.users,
            gaps=cast(GapReader, self.gaps),
            nest=cast(NestReader, self.nest),
            account=self.account,
            clock=lambda: AS_OF,
        )

    def follow(self, user: uuid.UUID, equity: float | None = 10_000, **risk: Any) -> None:
        self.plans.follows.add((user, BINANCE.id))
        if equity is not None:
            self.users.overrides[user] = {"risk": {"account_equity_usd": equity, **risk}}

    def minutes(self, end: datetime, *, perp: float, spot: float, n: int = 60) -> None:
        start = end - timedelta(minutes=n)
        self.market.upsert(BYBIT.id, Timeframe.M1, minute_bars(start, [(perp,) * 4] * n))
        self.market.upsert(BINANCE.id, Timeframe.M1, minute_bars(start, [(spot,) * 4] * n))

    def bar(
        self,
        scenarios: tuple[Snapshot, ...],
        *,
        as_of: datetime = AS_OF,
        rows: list[tuple[float, float, float, float]] | None = None,
        ran: str = "tracked",
        instrument: str = BINANCE.key,
        fine: tuple[tuple[Any, ...], Any] | None = None,
    ) -> BarClose:
        frame = bars(rows or [(105, 106, 104.5, 105)] * 3, t0=as_of - 3 * HOUR)
        levels = {}
        if fine is not None:
            levels[Sensitivity.MEDIUM] = SwingLevel(spec("4atr"), fine[0], fine[1], (), False)
        waves = WaveResult(
            instrument,
            Timeframe.H1,
            as_of,
            ran,  # type: ignore[arg-type]
            "test",
            False,
            False,
            scenarios,
            (),
        )
        return BarClose(
            instrument,
            Timeframe.H1,
            as_of,
            SETTINGS,
            {
                "data": BarData(BINANCE, Timeframe.H1, frame),
                "swings": SwingResult(BINANCE, Timeframe.H1, as_of, levels),
                "waves": waves,
            },
        )

    def run(self, *scenarios: Snapshot, **kw: Any) -> PlanResult:
        self.scenarios.set(*scenarios)
        return self.step(self.bar(scenarios, **kw))

    def stored(self, user: uuid.UUID) -> list[StoredPlan]:
        return sorted(
            (p for p in self.plans.plans.values() if p.user_id == user), key=lambda p: p.id
        )


def wave2(**kw: Any) -> Snapshot:
    return snapshot(Pattern.IMPULSE, Direction.UP, [100, 110, 104], **kw)


def test_each_follower_gets_a_plan_sized_on_their_own_equity() -> None:
    rig = Rig()
    rig.follow(ALICE, 10_000)  # follows the spot series
    rig.plans.follows.add((BOB, BYBIT.id))  # follows the perpetual
    rig.users.overrides[BOB] = {"risk": {"account_equity_usd": 50_000}}
    rig.follow(CAROL, 10_000)
    rig.plans.follows.discard((CAROL, BINANCE.id))  # follows nothing
    rig.plans.follows.add((DAN, BITSTAMP.id))  # follows an unwatched instrument
    rig.users.overrides[DAN] = {"risk": {"account_equity_usd": 10_000}}
    rig.plans.watched = {BINANCE.id, BYBIT.id}
    result = rig.run(wave2())
    assert (result.ran, result.users) == ("planned", 2)
    alice, bob = rig.stored(ALICE), rig.stored(BOB)
    assert len(alice) == len(bob) == 1
    assert alice[0].draft.sizing.equity_usd == 10_000
    assert bob[0].draft.sizing.equity_usd == 50_000
    assert bob[0].draft.sizing.qty > alice[0].draft.sizing.qty
    assert rig.stored(CAROL) == rig.stored(DAN) == []
    assert {u for u, _ in rig.plans.events} == {ALICE, BOB}
    assert {p["kind"] for _, p in rig.plans.events} == {"proposed"}
    assert result.proposed == 2


def test_a_user_without_equity_gets_no_plan() -> None:
    rig = Rig()
    rig.follow(ALICE, None)
    rig.follow(BOB, 10_000)
    result = rig.run(wave2())
    assert rig.stored(ALICE) == []
    assert len(rig.stored(BOB)) == 1
    assert result.proposed == 1


def test_the_same_bar_twice_changes_nothing() -> None:
    rig = Rig()
    rig.follow(ALICE)
    rig.run(wave2())
    plans, events = dict(rig.plans.plans), list(rig.plans.events)
    again = rig.run(wave2())
    assert rig.plans.plans == plans
    assert rig.plans.events == events
    assert again.proposed == 0


def test_waves_skipped_means_the_step_is_skipped_without_store_calls() -> None:
    rig = Rig()
    rig.follow(ALICE)
    result = rig.run(wave2(), ran="skipped")
    assert (result.ran, result.reason) == ("skipped", "test")
    assert rig.plans.user_ids == []
    assert rig.scenarios.gets == []


def test_a_non_btc_instrument_has_no_plan_instrument() -> None:
    rig = Rig()
    rig.follow(ALICE)
    result = rig.run(wave2(), instrument="ETHUSDT@binance-spot")
    assert (result.ran, result.reason) == ("skipped", "no plan instrument")
    assert plan_instrument_for("ETHUSDT@binance-spot", SETTINGS) is None
    assert plan_instrument_for(BINANCE.key, SETTINGS) == BYBIT.key


def test_nobody_following_skips() -> None:
    rig = Rig()
    assert rig.run(wave2()).reason == "no followers"


def test_without_a_perpetual_minute_no_new_plan_but_expiry_still_runs() -> None:
    rig = Rig()
    rig.follow(ALICE)
    rig.run(wave2())
    (plan,) = rig.stored(ALICE)
    later = plan.draft.expires_at
    # minutes only exist before the first bar: the hour before `later` has none
    result = rig.run(wave2(), as_of=later)
    assert result.ran == "planned"
    assert result.proposed == 0
    assert rig.stored(ALICE)[0].status is PlanStatus.EXPIRED
    assert rig.stored(ALICE)[0].status_reason == "bar limit reached"
    fresh = Rig()
    fresh.follow(ALICE)
    fresh.market.bars.clear()
    assert fresh.run(wave2()).proposed == 0
    assert fresh.stored(ALICE) == []


def test_a_plan_is_proposed_armed_and_expires_with_its_scenario() -> None:
    rig = Rig()
    rig.follow(ALICE)
    rig.run(wave2())
    (plan,) = rig.stored(ALICE)
    assert plan.status is PlanStatus.PROPOSED
    entry_spot = plan.draft.entry.price.spot
    # the next bar trades down to the limit: armed at that bar's close
    nxt = AS_OF + HOUR
    rig.minutes(nxt, perp=110.0, spot=100.0)
    touch = bars([(105, 106, entry_spot - 0.5, 105)], t0=AS_OF)
    rig.scenarios.set(wave2())
    armed_bar = rig.bar((wave2(),), as_of=nxt)
    armed_bar.results["data"] = BarData(BINANCE, Timeframe.H1, touch)
    rig.step(armed_bar)
    assert rig.stored(ALICE)[0].status is PlanStatus.ARMED
    kinds = [p["kind"] for _, p in rig.plans.events]
    assert kinds == ["proposed", "armed"]
    # the scenario is invalidated and leaves the current set
    ended = wave2(status=ScenarioStatus.INVALIDATED)
    rig.scenarios.set(ended=[ended])
    third = nxt + HOUR
    rig.minutes(third, perp=110.0, spot=100.0)
    rig.step(rig.bar((), as_of=third))
    final = rig.stored(ALICE)[0]
    assert final.status is PlanStatus.EXPIRED
    assert final.status_reason == "scenario invalidated"
    assert [p["kind"] for _, p in rig.plans.events] == ["proposed", "armed", "expired"]


def test_an_expired_limit_is_followed_by_the_stop_variant_and_a_dismissed_plan_blocks() -> None:
    rig = Rig()
    rig.follow(ALICE)
    rig.run(wave2(targets=[Zone(125, 128, ("3 = 1 × 1",), 1.0)]))
    (limit,) = rig.stored(ALICE)
    assert limit.draft.entry.kind.value == "limit"
    wave3 = snapshot(
        Pattern.IMPULSE, Direction.UP, [100, 110, 104, 106.5], targets=[Zone(125, 128, ("x",), 1.0)]
    )
    pivots, prov = finer(T0 + 2 * HOUR, [(106, PivotKind.HIGH)], (105, PivotKind.LOW))
    nxt = AS_OF + HOUR
    rig.minutes(nxt, perp=110.0, spot=100.0)
    rig.run(wave3, as_of=nxt, fine=(pivots, prov), rows=[(105, 105.5, 104.8, 105.2)] * 3)
    plans = rig.stored(ALICE)
    assert [(p.draft.entry.kind.value, p.status) for p in plans] == [
        ("limit", PlanStatus.EXPIRED),
        ("stop", PlanStatus.PROPOSED),
    ]
    assert plans[0].status_reason == "wave 2 ended before the entry was reached"
    # a dismissed plan blocks its setup for good
    rig.plans.dismiss(ALICE, plans[1].id, None)
    rig.run(wave3, as_of=nxt, fine=(pivots, prov), rows=[(105, 105.5, 104.8, 105.2)] * 3)
    assert len(rig.stored(ALICE)) == 2


def test_armed_plans_over_the_guard_flag_the_event() -> None:
    rig = Rig()
    rig.follow(ALICE, 10_000, portfolio_risk_warning=0.005)
    low = [(104.0, 104.0, 102.5, 103.0)] * 3  # last close under the limit: armed on creation
    rig.run(wave2(), rows=low)
    events = [p for _, p in rig.plans.events]
    assert [e["kind"] for e in events] == ["proposed", "armed"]
    assert all(e["portfolio_warning"] is True for e in events)
    assert events[0]["portfolio_risk_usd"] == pytest.approx(rig.plans.portfolio_risk(ALICE))
    calm = Rig()
    calm.follow(ALICE, 10_000)
    calm.run(wave2(), rows=low)
    assert all(p["portfolio_warning"] is False for _, p in calm.plans.events)


def test_one_failing_user_does_not_stop_the_others_but_fails_the_step(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = Rig(FailingSettings(ALICE))
    rig.follow(ALICE)
    rig.follow(BOB)
    with caplog.at_level(logging.ERROR), pytest.raises(PlanStepError):
        rig.run(wave2())
    assert rig.stored(ALICE) == []
    assert len(rig.stored(BOB)) == 1


def test_invalid_stored_settings_skip_the_user_without_failing() -> None:
    rig = Rig()
    rig.follow(ALICE, 10_000, risk_per_trade=0.5)  # above the cap: fails validation
    rig.follow(BOB)
    result = rig.run(wave2())
    assert rig.stored(ALICE) == []
    assert len(rig.stored(BOB)) == 1
    assert result.ran == "planned"


def test_the_pipeline_runs_waves_before_plans() -> None:
    names = [s.name for s in STEPS]
    assert names.index("waves") < names.index("plans")


def test_nothing_after_the_bar_changes_the_plan() -> None:
    clean, noisy = Rig(), Rig()
    for rig in (clean, noisy):
        rig.follow(ALICE)
    # minutes at and after as_of must not count
    noisy.market.upsert(BYBIT.id, Timeframe.M1, minute_bars(AS_OF, [(500.0,) * 4] * 30))
    noisy.market.upsert(BINANCE.id, Timeframe.M1, minute_bars(AS_OF, [(1.0,) * 4] * 30))
    clean.run(wave2())
    noisy.run(wave2())
    assert clean.stored(ALICE)[0].draft == noisy.stored(ALICE)[0].draft


def armed_plan(rig: Rig) -> StoredPlan:
    """Alice has an armed plan (a bar touched the limit), and the rig's clock is past it."""
    rig.run(wave2())
    entry = rig.stored(ALICE)[0].draft.entry.price.spot
    nxt = AS_OF + HOUR
    rig.minutes(nxt, perp=110.0, spot=100.0)
    touch = bars([(105, 106, entry - 0.5, 105)], t0=AS_OF)
    bar = rig.bar((wave2(),), as_of=nxt)
    bar.results["data"] = BarData(BINANCE, Timeframe.H1, touch)
    rig.step(bar)
    (plan,) = rig.stored(ALICE)
    assert plan.status is PlanStatus.ARMED
    return plan


def test_a_user_who_unfollows_still_has_their_plans_expire_and_leave_the_guard() -> None:
    rig = Rig()
    rig.follow(ALICE)
    rig.follow(BOB)
    armed = armed_plan(rig)
    assert rig.plans.portfolio_risk(ALICE) > 0
    rig.plans.follows.discard((ALICE, BINANCE.id))
    later = armed.draft.expires_at
    rig.minutes(later, perp=110.0, spot=100.0)
    result = rig.run(wave2(), as_of=later)
    assert result.expired >= 1
    alice = rig.stored(ALICE)
    assert [p.status for p in alice] == [PlanStatus.EXPIRED]
    assert alice[0].status_reason == "bar limit reached"
    assert rig.plans.portfolio_risk(ALICE) == 0
    assert [p.status for p in rig.stored(BOB)] == [PlanStatus.EXPIRED]


def test_the_last_follower_unfollowing_does_not_end_the_expiry_pass() -> None:
    rig = Rig()
    rig.follow(ALICE)
    armed = armed_plan(rig)
    rig.plans.follows.clear()
    later = armed.draft.expires_at
    result = rig.run(wave2(), as_of=later)
    assert (result.ran, result.users, result.expired) == ("planned", 1, 1)
    assert rig.stored(ALICE)[0].status is PlanStatus.EXPIRED
    assert rig.plans.portfolio_risk(ALICE) == 0
    # with nothing open any more the step is skipped again
    assert rig.run(wave2(), as_of=later + HOUR).reason == "no followers"


def test_invalid_stored_settings_stop_new_plans_but_not_the_expiry_pass() -> None:
    rig = Rig()
    rig.follow(ALICE)
    armed = armed_plan(rig)
    rig.users.overrides[ALICE] = {"risk": {"risk_per_trade": 0.5}}  # no longer validates
    later = armed.draft.expires_at
    rig.minutes(later, perp=110.0, spot=100.0)
    result = rig.run(wave2(), as_of=later)
    assert result.ran == "planned"
    assert [p.status for p in rig.stored(ALICE)] == [PlanStatus.EXPIRED]
    assert rig.plans.portfolio_risk(ALICE) == 0


def test_counts_of_a_timeframe_newer_than_the_bar_are_not_used_for_conflicts() -> None:
    rig = Rig()
    rig.follow(ALICE)
    rig.nest.states = {
        Timeframe.M15: StateInfo(AS_OF + timedelta(minutes=45), False),  # after this bar
        Timeframe.H4: StateInfo(AS_OF - HOUR, False),  # before it
    }
    rig.run(wave2())
    (requested,) = rig.scenarios.requested
    assert Timeframe.M15 not in requested
    assert Timeframe.H4 in requested
    assert Timeframe.H1 in requested


def test_the_gap_warning_is_measured_from_the_plans_stop_level_as_of_the_bar() -> None:
    rig = Rig()
    rig.follow(ALICE)

    def fvg(gap_id: int, price: float, formed: datetime = AS_OF - 5 * HOUR) -> RawGap:
        return RawGap(
            gap_id, BINANCE.id, GapKind.FVG, GapTier.PRIMARY, Timeframe.H1, formed, None, price,
            price - 0.1, price,
        )  # fmt: skip

    rig.nest.gaps = (
        fvg(1, 99.5),  # just beyond the stop level (100)
        fvg(2, 103.5),  # between the entry and the stop
        fvg(3, 99.6, formed=AS_OF + HOUR),  # not formed yet at this bar
    )
    rig.run(wave2())
    warnings = [w.message for w in rig.stored(ALICE)[0].draft.warnings]
    gap_warnings = [m for m in warnings if "gap" in m.lower()]
    assert len(gap_warnings) == 1
    assert "gap 1" in gap_warnings[0]


# The triangle thrust ----------------------------------------------------------------------------

QUIET = [(102.05, 102.08, 102.02, 102.05)] * 3  # under every level of the order's first ten bars


def thrust_bar(rig: Rig, *scenarios: Snapshot, hours: int = 0, **kw: Any) -> PlanResult:
    at = THRUST_AS_OF + hours * HOUR
    rig.minutes(at, perp=102.0, spot=102.0)
    return rig.run(*scenarios, as_of=at, **{"rows": QUIET, **kw})


def thrust_count(n: int = 1, **kw: Any) -> Snapshot:
    return triangle(scenario_id=f"BTCUSDT@binance-spot:1h:{n}", rank=n, **kw)


def kinds(rig: Rig) -> list[str]:
    return [p["kind"] for _, p in rig.plans.events]


def test_a_moving_entry_writes_nothing_until_it_is_reached() -> None:
    rig = Rig()
    rig.follow(ALICE)
    thrust_bar(rig, thrust_count())
    (plan,) = rig.stored(ALICE)
    assert plan.draft.setup_type.value == "triangle_thrust"
    for n in range(1, 10):
        thrust_bar(rig, thrust_count(), hours=n)
    assert rig.stored(ALICE) == [plan]
    assert kinds(rig) == ["proposed"]
    # The tenth bar's order is at 102.2 (the line falls 0.1 an hour): a high of 102.2 reaches it.
    thrust_bar(rig, thrust_count(), hours=10, rows=[(102.0, 102.2, 102.0, 102.0)] * 3)
    assert kinds(rig) == ["proposed", "armed"]


def test_two_counts_with_one_triangle_give_one_plan() -> None:
    rig = Rig()
    rig.follow(ALICE)
    rig.follow(BOB, 50_000)
    thrust_bar(rig, thrust_count(1), thrust_count(2))
    (mine,), (other,) = rig.stored(ALICE), rig.stored(BOB)
    assert mine.draft.scenario.id.endswith(":1")
    assert other.draft.sizing.qty > mine.draft.sizing.qty
    rig.plans.dismiss(ALICE, mine.id, None)
    thrust_bar(rig, thrust_count(1), thrust_count(2), hours=1)
    assert len(rig.stored(ALICE)) == 1


def test_a_triangle_whose_plan_ran_out_is_not_planned_again_by_its_other_count() -> None:
    rig = Rig()
    rig.follow(ALICE, 10_000, plan_expiry_bars=2)
    thrust_bar(rig, thrust_count(1), thrust_count(2))
    thrust_bar(rig, thrust_count(1), thrust_count(2), hours=2)
    (plan,) = rig.stored(ALICE)
    assert plan.status_reason == "bar limit reached"


@pytest.mark.parametrize("status", [ScenarioStatus.INVALIDATED, ScenarioStatus.SUPERSEDED])
def test_a_plan_whose_count_ends_expires_and_a_new_count_plans_again(
    status: ScenarioStatus,
) -> None:
    rig = Rig()
    rig.follow(ALICE)
    thrust_bar(rig, thrust_count(1))
    ended = thrust_count(1, status=status)
    rig.scenarios.set(ended=[ended])
    nxt = THRUST_AS_OF + HOUR
    rig.minutes(nxt, perp=102.0, spot=102.0)
    rig.step(rig.bar((), as_of=nxt, rows=QUIET))
    (plan,) = rig.stored(ALICE)
    assert plan.status_reason == f"scenario {status.value}"
    thrust_bar(rig, thrust_count(2), hours=2)  # a new count of the same triangle
    assert [p.status for p in rig.stored(ALICE)] == [PlanStatus.EXPIRED, PlanStatus.PROPOSED]


# The member's Bybit account ----------------------------------------------------------------------


def bybit(rig: Rig, user: uuid.UUID, *, read_at: datetime = AS_OF, **kw: Any) -> None:
    rig.follow(user, 15_000, equity_source="bybit", **kw)
    connect(rig.account, user, synced(read_at))


def test_a_bybit_member_is_sized_on_bybits_equity_and_their_taker_fee() -> None:
    rig = Rig()
    bybit(rig, ALICE)
    rig.follow(BOB, 20_000)
    rig.run(wave2())
    (alice,), (bob,) = rig.stored(ALICE), rig.stored(BOB)
    assert alice.draft.sizing.equity_usd == 20_000
    # The same equity, but Bybit's taker fee of 0.055% instead of 0.05%: a little smaller.
    assert alice.draft.sizing.fees_usd / alice.draft.sizing.qty > (
        bob.draft.sizing.fees_usd / bob.draft.sizing.qty
    )
    assert alice.draft.warnings == bob.draft.warnings


def test_an_old_bybit_equity_is_used_and_named_on_the_plan() -> None:
    rig = Rig()
    bybit(rig, ALICE, read_at=AS_OF - timedelta(hours=1))
    rig.run(wave2())
    (plan,) = rig.stored(ALICE)
    assert plan.draft.sizing.equity_usd == 20_000
    assert "account_equity_old" in [w.code for w in plan.draft.warnings]


def test_without_a_connected_account_there_is_no_new_plan_but_expiry_runs() -> None:
    rig = Rig()
    bybit(rig, ALICE)
    rig.run(wave2())
    (plan,) = rig.stored(ALICE)
    rig.account.connections.clear()
    nxt = plan.draft.expires_at
    rig.minutes(nxt, perp=110.0, spot=100.0)
    rig.run(wave2(), as_of=nxt)
    assert [p.status for p in rig.stored(ALICE)] == [PlanStatus.EXPIRED]


def test_the_events_warning_counts_open_positions() -> None:
    rig = Rig()
    rig.follow(ALICE, 10_000)
    bare = held("1", at=AS_OF, liq_price=Decimal(1), margin=Decimal(100))
    connect(rig.account, ALICE, synced(AS_OF, mode=MarginMode.CROSS), [bare])
    rig.run(wave2())
    assert [p["portfolio_warning"] for _, p in rig.plans.events] == [True]


class CountingAccounts(MemoryAccountStore):
    def __init__(self, bad: uuid.UUID | None = None) -> None:
        super().__init__()
        self.bad = bad
        self.asked: list[uuid.UUID] = []

    def connection(self, user_id: uuid.UUID) -> StoredConnection | None:
        self.asked.append(user_id)
        if user_id == self.bad:
            raise RuntimeError("the account table is gone")
        return super().connection(user_id)


def test_a_user_with_nothing_to_do_causes_no_account_read() -> None:
    rig = Rig()
    rig.account = accounts = CountingAccounts()
    rig.rebuild()
    rig.follow(ALICE)
    rig.run()
    assert accounts.asked == []


def test_one_users_failing_account_read_leaves_the_others_planned() -> None:
    rig = Rig()
    rig.account = CountingAccounts(ALICE)
    rig.rebuild()
    rig.follow(ALICE)
    rig.follow(BOB)
    with pytest.raises(PlanStepError):
        rig.run(wave2())
    assert (len(rig.stored(ALICE)), len(rig.stored(BOB))) == (0, 1)


# One plan per trade ------------------------------------------------------------------------------


def count(n: int, prices: tuple[float, float, float] = (100, 110, 104), **kw: Any) -> Snapshot:
    sid = f"BTCUSDT@binance-spot:1h:{n}"
    return snapshot(Pattern.IMPULSE, Direction.UP, prices, scenario_id=sid, rank=n, **kw)


def nearly(n: int = 2) -> Snapshot:
    return count(n, (100, 110.2, 104))  # its limit is 0.08 above the other one's


def planned(rig: Rig, user: uuid.UUID = ALICE) -> list[tuple[str, PlanStatus]]:
    return [(p.draft.scenario.id[-1], p.status) for p in rig.stored(user)]


def later(rig: Rig, hours: int, *scenarios: Snapshot) -> PlanResult:
    at = AS_OF + hours * HOUR
    rig.minutes(at, perp=110.0, spot=100.0)
    return rig.run(*scenarios, as_of=at)


def test_two_counts_with_nearly_the_same_trade_give_one_plan() -> None:
    rig = Rig()
    rig.follow(ALICE)
    rig.follow(BOB, 50_000)
    rig.run(count(1), nearly())
    assert planned(rig) == planned(rig, BOB) == [("1", PlanStatus.PROPOSED)]
    rig.plans.dismiss(ALICE, rig.stored(ALICE)[0].id, None)
    later(rig, 1, count(1), nearly())
    assert planned(rig) == [("1", PlanStatus.DISMISSED)]


def test_a_trade_stays_taken_after_the_bar_limit_until_twice_the_waiting_time() -> None:
    rig = Rig()
    rig.follow(ALICE, 10_000, plan_expiry_bars=2)
    rig.run(count(1), nearly())
    later(rig, 2, count(1), nearly())
    (first,) = rig.stored(ALICE)
    assert first.status_reason == "bar limit reached"
    later(rig, 3, count(1), nearly())
    assert len(rig.stored(ALICE)) == 1
    later(rig, 4, count(1), nearly())
    assert planned(rig) == [("1", PlanStatus.EXPIRED), ("2", PlanStatus.PROPOSED)]


def test_a_trade_is_planned_again_when_the_first_plans_count_left_the_set() -> None:
    rig = Rig()
    rig.follow(ALICE)
    rig.run(count(1))
    later(rig, 1, nearly())
    assert planned(rig) == [("1", PlanStatus.EXPIRED), ("2", PlanStatus.PROPOSED)]
    assert rig.stored(ALICE)[0].status_reason == "scenario left the stored set"


def test_clearly_different_prices_give_their_own_plan() -> None:
    rig = Rig()
    rig.follow(ALICE)
    rig.run(count(1), count(2, (90, 110, 98)))
    assert planned(rig) == [("1", PlanStatus.PROPOSED), ("2", PlanStatus.PROPOSED)]


def refusals(result: PlanResult) -> list[str]:
    return [s.reason for s in result.refused]


def test_refused_setups_are_reported_and_counted_in_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = Rig()
    rig.follow(ALICE, 10_000, min_relative_confidence=0.9)
    rig.follow(BOB, 10_000, min_reward_to_risk=50)
    with caplog.at_level(logging.INFO, logger="swellchart.planner.step"):
        result = rig.run(wave2())
    assert sorted(refusals(result)) == ["confidence", "reward_to_risk"]
    assert "refused: confidence 1, reward_to_risk 1" in caplog.text
    fine = Rig()
    fine.follow(ALICE)
    with caplog.at_level(logging.INFO, logger="swellchart.planner.step"):
        assert fine.run(wave2()).refused == ()
    assert "refused: none" in caplog.text


def test_a_bar_without_a_basis_refuses_every_setup_once() -> None:
    rig = Rig()
    rig.follow(ALICE)
    rig.follow(BOB)
    rig.market.bars.clear()
    result = rig.run(wave2())
    assert refusals(result) == ["no_basis"]
    assert len(result.setups) == 1


@pytest.mark.parametrize("side", ["long", "short"])
def test_a_plan_closed_at_its_stop_frees_its_trade_in_the_step(side: str) -> None:
    def seen(n: int) -> Snapshot:
        if side == "long":
            return count(n) if n == 1 else nearly(n)
        down = (110, 100, 106) if n == 1 else (110, 99.8, 106)
        sid = f"BTCUSDT@binance-spot:1h:{n}"
        return snapshot(Pattern.IMPULSE, Direction.DOWN, down, scenario_id=sid, rank=n)

    rows = [(105, 105.5, 104.5, 105)] * 3
    for stopped, plans in ((True, 2), (False, 1)):
        rig = Rig()
        rig.follow(ALICE)
        rig.run(seen(1), rows=rows)
        (first,) = rig.stored(ALICE)
        exit_price = first.draft.stop.perp if stopped else first.draft.targets[0].low.perp
        rig.plans.add_journal(
            ALICE,
            first.id,
            taken=True,
            fill_price=first.draft.entry.price.perp,
            exit_price=exit_price,
            notes=None,
            guard=None,
        )
        later(rig, 1, seen(2))
        assert len(rig.stored(ALICE)) == plans


def test_two_setups_of_one_bar_with_one_trade_go_to_the_better_ranked_count() -> None:
    rig = Rig()
    rig.follow(ALICE)
    result = rig.run(count(1), nearly())
    assert len(result.setups) == 2
    assert planned(rig) == [("1", PlanStatus.PROPOSED)]
    assert [(s.setup.scenario.rank, s.reason) for s in result.refused] == [(2, "same_trade")]


def test_every_setup_that_becomes_no_plan_has_a_reason(caplog: pytest.LogCaptureFixture) -> None:
    rig = Rig()
    rig.follow(ALICE, None)  # no equity
    rig.follow(BOB, 10_000, risk_per_trade=0.5)  # no longer validates
    with caplog.at_level(logging.INFO, logger="swellchart.planner.step"):
        result = rig.run(wave2())
    assert sorted(refusals(result)) == ["invalid_settings", "no_equity"]
    assert "refused: invalid_settings 1, no_equity 1" in caplog.text


def test_a_setup_nobody_follows_has_a_reason() -> None:
    rig = Rig()
    rig.follow(ALICE)
    armed_plan(rig)  # an open plan keeps the step running
    rig.plans.follows.clear()
    rig.minutes(AS_OF + 2 * HOUR, perp=110.0, spot=100.0)
    assert refusals(rig.run(wave2(), as_of=AS_OF + 2 * HOUR)) == ["no_follower"]


def test_the_planner_does_not_read_the_time_window() -> None:
    """A window long past, or far off, changes no plan, expiry or funding estimate (#104)."""

    def planned(window: TimeWindow | None) -> list[Any]:
        rig = Rig()
        rig.follow(ALICE)
        rig.run(replace(wave2(), timed=window is not None, window=window))
        return [(p.draft, p.status) for p in rig.stored(ALICE)]

    plain = planned(None)
    assert plain
    for days in (-400, 400):
        at = AS_OF + timedelta(days=days)
        assert planned(TimeWindow(at, at, at, "1")) == plain
