"""Which events alert whom, with what text (spec: UI, alerts and API › Alerts; Users and access ›
Engine, alerts and copilot). Pure: the engine reads everything first and puts it in a
`RouteContext`."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from swellchart.alerts import messages
from swellchart.alerts.model import FEED_STALE_GRACE, AlertDraft, FeedEvent, Recipient
from swellchart.alerts.quiet import quiet_until
from swellchart.alerts.sources import PlanBrief, ScenarioBrief
from swellchart.data.frame import Instrument
from swellchart.data.health import delay_text
from swellchart.domain import (
    AccountReason,
    AccountStatus,
    AlertType,
    EventType,
    MarginMode,
    PlanStatus,
    ScenarioEventType,
    Side,
)
from swellchart.releases.model import Release
from swellchart.releases.text import warning_line
from swellchart.settings import AlertSettings, AnalysisSettings
from swellchart.waves.lifecycle import EventRow

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RouteContext:
    now: datetime
    analysis: AnalysisSettings
    by_key: Mapping[str, Instrument]
    by_id: Mapping[int, Instrument]
    followers: Mapping[int, frozenset[UUID]]  # instrument id -> members following it
    admins: frozenset[UUID]
    recipients: Mapping[UUID, Recipient]  # linked, unblocked chats of active members
    plans: Mapping[tuple[UUID, int], PlanBrief]
    scenarios: Mapping[str, ScenarioBrief]
    scenario_events: Mapping[str, Sequence[EventRow]]
    web_url: str | None
    releases: Sequence[Release] = ()  # the US releases whose warning window holds `now` (#113)


def audience(instrument_key: str, ctx: RouteContext) -> frozenset[UUID]:
    """The followers of an instrument; the BTC wave series also reaches the followers of the
    plan instrument, as plans are made for followers of either."""
    keys = [instrument_key]
    if instrument_key == ctx.analysis.data.wave_series_btc:
        keys.append(ctx.analysis.data.plan_instrument)
    users: set[UUID] = set()
    for key in keys:
        instrument = ctx.by_key.get(key)
        if instrument is not None:
            users |= ctx.followers.get(instrument.id, frozenset())
    return frozenset(users)


def followed_key(e: FeedEvent, analysis: AnalysisSettings) -> str:
    """The instrument whose followers a shared event is for. The trend filter reads Bitstamp,
    which is not watched, and speaks to the followers of the BTC wave series."""
    if e.type is EventType.TREND_FILTER:
        return analysis.data.wave_series_btc
    return str(e.payload.get("instrument"))


def wants(
    s: AlertSettings,
    t: AlertType,
    *,
    rank: int | None = None,
    minor: bool = False,
    other: bool = False,
) -> bool:
    match t:
        case AlertType.NEW_PLAN:
            return s.new_plan
        case AlertType.PLAN_ENTRY_ZONE:
            return s.plan_entry_zone
        case AlertType.SCENARIO_INVALIDATED:
            return rank is not None and 1 <= rank <= s.scenario_invalidated_top_n
        case AlertType.TARGET_REACHED:
            return s.target_reached
        case AlertType.GAP_FILLED:
            return s.gap_filled and (not minor or s.minor_gaps)
        case AlertType.NEW_GAP:
            return s.new_primary_gap and (not minor or s.minor_gaps)
        case AlertType.GAP_PROXIMITY:
            return s.gap_proximity
        case AlertType.DAILY_BRIEF:
            return s.daily_brief
        case AlertType.FEED_STALE | AlertType.FEED_RECOVERED | AlertType.TEST:
            return True
        case AlertType.ACCOUNT_KEY | AlertType.ACCOUNT_KEY_EXPIRY:
            return True  # without a working key every other account alert is silent
        case AlertType.ACCOUNT_SYNC_FAILING:
            return s.account_sync_failing
        case AlertType.ACCOUNT_MARGIN_MODE:
            return s.account_margin_mode
        case AlertType.POSITION_NO_STOP:
            return s.position_no_stop and (not other or s.position_no_stop_other_symbols)
        case AlertType.POSITION_NEAR_LIQUIDATION:
            return s.position_near_liquidation
        case AlertType.ROAD_MAP_ZONE | AlertType.ROAD_MAP_STAGE_DONE | AlertType.ROAD_MAP_CANCELLED:
            return s.road_map
        case AlertType.TREND_FILTER:
            return s.trend_filter
        case AlertType.RELEASE_HEADS_UP:
            return s.release_heads_up
        case AlertType.PRICE_MOVE:
            return s.price_move
        case AlertType.NEWS:
            return (
                s.news_hack_outage
                or s.news_etf
                or s.news_regulation
                or s.news_macro
                or s.news_exchange
            )


def make_draft(
    r: Recipient,
    now: datetime,
    *,
    type: AlertType,
    dedupe_key: str,
    summary: str,
    message: str,
    link: str | None,
    ref_id: str | None,
    event_id: int | None,
    feeds: Sequence[int],
    urgent: bool = False,
    payload: Mapping[str, Any] | None = None,
) -> AlertDraft:
    s = r.settings or AlertSettings()
    deliver = None if urgent else quiet_until(now, s.quiet_hours, ZoneInfo(s.timezone))
    deliver_after = deliver or now
    return AlertDraft(
        user_id=r.user_id,
        type=type,
        dedupe_key=dedupe_key,
        dedupe_window=timedelta(minutes=s.dedupe_window_minutes),
        summary=summary,
        message=message,
        link=link,
        ref_id=ref_id,
        event_id=event_id,
        feeds=tuple(feeds),
        deliver_after=deliver_after,
        held=deliver_after > now,
        payload=payload or {},
    )


@dataclass(frozen=True, slots=True)
class _Alert:
    """One alert for everyone in `users` who wants it; `text` may differ by user's time zone."""

    type: AlertType
    key: str
    text: Mapping[UUID, messages.Text]
    link: str | None
    ref_id: str | None
    feeds: Sequence[int]
    users: frozenset[UUID]
    rank: int | None = None
    minor: bool = False
    other: bool = False  # a position on a market plans are not made on
    payload: Mapping[str, Any] | None = None


def _tz(r: Recipient) -> ZoneInfo:
    return ZoneInfo((r.settings or AlertSettings()).timezone)


def _same(users: frozenset[UUID], text: messages.Text) -> dict[UUID, messages.Text]:
    return {u: text for u in users}


def _dated(
    ctx: RouteContext,
    users: frozenset[UUID],
    text: messages.Text,
    line: Callable[[ZoneInfo], str],
) -> dict[UUID, messages.Text]:
    """The text with a line in each member's time zone; only members with a chat."""
    return {
        u: messages.with_line(text, line(_tz(ctx.recipients[u])))
        for u in users
        if u in ctx.recipients
    }


def _happened(
    ctx: RouteContext,
    users: frozenset[UUID],
    text: messages.Text,
    verb: str,
    at: datetime,
    found: datetime,
) -> dict[UUID, messages.Text]:
    return _dated(ctx, users, text, lambda tz: messages.happened(verb, at, found, tz, ctx.now))


def _plan_alerts(e: FeedEvent, ctx: RouteContext) -> list[_Alert]:
    kind, plan_id = e.payload.get("kind"), e.payload.get("plan_id")
    if e.user_id is None or not isinstance(plan_id, int) or kind not in ("proposed", "armed"):
        return []
    plan = ctx.plans.get((e.user_id, plan_id))
    recipient = ctx.recipients.get(e.user_id)
    if plan is None or recipient is None:
        return []
    market = ctx.by_id.get(plan.instrument_id)
    if market is None:
        return []
    if kind == "proposed":
        if plan.status not in (PlanStatus.PROPOSED, PlanStatus.ARMED):
            return []
        alert_type, text = (
            AlertType.NEW_PLAN,
            messages.new_plan(market, plan, _tz(recipient), ctx.now),
        )
    else:
        # An armed plan that expired in the same step is moot; one armed when it was made was
        # already announced by its new-plan alert.
        if plan.status is not PlanStatus.ARMED or plan.armed_on_creation:
            return []
        alert_type = AlertType.PLAN_ENTRY_ZONE
        text = messages.plan_entry_zone(market, plan, _tz(recipient), ctx.now)
    return [
        _Alert(
            alert_type,
            f"plan:{plan_id}:{kind}",
            {e.user_id: text},
            messages.screen_link(ctx.web_url, "/plans", plan=str(plan_id)),
            str(plan_id),
            (plan.instrument_id, plan.analysis_instrument_id),
            frozenset({e.user_id}),
        )
    ]


def _scenario_alerts(e: FeedEvent, ctx: RouteContext) -> list[_Alert]:
    p = e.payload
    kind, sid, key = p.get("kind"), p.get("scenario_id"), p.get("instrument")
    if kind not in ("invalidated", "target_hit") or not isinstance(sid, str):
        return []
    market = ctx.by_key.get(str(key))
    scenario = ctx.scenarios.get(sid)
    if market is None or scenario is None:
        log.debug("alerts: no scenario or instrument for event %s", e.id)
        return []
    as_of = datetime.fromisoformat(str(p.get("as_of")))
    rows = [r for r in ctx.scenario_events.get(sid, ()) if r.ts == as_of]
    users = audience(market.key, ctx)
    link = messages.screen_link(ctx.web_url, "/scenarios", scenario=sid)
    if kind == "invalidated":
        row = next((r for r in rows if r.type is ScenarioEventType.INVALIDATED), None)
        # A count that had already left the list is not news, whatever its last rank was.
        if row is None or not row.payload.get("was_current", True):
            return []
        rank = row.payload.get("last_rank")
        if rank is None:
            return []
        top_id = p.get("top_id")
        text = messages.scenario_invalidated(
            market,
            scenario,
            rank=rank,
            price=float(row.payload["price"]),
            rule=str(row.payload["rule"]),
            top=ctx.scenarios.get(str(top_id)) if top_id else None,
        )
        return [
            _Alert(
                AlertType.SCENARIO_INVALIDATED,
                f"scenario:{sid}:invalidated",
                _late_bar(ctx, users, text, as_of, e.ts),
                link,
                sid,
                (market.id,),
                users,
                rank=rank,
            )
        ]
    rank = p.get("rank")
    if rank is None or rank > ctx.analysis.waves.shown_per_timeframe:
        return []
    out: list[_Alert] = []
    for row in rows:
        if row.type is not ScenarioEventType.TARGET_HIT:
            continue
        zone = int(row.payload["zone"])
        text = messages.target_reached(
            market,
            scenario,
            rank=rank,
            zone=zone,
            low=float(row.payload["low"]),
            high=float(row.payload["high"]),
            basis=[str(b) for b in row.payload.get("basis", ())],
        )
        out.append(
            _Alert(
                AlertType.TARGET_REACHED,
                f"target:{sid}:{zone}",
                _late_bar(ctx, users, text, as_of, e.ts),
                link,
                sid,
                (market.id,),
                users,
            )
        )
    return out


def _late_bar(
    ctx: RouteContext,
    users: frozenset[UUID],
    text: messages.Text,
    as_of: datetime,
    found: datetime,
) -> dict[UUID, messages.Text]:
    """Says which bar it was, only when it was read hours after it closed."""
    if delay_text(found - as_of) is None:
        return _same(users, text)
    return _happened(ctx, users, text, "Bar closed", as_of, found)


# What the alert says happened, and the payload's time for it.
_GAP_TIMES = {
    "formed": ("Formed", "formed_at"),
    "partial": ("Entered", "entered_at"),
    "filled": ("Filled", "filled_at"),
}


def _gap_alerts(e: FeedEvent, ctx: RouteContext) -> list[_Alert]:
    p = e.payload
    action = p.get("action")
    market = ctx.by_key.get(str(p.get("instrument")))
    if market is None or e.ref_id is None or action not in ("formed", "partial", "filled"):
        return []
    titles = {"formed": "New CME gap", "partial": "Gap partly filled", "filled": "Gap filled"}
    users = ctx.followers.get(market.id, frozenset())
    text = messages.gap_event(market, titles[action], str(p.get("summary", "")))
    verb, field = _GAP_TIMES[action]
    raw = p.get(field)
    texts = (
        _happened(ctx, users, text, verb, datetime.fromisoformat(str(raw)), e.ts)
        if raw
        else _same(users, text)
    )
    return [
        _Alert(
            AlertType.NEW_GAP if action == "formed" else AlertType.GAP_FILLED,
            f"gap:{e.ref_id}:{action}",
            texts,
            messages.screen_link(ctx.web_url, "/gaps", gap=e.ref_id),
            e.ref_id,
            (market.id,),
            users,
            minor=p.get("tier") == "minor",
        )
    ]


def _health_alerts(e: FeedEvent, ctx: RouteContext) -> list[_Alert]:
    p = e.payload
    market = ctx.by_key.get(str(p.get("instrument")))
    status = p.get("status")
    if p.get("kind") != "feed" or market is None or status not in ("stale", "live"):
        return []
    users = ctx.admins
    if status == "stale":
        alert_type = AlertType.FEED_STALE
        raw = p.get("last_bar_close")
        closed = datetime.fromisoformat(str(raw)) if raw else None
        seconds = p.get("delay_seconds")  # not in rows written before #80
        delay = delay_text(timedelta(seconds=seconds)) if isinstance(seconds, int) else None
        texts = {
            u: messages.feed_stale(market, closed, _tz(ctx.recipients[u]), ctx.now, delay)
            for u in users
            if u in ctx.recipients
        }
    else:
        alert_type = AlertType.FEED_RECOVERED
        texts = _same(users, messages.feed_recovered(market))
    return [
        _Alert(
            alert_type,
            f"feed:{market.key}:{status}",
            texts,
            messages.screen_link(ctx.web_url, "/chart", instrument=market.key),
            market.key,
            (),  # never paused: these alerts are about the feed
            users,
            payload={"instrument_id": market.id},  # checked against the feed before sending
        )
    ]


def _account_alerts(e: FeedEvent, ctx: RouteContext) -> list[_Alert]:
    """A member's own account: only ever that member. `feeds` is empty: a stale market feed does
    not pause these."""
    p = e.payload
    kind = p.get("kind")
    recipient = ctx.recipients.get(e.user_id) if e.user_id is not None else None
    if e.user_id is None or recipient is None:
        return []
    market = ctx.by_id.get(p.get("instrument_id") or 0)
    episode: dict[str, Any] | None = None  # of a position: checked again before sending
    other = False
    if kind == "status":
        status = AccountStatus(p["status"])
        if status not in (AccountStatus.STOPPED, AccountStatus.BLOCKED):
            return []
        reason = AccountReason(p["reason"])
        alert_type = AlertType.ACCOUNT_KEY
        key = f"account:key:{int(p['key_version'])}:{reason.value}"
        ref = str(kind)
        text = messages.account_key(status, reason)
    elif kind == "key_expiry":
        days = int(p["days"])
        alert_type, key, ref = AlertType.ACCOUNT_KEY_EXPIRY, f"account:expiry:{days}", str(kind)
        expires = datetime.fromisoformat(str(p["expires_at"]))
        text = messages.key_expiry(expires, _tz(recipient), ctx.now)
    elif kind == "margin_mode":
        mode = MarginMode(p["mode"])
        alert_type, ref = AlertType.ACCOUNT_MARGIN_MODE, str(kind)
        key = f"account:margin:{mode.value}"
        text = messages.margin_mode(mode)
    elif kind == "sync_failing":
        alert_type, key, ref = AlertType.ACCOUNT_SYNC_FAILING, "account:failing", str(kind)
        since = datetime.fromisoformat(str(p["since"]))
        text = messages.sync_failing(since, AccountReason(p["reason"]), _tz(recipient), ctx.now)
    elif kind in ("no_stop", "near_liquidation"):
        symbol, side = str(p["symbol"]), Side(p["side"])
        ref = f"{symbol}:{int(p['position_idx'])}"
        opened_at = p.get("opened_at")
        episode = {"side": side.value, "opened_at": opened_at}
        # One key per time the flag was set: a stop removed again, or a price that comes near
        # again, is a new warning.
        warning = f"position:{ref}:{side.value}:{p.get('flagged_at') or '-'}"
        if kind == "no_stop":
            # Plans are made on one instrument; other markets have their own switch.
            other = market is None or market.key != ctx.analysis.data.plan_instrument
            alert_type, key = AlertType.POSITION_NO_STOP, f"{warning}:no_stop"
            text = messages.no_stop(symbol, side, trailing=bool(p.get("trailing")))
        else:
            alert_type, key = AlertType.POSITION_NEAR_LIQUIDATION, f"{warning}:liq"
            tick = None if market is None else market.tick_size
            text = messages.near_liquidation(
                symbol, side, mark=str(p["mark"]), liq=str(p["liq"]), tick=tick
            )
    else:
        return []  # a position, fill or disconnection: news for the app, not an alert
    screen = "/account" if alert_type in _ON_ACCOUNT_SCREEN else "/settings/bybit"
    link = messages.screen_link(ctx.web_url, screen)
    users = frozenset({e.user_id})
    return [
        _Alert(
            alert_type,
            key,
            {e.user_id: text},
            link,
            ref,
            (),
            users,
            other=other,
            payload=episode,
        )
    ]


# The payload's kind, the alert's type, and what it says happened.
_ROAD_MAP_KINDS = {
    "entered": (AlertType.ROAD_MAP_ZONE, "Reached"),
    "stage_done": (AlertType.ROAD_MAP_STAGE_DONE, "Done"),
    "completed": (AlertType.ROAD_MAP_STAGE_DONE, "Done"),
    "cancelled": (AlertType.ROAD_MAP_CANCELLED, "Cancelled"),
}


def _road_map_alerts(e: FeedEvent, ctx: RouteContext) -> list[_Alert]:
    """A member's own road map: only ever that member. "changed" rows say nothing."""
    p = e.payload
    kind = str(p.get("kind"))
    market = ctx.by_key.get(str(p.get("instrument")))
    if e.user_id is None or market is None or kind not in _ROAD_MAP_KINDS:
        return []
    alert_type, verb = _ROAD_MAP_KINDS[kind]
    map_id = int(p["road_map_id"])
    users = frozenset({e.user_id})
    text = messages.road_map(kind, p, market)
    at = datetime.fromisoformat(str(p["at"]))
    return [
        _Alert(
            alert_type,
            # The transition: alert_road_map_once_idx allows each once.
            f"road_map:{map_id}:{int(p['stage'])}:{kind}:{int(p['visit'])}",
            _happened(ctx, users, text, verb, at, e.ts),
            messages.screen_link(ctx.web_url, "/road-maps", road_map=str(map_id)),
            str(map_id),
            (market.id,),
            users,
        )
    ]


def _trend_filter_alerts(e: FeedEvent, ctx: RouteContext) -> list[_Alert]:
    known_at = datetime.fromisoformat(str(e.payload["known_at"]))
    users = audience(followed_key(e, ctx.analysis), ctx)
    text = messages.trend_filter(e.payload)
    return [
        _Alert(
            AlertType.TREND_FILTER,
            f"trend_filter:{known_at.date()}",
            _happened(ctx, users, text, "Daily close", known_at, e.ts),
            messages.screen_link(
                ctx.web_url, "/chart", instrument=ctx.analysis.data.wave_series_btc
            ),
            e.ref_id,
            (),  # a daily close: a stale minute feed does not pause it
            users,
        )
    ]


_ROUTES = {
    EventType.PLAN: _plan_alerts,
    EventType.SCENARIO: _scenario_alerts,
    EventType.GAP: _gap_alerts,
    EventType.HEALTH: _health_alerts,
    EventType.ACCOUNT: _account_alerts,
    EventType.ROAD_MAP: _road_map_alerts,
    EventType.TREND_FILTER: _trend_filter_alerts,
}

# Sent in quiet hours too, and without settings that validate.
_URGENT = (
    AlertType.FEED_STALE,
    AlertType.FEED_RECOVERED,
    AlertType.ACCOUNT_KEY,
    AlertType.POSITION_NEAR_LIQUIDATION,
)

# Alerts about the market say when a US release is close (#113). A new market alert is added here.
_NEAR_RELEASE = (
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
)


def with_releases(
    text: messages.Text,
    alert_type: AlertType,
    releases: Sequence[Release],
    now: datetime,
    tz: ZoneInfo,
) -> messages.Text:
    """A market alert's text, with a line for each release that is close."""
    if alert_type in _NEAR_RELEASE:
        for r in releases:
            text = messages.with_line(text, warning_line(r, now, tz))
    return text


# Account alerts about the account itself link there; the others to the connection's settings.
_ON_ACCOUNT_SCREEN = (
    AlertType.ACCOUNT_MARGIN_MODE,
    AlertType.POSITION_NO_STOP,
    AlertType.POSITION_NEAR_LIQUIDATION,
)


def drafts_for_events(events: Sequence[FeedEvent], ctx: RouteContext) -> list[AlertDraft]:
    drafts: list[AlertDraft] = []
    targets: set[tuple[UUID, str]] = set()  # two zones hit at once arrive as two identical rows
    for e in events:
        route = _ROUTES.get(e.type)
        if route is None:
            continue
        try:
            alerts = route(e, ctx)
        except (KeyError, TypeError, ValueError):
            # A row this code cannot read must not stop every later alert.
            log.exception("alerts: event %s could not be read", e.id)
            continue
        for alert in alerts:
            for user_id in sorted(alert.users):
                recipient = ctx.recipients.get(user_id)
                if recipient is None:
                    continue
                if recipient.settings is None and alert.type not in _URGENT:
                    continue
                if not wants(
                    recipient.settings or AlertSettings(),
                    alert.type,
                    rank=alert.rank,
                    minor=alert.minor,
                    other=alert.other,
                ):
                    continue
                if alert.type is AlertType.TARGET_REACHED:
                    if (user_id, alert.key) in targets:
                        continue
                    targets.add((user_id, alert.key))
                text = with_releases(
                    alert.text[user_id], alert.type, ctx.releases, ctx.now, _tz(recipient)
                )
                draft = make_draft(
                    recipient,
                    ctx.now,
                    type=alert.type,
                    dedupe_key=alert.key,
                    summary=text.summary,
                    message=messages.with_link(text.body, alert.link),
                    link=alert.link,
                    ref_id=alert.ref_id,
                    event_id=e.id,
                    feeds=alert.feeds,
                    urgent=alert.type in _URGENT,
                    payload=alert.payload,
                )
                if alert.type is AlertType.FEED_STALE:
                    draft = replace(draft, deliver_after=draft.deliver_after + FEED_STALE_GRACE)
                drafts.append(draft)
    return drafts
