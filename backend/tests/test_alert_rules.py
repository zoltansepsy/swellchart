"""Routing per user (acceptance): which events alert whom, and with what."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest

from swellchart.alerts import messages
from swellchart.alerts.model import FEED_STALE_GRACE, UNHELD_ALERTS, FeedEvent, Recipient
from swellchart.alerts.rules import RouteContext, drafts_for_events, with_releases
from swellchart.data.frame import Instrument
from swellchart.domain import AccountReason, AlertType, EventType, PlanStatus, ReleaseEvent
from swellchart.releases.model import Release
from swellchart.roadmap import text as road_map_text
from swellchart.roadmap.model import Crossed, Transition, TransitionKind
from swellchart.trend import text as trend_text
from tests.alert_fakes import (
    NOW,
    context,
    event,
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
from tests.data_fakes import BINANCE, BITSTAMP, BYBIT, CME_BTC
from tests.road_map_fakes import OWNER_STAGES
from tests.trend_fakes import day as trend_day

OTHER = uuid4()
LATE = timedelta(hours=8)


def followers(*pairs: tuple[int, UUID]) -> dict[int, frozenset[UUID]]:
    out: dict[int, set[UUID]] = {}
    for instrument, user in pairs:
        out.setdefault(instrument, set()).add(user)
    return {k: frozenset(v) for k, v in out.items()}


def quote(market: Instrument) -> str:
    return urlencode({"i": market.key})[2:]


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


# The member's Bybit account ----------------------------------------------------------------------


def account_event(kind: str, **payload: Any) -> FeedEvent:
    return event(1, EventType.ACCOUNT, {"kind": kind, **payload}, user_id=TRADER_ID)


def account_context(**settings: Any) -> RouteContext:
    return context([recipient(**settings), recipient(ADMIN_ID, admin=True)])


POSITION: dict[str, Any] = {
    "symbol": "BTCUSDT",
    "position_idx": 0,
    "side": "long",
    "instrument_id": BYBIT.id,
}
ALWAYS_ON = {"quiet_hours": ("00:00", "23:59")}


@pytest.mark.parametrize(
    ("kind", "payload", "alert_type", "key", "text", "urgent"),
    [
        (
            "status",
            {"status": "stopped", "reason": "not_read_only", "key_version": 3},
            AlertType.ACCOUNT_KEY,
            "account:key:3:not_read_only",
            "Swellchart removed its copy and stopped the sync. Delete this key at Bybit now.",
            True,
        ),
        (
            "status",
            {"status": "blocked", "reason": "ip_mismatch", "key_version": 1},
            AlertType.ACCOUNT_KEY,
            "account:key:1:ip_mismatch",
            "Bind every address shown in Settings",
            True,
        ),
        (
            "key_expiry",
            {"days": 14, "expires_at": (NOW + timedelta(days=12)).isoformat()},
            AlertType.ACCOUNT_KEY_EXPIRY,
            "account:expiry:14",
            "Your key expires in 12 days",
            False,
        ),
        (
            "margin_mode",
            {"mode": "cross"},
            AlertType.ACCOUNT_MARGIN_MODE,
            "account:margin:cross",
            "in cross margin",
            False,
        ),
        (
            "sync_failing",
            {"since": NOW.isoformat(), "reason": "unavailable"},
            AlertType.ACCOUNT_SYNC_FAILING,
            "account:failing",
            "Bybit cannot be reached",
            False,
        ),
        (
            "no_stop",
            POSITION,
            AlertType.POSITION_NO_STOP,
            "position:BTCUSDT:0:long:-:no_stop",
            "Your long BTCUSDT position has no stop.",
            False,
        ),
        (
            "near_liquidation",
            POSITION | {"mark": "41000", "liq": "40000.0"},
            AlertType.POSITION_NEAR_LIQUIDATION,
            "position:BTCUSDT:0:long:-:liq",
            "mark price 41,000.0 is 2.5% from the liquidation price 40,000.0",
            True,
        ),
    ],
)
def test_each_account_alert_reaches_its_member_only(
    kind: str,
    payload: dict[str, Any],
    alert_type: AlertType,
    key: str,
    text: str,
    urgent: bool,
) -> None:
    [d] = drafts_for_events([account_event(kind, **payload)], account_context(**ALWAYS_ON))
    assert (d.user_id, d.type, d.dedupe_key, d.feeds) == (TRADER_ID, alert_type, key, ())
    assert text in d.message
    assert d.held is not urgent
    assert (alert_type in UNHELD_ALERTS) is urgent


def test_account_links_and_what_makes_no_alert() -> None:
    ctx = account_context()
    [d] = drafts_for_events([account_event("no_stop", **POSITION)], ctx)
    assert (d.ref_id, d.link) == ("BTCUSDT:0", "http://app.test/account")
    [d] = drafts_for_events([account_event("margin_mode", mode="portfolio")], ctx)
    assert d.link == "http://app.test/account"
    for kind, payload in (
        ("status", {"status": "blocked", "reason": "ip_mismatch", "key_version": 1}),
        ("key_expiry", {"days": 7, "expires_at": (NOW + timedelta(days=5)).isoformat()}),
        ("sync_failing", {"since": NOW.isoformat(), "reason": "unavailable"}),
    ):
        [d] = drafts_for_events([account_event(kind, **payload)], ctx)
        assert d.link == "http://app.test/settings/bybit", kind
    for silent in (
        account_event("status", status="failing", reason="unavailable", key_version=1),
        account_event("status", status="ok", reason=None, key_version=1),
        account_event("position", change="opened", symbol="BTCUSDT", position_idx=0),
        account_event("execution", count=1, symbols=["BTCUSDT"]),
        account_event("disconnected"),
    ):
        assert drafts_for_events([silent], ctx) == [], silent.payload
    # Near liquidation is for any symbol.
    other = POSITION | {"instrument_id": None, "symbol": "DOGEUSDT", "mark": "1.1", "liq": "1"}
    [d] = drafts_for_events([account_event("near_liquidation", **other)], ctx)
    assert "mark price 1.1 is 10.0% from the liquidation price 1." in d.message
    assert d.link == "http://app.test/account"
    # The key alert goes even when the member's settings no longer validate.
    broken = context([recipient(broken=True)])
    refused = account_event("status", status="stopped", reason="key_expired", key_version=1)
    assert len(drafts_for_events([refused], broken)) == 1
    assert drafts_for_events([refused], context([recipient(ADMIN_ID)])) == []


def test_every_reason_has_a_sentence() -> None:
    assert set(messages.ACCOUNT_REASONS) == set(AccountReason)


@pytest.mark.parametrize(
    ("reason", "said"),
    [
        (AccountReason.THIRD_PARTY_KEY, "keep “API Transaction” as its use"),
        (AccountReason.KEY_REJECTED, "Only accounts at bybit.com can be connected"),
        (AccountReason.KEY_REJECTED, "If you no longer have the secret, make a new key"),
        (AccountReason.MISSING_PERMISSION, "something Swellchart needs"),
        (AccountReason.MISSING_PERMISSION, "tell your admin"),
    ],
)
def test_a_refused_key_says_what_to_do_differently(reason: AccountReason, said: str) -> None:
    assert said in messages.ACCOUNT_REASONS[reason]


def test_a_trailing_stop_is_named() -> None:
    ctx = account_context()
    [d] = drafts_for_events([account_event("no_stop", **POSITION | {"trailing": True})], ctx)
    assert "position has no fixed stop." in d.message
    assert "trailing stop may not be active yet" in d.message
    [plain] = drafts_for_events([account_event("no_stop", **POSITION)], ctx)
    assert "position has no stop." in plain.message
    for reason in (AccountReason.NOT_READ_ONLY, AccountReason.CAN_WITHDRAW):
        assert "Delete this key at Bybit now." in messages.ACCOUNT_REASONS[reason]


FOUND = NOW  # Tuesday 2026-12-22 13:05 UTC


def timed_gap(action: str, **times: datetime | None) -> list[str]:
    """The messages of a gap event carrying these times, to a member in UTC and one in Budapest."""
    ctx = gap_context(recipient(), recipient(ADMIN_ID, admin=True, timezone="Europe/Budapest"))
    e = gap_event(1, action)
    extra = {k: None if v is None else v.isoformat() for k, v in times.items()}
    drafts = drafts_for_events([replace(e, payload={**e.payload, **extra})], ctx)
    by_user = {d.user_id: d.message for d in drafts}
    return [by_user[TRADER_ID], by_user[ADMIN_ID]]


def test_a_gap_alert_says_when_it_filled_in_each_members_time_zone() -> None:
    utc, budapest = timed_gap("filled", filled_at=FOUND - timedelta(hours=8, minutes=2))
    assert "\nFilled 05:03 UTC, found about 8 h later: the data arrived late.\n" in utc
    assert "\nFilled 06:03 CET, found about 8 h later: the data arrived late.\n" in budapest
    utc, _ = timed_gap("partial", entered_at=FOUND - timedelta(hours=14))
    assert "Entered 21 Dec 23:05 UTC, found about 14 h later" in utc
    utc, _ = timed_gap("formed", formed_at=FOUND - timedelta(minutes=59))
    assert "\nFormed 12:06 UTC.\n" in utc
    assert "arrived late" not in utc


def test_a_gap_event_without_the_time_keeps_the_old_text() -> None:
    plain = timed_gap("filled")
    assert plain == timed_gap("filled", filled_at=None)
    assert plain[0] == plain[1]
    assert "Filled " not in plain[0].split("</b>")[1]


def test_a_scenario_alert_names_its_bar_only_when_it_is_read_late() -> None:
    ctx = scenario_context()
    fresh = scenario_event(1, "invalidated")
    [on_time] = drafts_for_events([fresh], ctx)[:1]
    assert "Bar closed" not in on_time.message
    late = replace(fresh, ts=datetime.fromisoformat(str(fresh.payload["as_of"])) + LATE)
    [delayed] = drafts_for_events([late], ctx)[:1]
    assert "Bar closed " in delayed.message
    assert "found about 8 h later: the data arrived late." in delayed.message


def test_the_stale_text_says_what_delay_is_normal() -> None:
    ctx = context([recipient(ADMIN_ID, admin=True)])
    e = health_event(1, "stale")
    for seconds, normal in (
        (None, False),
        (60, False),
        (28_800, True),
    ):
        event = replace(e, payload={**e.payload, "delay_seconds": seconds})
        [d] = drafts_for_events([event], ctx)
        assert ("This data normally arrives about 8 h late. " in d.message) is normal
    old = replace(e, payload={**e.payload, "last_bar_close": "2026-12-21T12:58:00+00:00"})
    [d] = drafts_for_events([old], ctx)
    assert "No bar since 21 Dec 12:58 UTC." in d.message


SWITCHED: list[tuple[str, str, dict[str, Any]]] = [
    ("account_sync_failing", "sync_failing", {"since": NOW.isoformat(), "reason": "unavailable"}),
    ("account_margin_mode", "margin_mode", {"mode": "cross"}),
    ("position_no_stop", "no_stop", POSITION),
    ("position_near_liquidation", "near_liquidation", POSITION | {"mark": "41000", "liq": "40000"}),
]


@pytest.mark.parametrize(("switch", "kind", "payload"), SWITCHED)
def test_each_account_switch_turns_its_alert_off(
    switch: str, kind: str, payload: dict[str, Any]
) -> None:
    on = account_context(**{switch: True})
    assert len(drafts_for_events([account_event(kind, **payload)], on)) == 1
    off = account_context(**{switch: False})
    assert drafts_for_events([account_event(kind, **payload)], off) == []


def test_the_key_alerts_cannot_be_switched_off() -> None:
    ctx = account_context(
        account_sync_failing=False,
        account_margin_mode=False,
        position_no_stop=False,
        position_no_stop_other_symbols=False,
        position_near_liquidation=False,
    )
    for kind, payload in (
        ("status", {"status": "stopped", "reason": "key_rejected", "key_version": 1}),
        ("key_expiry", {"days": 1, "expires_at": (NOW + timedelta(hours=5)).isoformat()}),
    ):
        assert len(drafts_for_events([account_event(kind, **payload)], ctx)) == 1, kind


@pytest.mark.parametrize("instrument_id", [None, BINANCE.id])
def test_a_missing_stop_on_another_market_has_its_own_switch(instrument_id: int | None) -> None:
    """A market Swellchart does not have, and one plans are not made on."""
    e = account_event(
        "no_stop", **POSITION | {"instrument_id": instrument_id, "symbol": "DOGEUSDT"}
    )
    assert drafts_for_events([e], account_context()) == []
    [d] = drafts_for_events([e], account_context(position_no_stop_other_symbols=True))
    assert d.link == "http://app.test/account"
    off = account_context(position_no_stop=False, position_no_stop_other_symbols=True)
    assert drafts_for_events([e], off) == []


def test_near_liquidation_ignores_quiet_hours_but_obeys_its_switch() -> None:
    e = account_event("near_liquidation", **POSITION | {"mark": "41000", "liq": "40000"})
    [d] = drafts_for_events([e], account_context(**ALWAYS_ON))
    assert not d.held
    off = account_context(**ALWAYS_ON, position_near_liquidation=False)
    assert drafts_for_events([e], off) == []


# Road maps ---------------------------------------------------------------------------------------


def road_map_event(
    kind: TransitionKind,
    *,
    stage: int = 0,
    price: float = 32_990.0,
    level: float = 33_000.0,
    extreme: float | None = None,
    crossed: Crossed | None = None,
    visit: int = 1,
    at: datetime = NOW,
    name: str = "Crash and recovery",
) -> FeedEvent:
    t = Transition(kind, stage, at, price, visit, level, extreme, crossed)
    payload = road_map_text.payload(5, name, OWNER_STAGES, BINANCE.key, 0.01, t)
    return event(1, EventType.ROAD_MAP, payload, user_id=TRADER_ID)


@pytest.mark.parametrize(
    ("e", "alert_type", "key", "said"),
    [
        (
            road_map_event("entered", extreme=32_990.0),
            AlertType.ROAD_MAP_ZONE,
            "road_map:5:1:entered:1",
            [
                "Road map: zone reached · BTCUSDT · Binance spot",
                "“Crash and recovery”, stage 1 of 4: down to 31,000–33,000.",
                "Price reached 32,990.",
                "Reached 13:05 UTC.",
            ],
        ),
        (
            road_map_event("stage_done", price=34_600.0, extreme=31_420.0, level=34_562.0),
            AlertType.ROAD_MAP_STAGE_DONE,
            "road_map:5:1:stage_done:1",
            [
                "stage 1 of 4 is done. Price turned back from 31,420 and closed at 34,600.",
                "Now stage 2: up to 90,000–100,000.",
                "Done 13:05 UTC.",
            ],
        ),
        (
            road_map_event("completed", stage=3, price=180_000.0, extreme=201_000.0, visit=4),
            AlertType.ROAD_MAP_STAGE_DONE,
            "road_map:5:4:completed:4",
            ["stage 4 of 4 is done, and so is the road map."],
        ),
        (
            road_map_event(
                "cancelled",
                price=64_700.0,
                level=64_603.12,
                crossed=Crossed("above", 64_603.12, own=True),
            ),
            AlertType.ROAD_MAP_CANCELLED,
            "road_map:5:1:cancelled:1",
            ["price went above 64,603.12 (your level), to 64,700.", "Follow again"],
        ),
        (
            road_map_event(
                "cancelled",
                stage=1,
                price=30_900.0,
                level=31_000.0,
                visit=2,
                crossed=Crossed("below", 31_000.0, own=False),
            ),
            AlertType.ROAD_MAP_CANCELLED,
            "road_map:5:2:cancelled:2",
            ["price went below 31,000 (from the stage before), to 30,900."],
        ),
        (
            road_map_event("stage_done", stage=2, price=3_700.0, extreme=2_900.0, visit=3),
            AlertType.ROAD_MAP_STAGE_DONE,
            "road_map:5:3:stage_done:3",
            ["Now stage 4: up, above 126,199.63."],
        ),
        (
            road_map_event("entered", stage=3, price=126_200.0, level=126_199.63, visit=4),
            AlertType.ROAD_MAP_ZONE,
            "road_map:5:4:entered:4",
            ["stage 4 of 4: up, above 126,199.63.", "Price reached 126,200."],
        ),
    ],
)
def test_each_road_map_transition_alerts_its_member_only(
    e: FeedEvent, alert_type: AlertType, key: str, said: list[str]
) -> None:
    ctx = context(
        [recipient(), recipient(ADMIN_ID, admin=True)],
        followers=followers((BINANCE.id, ADMIN_ID), (BINANCE.id, TRADER_ID)),
    )
    [d] = drafts_for_events([e], ctx)
    assert (d.user_id, d.type, d.dedupe_key) == (TRADER_ID, alert_type, key)
    assert (d.ref_id, d.feeds) == ("5", (BINANCE.id,))
    assert d.link == "http://app.test/road-maps?road_map=5"
    for text in said:
        assert text in d.message


def test_road_map_alerts_have_one_switch_and_are_held_in_quiet_hours() -> None:
    events = [
        road_map_event("entered"),
        road_map_event("stage_done", extreme=31_420.0),
        road_map_event("cancelled", crossed=Crossed("above", 64_603.12, own=True)),
    ]
    assert drafts_for_events(events, context([recipient(road_map=False)])) == []
    held = drafts_for_events(events, context([recipient(quiet_hours=("12:00", "14:00"))]))
    assert [d.held for d in held] == [True, True, True]


def test_a_road_map_alert_read_late_says_so_and_escapes_the_name() -> None:
    e = road_map_event("entered", at=NOW - LATE, name="<b>A & B</b>")
    [d] = drafts_for_events([e], context([recipient()]))
    assert "found about 8 h later: the data arrived late." in d.message
    assert "&lt;b&gt;A &amp; B&lt;/b&gt;" in d.message


def test_what_makes_no_road_map_alert() -> None:
    ctx = context([recipient()])
    real = road_map_event("entered")
    for e in (
        event(1, EventType.ROAD_MAP, road_map_text.changed(5), user_id=TRADER_ID),
        replace(real, payload={**real.payload, "kind": "moved"}),
        replace(real, payload={**real.payload, "instrument": "GONE@nowhere-spot"}),
        replace(real, payload={"kind": "entered"}),
        replace(real, user_id=None),
        replace(real, user_id=OTHER),  # no chat: and the trader is not told instead
    ):
        assert drafts_for_events([e], ctx) == []


# Trend filter ------------------------------------------------------------------------------------


def trend_event(before: float, after: float, *, known_day: int = 0) -> FeedEvent:
    """The change of day `known_day` + 1's close, found when NOW is."""
    payload = trend_text.change(
        trend_day(known_day, before),
        trend_day(known_day + 1, after, votes_up=3, score=0.5, volatility=0.52),
        0.05,
    )
    assert payload is not None
    payload["known_at"] = NOW.replace(hour=0, minute=0).isoformat()
    return event(1, EventType.TREND_FILTER, payload, ref_id=BITSTAMP.key)


def trend_context(*recipients_: Recipient) -> RouteContext:
    return context(
        list(recipients_),
        followers=followers((BINANCE.id, TRADER_ID), (BYBIT.id, ADMIN_ID), (BITSTAMP.id, OTHER)),
    )


@pytest.mark.parametrize(
    ("before", "after", "title", "line"),
    [
        (0.62, 0.0, "Trend filter: flat", "Stand aside on the long side. Size limit 0%, was 62%."),
        (0.0, 0.39, "Trend filter: up (3 of 4)", "Size limit for longs 39%, was 0%."),
        (
            0.62,
            0.45,
            "Trend filter: size limit 45%",
            "Was 62%. The trend is up on 3 of 4 look-backs.",
        ),
    ],
)
def test_a_trend_filter_change_reaches_followers_of_either_series(
    before: float, after: float, title: str, line: str
) -> None:
    ctx = trend_context(recipient(), recipient(ADMIN_ID, admin=True), recipient(OTHER))
    drafts = drafts_for_events([trend_event(before, after)], ctx)
    assert users(drafts) == [ADMIN_ID, TRADER_ID]  # not who follows only Bitstamp
    d = drafts[0]
    assert (d.type, d.feeds) == (AlertType.TREND_FILTER, ())
    assert d.dedupe_key == f"trend_filter:{NOW.date()}"
    assert d.link == f"http://app.test/chart?instrument={quote(BINANCE)}"
    assert d.summary == title
    assert line in d.message
    assert "Volatility 52% a year. Risk control only: your plans and sizes are unchanged." in (
        d.message
    )
    assert "Daily close 00:00 UTC, found" in d.message
    for word in ("profit", "gain", "return", "buy", "sell"):
        assert word not in d.message.lower()


def test_the_trend_filter_alert_has_a_switch_and_is_held_in_quiet_hours() -> None:
    e = trend_event(0.62, 0.0)
    assert drafts_for_events([e], trend_context(recipient(trend_filter=False))) == []
    [held] = drafts_for_events([e], trend_context(recipient(quiet_hours=("12:00", "14:00"))))
    assert held.held


# The line about a US release (#113) ---------------------------------------------------------------

_RELEASE = Release(NOW + timedelta(minutes=40), ReleaseEvent.CPI)
_LINE = "CPI in 40 minutes (14:45 CET): moves are larger than usual around releases."
_MARKET_ALERTS = {
    AlertType.NEW_PLAN,
    AlertType.PLAN_ENTRY_ZONE,
    AlertType.SCENARIO_INVALIDATED,
    AlertType.TARGET_REACHED,
    AlertType.GAP_FILLED,
    AlertType.NEW_GAP,
    AlertType.GAP_PROXIMITY,
    AlertType.ROAD_MAP_ZONE,
    AlertType.ROAD_MAP_STAGE_DONE,
    AlertType.ROAD_MAP_CANCELLED,
    AlertType.POSITION_NO_STOP,
    AlertType.POSITION_NEAR_LIQUIDATION,
    AlertType.PRICE_MOVE,
}


# Every alert type there is: one not listed above, such as a daily close, gets no line.
@pytest.mark.parametrize("alert_type", AlertType)
def test_which_alerts_say_that_a_release_is_close(alert_type: AlertType) -> None:
    text = messages.Text("title", "<b>title</b>")
    tz = ZoneInfo("Europe/Budapest")
    found = with_releases(text, alert_type, [_RELEASE], NOW, tz)
    expected = f"<b>title</b>\n{_LINE}" if alert_type in _MARKET_ALERTS else text.body
    assert (found.summary, found.body) == ("title", expected)


def test_the_release_line_is_in_the_members_zone() -> None:
    ctx = context(
        [recipient(timezone="Europe/Budapest")],
        plans={(TRADER_ID, 7): plan_brief_of(status=PlanStatus.PROPOSED, armed_at=None)},
    )
    [plain] = drafts_for_events([plan_event(1, "proposed")], ctx)
    assert "releases" not in plain.message
    [warned] = drafts_for_events([plan_event(1, "proposed")], replace(ctx, releases=(_RELEASE,)))
    assert f"\n{_LINE}\n<a href=" in warned.message


def test_a_trend_filter_alert_has_no_release_line() -> None:
    ctx = replace(trend_context(recipient()), releases=(_RELEASE,))
    [draft] = drafts_for_events([trend_event(0.62, 0.0)], ctx)
    assert "releases" not in draft.message
