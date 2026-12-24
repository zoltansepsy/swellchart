"""A fixed in-memory world and fake models for the copilot tests."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from swellchart.account.model import StoredPosition
from swellchart.api.gaps import StatsCache
from swellchart.copilot.model import ModelReply, ModelRequest, Usage
from swellchart.copilot.tools import CopilotData, ToolBox, ToolContext
from swellchart.data.perps import PerpFacts
from swellchart.domain import (
    Degree,
    Direction,
    GapKind,
    GapStatus,
    PlanStatus,
    SetupType,
    Timeframe,
)
from swellchart.gaps.stats import StatsRow
from swellchart.planner.store import MemoryPlanStore
from swellchart.settings import AnalysisSettings
from swellchart.users import Member
from swellchart.waves.as_of import MemoryAsOfReader
from swellchart.waves.nest_store import MemoryNestReader
from swellchart.waves.position import Zone
from swellchart.waves.refs import ConfluenceRef, GapRef
from swellchart.waves.store import MemoryScenarioStore
from tests.account_fakes import MemoryAccountStore
from tests.account_figure_fakes import connect, synced, worked_positions
from tests.conftest import (
    ADMIN_ID,
    TRADER_ID,
    MemoryAnalysisSettingsStore,
    MemoryUserSettingsStore,
)
from tests.data_fakes import BINANCE, CME_BTC, MemoryCandleStore, minute_bars
from tests.gap_read_fakes import MemoryGapReader, gap_row
from tests.nest_fakes import seed_set, snap
from tests.plan_fakes import btc_draft
from tests.wave_fakes import T0

NOW = T0 + timedelta(days=200)
D1, H4, H1, W1 = Timeframe.D1, Timeframe.H4, Timeframe.H1, Timeframe.W1
PRICE = 95_000.0

UP = [(0, 90_000), (240, 96_000), (480, 93_000), (720, 99_000)]
DOWN = [(0, 101_000), (240, 96_500), (480, 98_500), (720, 92_000)]

CME_IN_ZONE = ConfluenceRef(
    "cme_gap",
    "4512",
    "CME gap fill target, 2025-03-03 (gap 4512)",
    1.0,
    102_500.0,
    None,
    None,
    102_700.0,
    None,
    GapKind.CME_SESSION,
)
BEYOND = GapRef(
    4520, GapKind.CME_SESSION, "CME gap fill target, 2025-02-24 (gap 4520)", 91_250.0, 0.0136
)


def _zone(*refs: ConfluenceRef) -> tuple[Zone, ...]:
    return (Zone(102_300.0, 102_900.0, ("3 = 1.618 × 1",), 2.5, refs),)


@dataclass
class World:
    data: CopilotData
    trader: Member
    admin: Member
    plans: MemoryPlanStore
    users: MemoryUserSettingsStore
    ids: dict[str, Any]

    def toolbox(self, member: Member | None = None) -> ToolBox:
        settings = AnalysisSettings.from_overrides(self.data.analysis.load_overrides())
        return ToolBox(ToolContext(member or self.trader, self.data, settings))


def _scenarios() -> MemoryScenarioStore:
    store = MemoryScenarioStore()
    degrees = {W1: Degree.PRIMARY, D1: Degree.PRIMARY, H4: Degree.INTERMEDIATE, H1: Degree.MINOR}
    parents = {W1: None, D1: "btc-1w-000001", H4: "btc-1d-000001", H1: "btc-4h-000001"}
    for tf, degree in degrees.items():
        first = snap(
            f"btc-{tf.value}-000001",
            tf,
            degree,
            UP,
            rank=1,
            score=0.82,
            confidence=0.62,
            parent_id=parents[tf],
            targets=_zone(CME_IN_ZONE),
            gaps_beyond=(BEYOND,) if tf is D1 else (),
        )
        second = snap(
            f"btc-{tf.value}-000002",
            tf,
            degree,
            DOWN,
            direction=Direction.DOWN,
            rank=2,
            score=0.55,
            confidence=0.38,
        )
        seed_set(store, tf, [first, second], NOW - timedelta(hours=1))
    return store


def _bars(tf: Timeframe, n: int, step: timedelta) -> Any:
    rows = []
    for i in range(n):
        base = 90_000.0 + 5_000.0 * i / n
        rows.append((base, base + 400.0, base - 400.0, base + 100.0, 10.0))
    return minute_bars(NOW - n * step, rows, tf=tf)


def _candles() -> MemoryCandleStore:
    candles = MemoryCandleStore()
    with candles.session() as s:
        for inst, price in ((BINANCE, PRICE), (CME_BTC, PRICE + 200)):
            s.upsert(
                inst.id,
                Timeframe.M1,
                minute_bars(NOW - timedelta(minutes=3), [(price, price + 1, price - 1, price)] * 3),
            )
        s.upsert(BINANCE.id, D1, _bars(D1, 120, timedelta(days=1)))
        s.upsert(BINANCE.id, H4, _bars(H4, 200, timedelta(hours=4)))
    return candles


def _gaps() -> MemoryGapReader:
    formed = NOW - timedelta(days=10)
    rows = [
        gap_row(
            4512, CME_BTC.id, formed_at=formed, zone_low=102_600.0, zone_high=102_900.0,
            fill_target=102_700.0,
        ),
        gap_row(
            4520, CME_BTC.id, formed_at=formed, zone_low=91_400.0, zone_high=91_800.0,
            fill_target=91_450.0,
        ),
        gap_row(
            4400, CME_BTC.id, formed_at=formed, zone_low=93_000.0, zone_high=93_400.0,
            fill_target=93_000.0, status=GapStatus.FILLED, fill_pct=1.0, filled_at=NOW,
        ),
        gap_row(
            4600, BINANCE.id, kind=GapKind.FVG, tf=H4, formed_at=formed, zone_low=94_200.0,
            zone_high=94_600.0, fill_target=94_200.0,
        ),
    ]  # fmt: skip
    observations = [
        StatsRow(
            instrument_id=CME_BTC.id,
            kind=GapKind.CME_SESSION,
            tier=rows[0].tier,
            tf=None,
            direction=Direction.UP,
            size=0.003,
            tracked=True,
            filled=h < 100,
            seconds=3600 * h,
        )
        for h in (2, 5, 20, 50, 70, 400)
    ]
    return MemoryGapReader(rows, observations)


def _plan(plans: MemoryPlanStore, user: Any, name: str, status: PlanStatus) -> int:
    d = btc_draft(NOW - timedelta(hours=1))
    d = replace(d, scenario=replace(d.scenario, id=name))
    # Saved as another setup: a member's second plan with the same prices would be the same trade.
    applied = plans.apply(user, [], [replace(d, setup_type=SetupType.WAVE_C)], NOW, None)
    plan_id = applied.inserted[0]
    plans.plans[plan_id] = replace(plans.plans[plan_id], draft=d, status=status, armed_at=NOW)
    return plan_id


def copilot_world() -> World:
    scenarios = _scenarios()
    plans = MemoryPlanStore(clock=lambda: NOW)
    ids = {
        "scenario": "btc-1d-000001",
        "trader_armed": _plan(plans, TRADER_ID, "s1", PlanStatus.ARMED),
        "trader_proposed": _plan(plans, TRADER_ID, "s2", PlanStatus.PROPOSED),
        "admin": _plan(plans, ADMIN_ID, "s3", PlanStatus.ARMED),
    }
    plans.events.clear()
    plans.user_ids.clear()
    users = MemoryUserSettingsStore()
    users.overrides[TRADER_ID] = {"risk": {"account_equity_usd": 10_000.0}}
    data = CopilotData(
        market=_candles(),
        scenarios=scenarios,
        nest=MemoryNestReader(scenarios),
        gaps=_gaps(),
        analysis=MemoryAnalysisSettingsStore(),
        users=users,
        plans=plans,
        perp_facts=lambda: PerpFacts((), None),
        stats_cache=StatsCache(),
        now=NOW,
        as_of=MemoryAsOfReader(scenarios),
        account=MemoryAccountStore(),
    )
    return World(
        data=data,
        trader=Member(TRADER_ID, "trader", "Friend", must_change_password=False),
        admin=Member(ADMIN_ID, "admin", "Owner", must_change_password=False),
        plans=plans,
        users=users,
        ids=ids,
    )


# Models -------------------------------------------------------------------------------------------


def _thinking(n: int) -> dict[str, Any]:
    return {"type": "thinking", "thinking": "…", "signature": f"sig-{n}"}


USAGE = Usage(10, 5)


def text_reply(
    text: str, *, stop: str = "end_turn", usage: Usage = USAGE, n: int = 0
) -> ModelReply:
    content = [_thinking(n), {"type": "text", "text": text}]
    return ModelReply(content, stop, usage, "claude-opus-5-5", None)


def tool_reply(*calls: tuple[str, dict[str, Any]], n: int = 0) -> ModelReply:
    content: list[dict[str, Any]] = [_thinking(n)]
    content += [
        {"type": "tool_use", "id": f"toolu_{n}_{i}", "name": name, "input": args}
        for i, (name, args) in enumerate(calls)
    ]
    return ModelReply(content, "tool_use", Usage(10, 5), "claude-opus-5-5", None)


Reply = ModelReply | Exception | Callable[[ModelRequest], ModelReply]


class FakeModel:
    def __init__(self, replies: Sequence[Reply]) -> None:
        self._replies = list(replies)
        self.requests: list[ModelRequest] = []

    def create(self, request: ModelRequest) -> ModelReply:
        self.requests.append(copy.deepcopy(request))
        if not self._replies:
            raise AssertionError("the model was called once too often")
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply(request) if callable(reply) else reply


def results_of(request: ModelRequest) -> list[Any]:
    """Every successful tool result of the turn so far, parsed."""
    return [
        json.loads(block["content"])
        for message in request.messages
        for block in message["content"]
        if block["type"] == "tool_result" and not block["is_error"]
    ]


class ScriptedModel:
    """Makes the scripted tool calls, one round each, then writes the answer from their results."""

    def __init__(
        self,
        calls: Sequence[Sequence[tuple[str, dict[str, Any]]]],
        answer: Callable[[list[Any]], str],
    ) -> None:
        self._calls = calls
        self._answer = answer
        self._n = 0

    def create(self, request: ModelRequest) -> ModelReply:
        self._n += 1
        if self._n <= len(self._calls):
            return tool_reply(*self._calls[self._n - 1], n=self._n)
        return text_reply(self._answer(results_of(request)), n=self._n)


def iso(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def connect_account(
    world: World,
    *,
    read_at: datetime = NOW,
    positions: Sequence[StoredPosition] | None = None,
    **changed: Any,
) -> None:
    """The trader's synced Bybit account, with a labelled key."""
    store = world.data.account
    assert isinstance(store, MemoryAccountStore)
    found = synced(read_at, label="my secret label", read_only=True, ip_bound=True, **changed)
    held_ = worked_positions(read_at) if positions is None else positions
    connect(store, TRADER_ID, found, held_)
