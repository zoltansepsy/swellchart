"""Routing per user (acceptance): which events alert whom, and with what."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from swellchart.alerts.model import FEED_STALE_GRACE, Recipient
from swellchart.alerts.rules import RouteContext, drafts_for_events
from swellchart.domain import AlertType, PlanStatus
from tests.alert_fakes import (
    NOW,
    context,
    gap_event,
    health_event,
    invalidated_row,
    plan_brief_of,
    plan_event,
    recipient,
    scenario_brief_of,
    scenario_event,
    target_row,
)
from tests.conftest import ADMIN_ID, TRADER_ID
from tests.data_fakes import BINANCE, BYBIT, CME_BTC

OTHER = uuid4()


def followers(*pairs: tuple[int, UUID]) -> dict[int, frozenset[UUID]]:
    out: dict[int, set[UUID]] = {}
    for instrument, user in pairs:
        out.setdefault(instrument, set()).add(user)
    return {k: frozenset(v) for k, v in out.items()}


def users(drafts: list) -> list[UUID]:  # type: ignore[type-arg]
    return sorted(d.user_id for d in drafts)


def test_a_plan_alerts_its_user_only() -> None:
    both = [recipient(), recipient(ADMIN_ID, admin=True)]
    ctx = context(
        both,
        followers=followers((BYBIT.id, ADMIN_ID), (BYBIT.id, TRADER_ID)),
        plans={(TRADER_ID, 7): plan_brief_of(status=PlanStatus.PROPOSED, armed_at=None)},
    )
    [d] = drafts_for_events([plan_event(1, "proposed")], ctx)
    assert (d.user_id, d.type, d.dedupe_key) == (TRADER_ID, AlertType.NEW_PLAN, "plan:7:proposed")
    assert d.feeds == (BYBIT.id, BINANCE.id)
    assert d.link == "http://app.test/plans?plan=7"
    assert "New plan · BTCUSDT · Bybit perp · 4h · Long" in d.message
    assert "Entry 104,250.0 · Stop 101,900.0 · T1 108,300.0 · R:R 2.4" in d.message
    assert "Risk $250 (1.0%) · 4×" in d.message
    assert d.message.endswith('<a href="http://app.test/plans?plan=7">Open in Swellchart</a>')


def test_plan_switches_and_closed_plans() -> None:
    off = context([recipient(new_plan=False)], plans={(TRADER_ID, 7): plan_brief_of()})
    assert drafts_for_events([plan_event(1, "proposed")], off) == []
    for status in (PlanStatus.EXPIRED, PlanStatus.DISMISSED, PlanStatus.TAKEN):
        gone = context([recipient()], plans={(TRADER_ID, 7): plan_brief_of(status=status)})
        assert drafts_for_events([plan_event(1, "proposed")], gone) == []
        assert drafts_for_events([plan_event(2, "armed")], gone) == []
    for kind in ("expired", "dismissed", "taken", "closed"):
        ctx = context([recipient()], plans={(TRADER_ID, 7): plan_brief_of()})
        assert drafts_for_events([plan_event(1, kind)], ctx) == []


def test_a_plan_armed_on_creation_gives_one_alert_in_any_batching() -> None:
    plan = plan_brief_of(armed_on_creation=True)
    ctx = context([recipient()], plans={(TRADER_ID, 7): plan})
    events = [plan_event(1, "proposed"), plan_event(2, "armed")]
    [d] = drafts_for_events(events, ctx)
    assert d.type is AlertType.NEW_PLAN
    assert "Entry already reached." in d.message
    assert drafts_for_events(events[1:], ctx) == []  # the armed event in a later batch


def test_entry_zone_alert() -> None:
    ctx = context([recipient(timezone="Europe/Budapest")], plans={(TRADER_ID, 7): plan_brief_of()})
    [d] = drafts_for_events([plan_event(2, "armed")], ctx)
    assert (d.type, d.dedupe_key) == (AlertType.PLAN_ENTRY_ZONE, "plan:7:armed")
    assert "Entry 104,250.0 reached at 14:05 CET. Stop 101,900.0 · T1 108,300.0." in d.message
    off = context([recipient(plan_entry_zone=False)], plans={(TRADER_ID, 7): plan_brief_of()})
    assert drafts_for_events([plan_event(2, "armed")], off) == []


def scenario_context(rank: int | None = 1, **recipient_settings: Any) -> RouteContext:
    return context(
        [
            recipient(**recipient_settings),
            recipient(ADMIN_ID, admin=True, **recipient_settings),
            recipient(OTHER),
        ],
        followers=followers((BINANCE.id, TRADER_ID), (BYBIT.id, ADMIN_ID)),
        scenarios={
            "s1": scenario_brief_of(),
            "s2": scenario_brief_of("s2", position="in wave B", relative_confidence=0.41),
        },
        scenario_events={"s1": [invalidated_row(last_rank=rank)]},
    )


def test_an_invalidated_count_reaches_followers_of_the_series_and_the_plan_instrument() -> None:
    drafts = drafts_for_events([scenario_event(1, "invalidated")], scenario_context())
    assert users(drafts) == [ADMIN_ID, TRADER_ID]  # never the non-follower
    message = drafts[0].message
    assert "Count invalidated · BTCUSDT · Binance spot · 1d" in message
    assert "#1 Impulse up (in wave 3) ended at 92,506.50: below the wave 1 high." in message
    assert "New top count: Impulse up, in wave B, relative likelihood 0.41." in message


def test_the_top_n_setting_limits_invalidations() -> None:
    for rank, expected in ((1, 2), (2, 2), (3, 0), (None, 0)):
        drafts = drafts_for_events([scenario_event(1, "invalidated")], scenario_context(rank=rank))
        assert len(drafts) == expected, rank
    none = scenario_context(scenario_invalidated_top_n=0)
    assert drafts_for_events([scenario_event(1, "invalidated")], none) == []


def test_no_count_left_and_superseded() -> None:
    drafts = drafts_for_events([scenario_event(1, "invalidated", top_id=None)], scenario_context())
    assert "No count is left on this timeframe." in drafts[0].message
    assert drafts_for_events([scenario_event(1, "superseded")], scenario_context()) == []


def test_targets_give_one_alert_per_zone_for_shown_counts() -> None:
    ctx = context(
        [recipient()],
        followers=followers((BINANCE.id, TRADER_ID)),
        scenarios={"s1": scenario_brief_of()},
        scenario_events={"s1": [target_row(0), target_row(1)]},
    )
    # The feed has one identical row per zone.
    events = [scenario_event(i, "target_hit", rank=5) for i in (1, 2)]
    drafts = drafts_for_events(events, ctx)
    assert [d.dedupe_key for d in drafts] == ["target:s1:0", "target:s1:1"]
    assert "#5 Impulse up: T1 108,100.00–108,900.00 (1.618)." in drafts[0].message
    assert drafts_for_events([scenario_event(1, "target_hit", rank=6)], ctx) == []
    off = context(
        [recipient(target_reached=False)],
        followers=followers((BINANCE.id, TRADER_ID)),
        scenarios={"s1": scenario_brief_of()},
        scenario_events={"s1": [target_row(0)]},
    )
    assert drafts_for_events(events[:1], off) == []


def gap_context(*recipients_: Recipient) -> RouteContext:
    return context(
        list(recipients_),
        followers=followers((CME_BTC.id, TRADER_ID), (CME_BTC.id, ADMIN_ID)),
    )


def test_gap_events_go_to_followers_of_the_market() -> None:
    ctx = gap_context(recipient(), recipient(ADMIN_ID, minor_gaps=True), recipient(OTHER))
    formed = drafts_for_events([gap_event(1, "formed")], ctx)
    assert users(formed) == [ADMIN_ID, TRADER_ID]
    assert formed[0].type is AlertType.NEW_GAP
    assert "New CME gap · BTC · CME continuous" in formed[0].message
    minor = drafts_for_events([gap_event(1, "formed", tier="minor")], ctx)
    assert users(minor) == [ADMIN_ID]
    for action in ("partial", "filled"):
        [a, _] = drafts_for_events([gap_event(2, action)], ctx)
        assert (a.type, a.dedupe_key) == (AlertType.GAP_FILLED, f"gap:3:{action}")
        assert a.link == "http://app.test/gaps?gap=3"
        assert a.feeds == (CME_BTC.id,)
    for action in ("reopened", "revised", "removed"):
        assert drafts_for_events([gap_event(3, action)], ctx) == []


def test_feed_alerts_go_to_admins_and_ignore_quiet_hours() -> None:
    quiet = ("00:00", "23:59")
    ctx = context(
        [recipient(quiet_hours=quiet), recipient(ADMIN_ID, admin=True, quiet_hours=quiet)],
        followers=followers((BYBIT.id, TRADER_ID)),
    )
    [stale] = drafts_for_events([health_event(1, "stale")], ctx)
    assert (stale.user_id, stale.type) == (ADMIN_ID, AlertType.FEED_STALE)
    # Never held by quiet hours; only the grace every "stale" waits.
    assert (stale.deliver_after, stale.held, stale.feeds) == (NOW + FEED_STALE_GRACE, False, ())
    assert "No bar since 12:58 UTC. Alerts that depend on it are paused." in stale.message
    [live] = drafts_for_events([health_event(2, "live")], ctx)
    assert live.type is AlertType.FEED_RECOVERED
    assert live.deliver_after == NOW
    assert live.link == "http://app.test/chart?instrument=BTCUSDT%40bybit-perp"


def test_quiet_hours_hold_an_alert_for_the_users_time_zone() -> None:
    ctx = gap_context(recipient(quiet_hours=("14:00", "15:00"), timezone="Europe/Budapest"))
    [d] = drafts_for_events([gap_event(1)], ctx)
    assert d.held
    assert d.deliver_after == datetime(2026, 12, 22, 14, 0, tzinfo=UTC)


def test_unlinked_and_invalid_settings_get_nothing_but_admin_feed_alerts() -> None:
    ctx = context(
        [recipient(ADMIN_ID, admin=True, broken=True)],
        followers=followers((CME_BTC.id, ADMIN_ID), (CME_BTC.id, TRADER_ID)),
    )
    assert drafts_for_events([gap_event(1)], ctx) == []
    [d] = drafts_for_events([health_event(2, "stale")], ctx)
    assert d.dedupe_window.total_seconds() == 30 * 60
    assert drafts_for_events([gap_event(1)], context([])) == []


def test_text_is_escaped() -> None:
    ctx = gap_context(recipient())
    e = gap_event(1)
    e = type(e)(e.id, e.ts, e.type, e.ref_id, e.user_id, {**e.payload, "summary": "a <b>&</b>"})
    [d] = drafts_for_events([e], ctx)
    assert "a &lt;b&gt;&amp;&lt;/b&gt;" in d.message
    assert d.summary == "Gap filled · BTC · CME continuous"


def test_a_count_that_had_left_the_list_is_not_announced() -> None:
    ctx = scenario_context()
    row = invalidated_row()
    departed = replace(row, payload={**row.payload, "was_current": False})
    ctx = replace(ctx, scenario_events={"s1": [departed]})
    assert drafts_for_events([scenario_event(1, "invalidated")], ctx) == []
