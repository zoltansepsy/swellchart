"""Fakes and builders for the Telegram alert tests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from swellchart.alerts.model import FeedEvent, Recipient
from swellchart.alerts.rules import RouteContext
from swellchart.alerts.sources import PlanBrief, ScenarioBrief
from swellchart.domain import (
    Direction,
    EntryKind,
    EventType,
    Pattern,
    PlanStatus,
    ScenarioEventType,
    SetupType,
    Side,
    Timeframe,
)
from swellchart.settings import AlertSettings, AnalysisSettings
from swellchart.waves.lifecycle import EventRow
from tests.conftest import ADMIN_ID, TRADER_ID
from tests.data_fakes import BINANCE, BYBIT, INSTRUMENTS

NOW = datetime(2026, 12, 22, 13, 5, tzinfo=UTC)
WEB = "http://app.test"


def recipient(
    user_id: UUID = TRADER_ID,
    *,
    admin: bool = False,
    broken: bool = False,
    **settings: Any,
) -> Recipient:
    return Recipient(
        user_id,
        chat_id=user_id.int % 100_000,
        is_admin=admin,
        settings=None if broken else AlertSettings(**settings),
    )


def plan_brief_of(**changes: Any) -> PlanBrief:
    values: dict[str, Any] = {
        "status": PlanStatus.ARMED,
        "instrument_id": BYBIT.id,
        "analysis_instrument_id": BINANCE.id,
        "timeframe": Timeframe.H4,
        "side": Side.LONG,
        "setup_type": SetupType.WAVE_3,
        "counter_trend": False,
        "entry_kind": EntryKind.LIMIT,
        "entry": 104_250.0,
        "stop": 101_900.0,
        "target": 108_300.0,
        "rr": 2.4,
        "risk_usd": 250.0,
        "risk_pct": 0.01,
        "leverage": 4.0,
        "armed_on_creation": False,
        "armed_at": NOW,
    }
    return PlanBrief(**{**values, **changes})


def scenario_brief_of(sid: str = "s1", **changes: Any) -> ScenarioBrief:
    values: dict[str, Any] = {
        "id": sid,
        "instrument": BINANCE.key,
        "timeframe": Timeframe.D1,
        "pattern": Pattern.IMPULSE,
        "direction": Direction.UP,
        "position": "in wave 3",
        "rank": 1,
        "relative_confidence": 0.41,
    }
    return ScenarioBrief(**{**values, **changes})


def event(
    event_id: int,
    type: EventType,
    payload: Mapping[str, Any],
    *,
    ref_id: str | None = None,
    user_id: UUID | None = None,
    ts: datetime = NOW,
) -> FeedEvent:
    return FeedEvent(event_id, ts, type, ref_id, user_id, payload)


def plan_event(
    event_id: int, kind: str, plan_id: int = 7, user_id: UUID = TRADER_ID, ts: datetime = NOW
) -> FeedEvent:
    return event(
        event_id,
        EventType.PLAN,
        {"kind": kind, "plan_id": plan_id},
        ref_id=str(plan_id),
        user_id=user_id,
        ts=ts,
    )


def gap_event(
    event_id: int,
    action: str = "filled",
    *,
    gap: int = 3,
    tier: str = "primary",
    instrument: str = "BTC@cme-continuous",
    ts: datetime = NOW,
) -> FeedEvent:
    return event(
        event_id,
        EventType.GAP,
        {"action": action, "instrument": instrument, "tier": tier, "summary": f"gap {action}"},
        ref_id=str(gap),
        ts=ts,
    )


def health_event(event_id: int, status: str, instrument: str = BYBIT.key) -> FeedEvent:
    return event(
        event_id,
        EventType.HEALTH,
        {
            "kind": "feed",
            "instrument": instrument,
            "status": status,
            "last_bar_close": "2026-12-22T12:58:00+00:00",
        },
        ref_id=instrument,
    )


def scenario_event(
    event_id: int,
    kind: str,
    sid: str = "s1",
    *,
    rank: int | None = None,
    top_id: str | None = "s2",
    instrument: str = BINANCE.key,
) -> FeedEvent:
    return event(
        event_id,
        EventType.SCENARIO,
        {
            "kind": kind,
            "scenario_id": sid,
            "instrument": instrument,
            "as_of": NOW.isoformat(),
            "rank": rank,
            "top_id": top_id,
        },
        ref_id=sid,
    )


def invalidated_row(sid: str = "s1", last_rank: int | None = 1) -> EventRow:
    return EventRow(
        sid,
        NOW,
        ScenarioEventType.INVALIDATED,
        {"rule": "below the wave 1 high", "price": 92_506.5, "last_rank": last_rank},
    )


def target_row(zone: int, sid: str = "s1") -> EventRow:
    return EventRow(
        sid,
        NOW,
        ScenarioEventType.TARGET_HIT,
        {"zone": zone, "low": 108_100.0 + zone, "high": 108_900.0 + zone, "basis": ["1.618"]},
    )


def context(
    recipients: Sequence[Recipient],
    *,
    followers: Mapping[int, frozenset[UUID]] | None = None,
    plans: Mapping[tuple[UUID, int], PlanBrief] | None = None,
    scenarios: Mapping[str, ScenarioBrief] | None = None,
    scenario_events: Mapping[str, Sequence[EventRow]] | None = None,
    admins: frozenset[UUID] = frozenset({ADMIN_ID}),
) -> RouteContext:
    return RouteContext(
        now=NOW,
        analysis=AnalysisSettings(),
        by_key={i.key: i for i in INSTRUMENTS},
        by_id={i.id: i for i in INSTRUMENTS},
        followers=followers or {},
        admins=admins,
        recipients={r.user_id: r for r in recipients},
        plans=plans or {},
        scenarios=scenarios or {},
        scenario_events=scenario_events or {},
        web_url=WEB,
    )
