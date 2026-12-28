"""Fakes and builders for the Telegram alert tests."""

from __future__ import annotations

from collections import deque
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from swellchart.alerts.links import (
    OFFSET_TTL,
    Block,
    Link,
    LinkChange,
    Unblock,
    Unlink,
    UpdateOutcome,
)
from swellchart.alerts.model import (
    CLAIM_TIMEOUT,
    DONE_GRACE,
    FEED_ALERTS,
    HELD_GRACE,
    MAX_ALERT_AGE,
    MAX_ATTEMPTS,
    MOVE_MAX_AGE,
    NEWS_MAX_AGE,
    PAUSE_MAX_AGE,
    RETRY_DELAYS,
    TEST_ALERT_INTERVAL,
    UNHELD_ALERTS,
    AlertDraft,
    BriefMember,
    Claimed,
    ClaimedAlert,
    CommitResult,
    Delivery,
    FeedEvent,
    Fire,
    NotLinked,
    Rearm,
    Recipient,
    SentMove,
    StoredAlert,
    TelegramLink,
    TelegramStatus,
)
from swellchart.alerts.rules import RouteContext
from swellchart.alerts.sources import PlanBrief, ScenarioBrief
from swellchart.alerts.store import (
    alert_settings,
    brief_member,
    dedupe,
    feed_delivery,
    parse_recipient,
    quiet_end,
    sent_summary,
    time_zone,
)
from swellchart.alerts.telegram import TelegramError, Update
from swellchart.domain import (
    ROAD_MAP_ALERTS,
    AlertReason,
    AlertStatus,
    AlertType,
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
        {
            "rule": "below the wave 1 high",
            "price": 92_506.5,
            "last_rank": last_rank,
            "was_current": True,
        },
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


class FakeTelegram:
    """Records what is sent; `failures` are raised by the next sends, `updates` are returned by
    the next `get_updates`."""

    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []
        self.updates: list[Update] = []
        self.failures: deque[TelegramError] = deque()
        self.poll_failures: deque[Exception] = deque()
        self.webhook_deleted = False
        self.offsets: list[int] = []

    def get_me(self) -> str:
        return "SwellBot"

    def delete_webhook(self) -> None:
        self.webhook_deleted = True

    def get_updates(self, offset: int, timeout: int) -> list[Update]:
        self.offsets.append(offset)
        if self.poll_failures:
            raise self.poll_failures.popleft()
        return [u for u in self.updates if u.update_id >= offset]

    def send_message(self, chat_id: int, text: str) -> int:
        if self.failures:
            raise self.failures.popleft()
        self.sent.append((chat_id, text))
        return len(self.sent)


@dataclass
class Row:
    id: int
    draft: AlertDraft
    created_at: datetime
    status: AlertStatus
    reason: AlertReason | None
    deliver_after: datetime
    attempts: int = 0
    claimed_at: datetime | None = None
    held_until: datetime | None = None
    sent_at: datetime | None = None
    chat_id: int | None = None
    message_id: int | None = None
    last_error: str | None = None


@dataclass
class Linked:
    chat_id: int
    link: TelegramLink


@dataclass
class MemoryAlertStore:
    """`AlertStore` and `TelegramStore` in memory, with the rules of the SQL."""

    events: list[FeedEvent] = field(default_factory=list)
    links: dict[UUID, Linked] = field(default_factory=dict)
    settings: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    admins: set[UUID] = field(default_factory=lambda: {ADMIN_ID})
    one_time: set[UUID] = field(default_factory=set)  # on a one-time password
    follows: dict[int, set[UUID]] = field(default_factory=dict)
    names: dict[UUID, str] = field(default_factory=dict)
    stale: set[int] = field(default_factory=set)
    live: set[int] = field(default_factory=set)  # feeds with a row that says live
    rows: list[Row] = field(default_factory=list)
    done: dict[int, datetime] = field(default_factory=dict)
    floor: int = 0
    fired: dict[tuple[UUID, int], float] = field(default_factory=dict)
    gap_instruments: dict[int, int] = field(default_factory=dict)
    codes: dict[bytes, tuple[UUID, datetime, bool]] = field(default_factory=dict)
    bot_username: str | None = "SwellBot"
    offset: int = 0
    offset_at: datetime | None = None
    written: list[tuple[UUID, str, dict[str, Any]]] = field(default_factory=list)
    brief_due: dict[UUID, datetime] = field(default_factory=dict)
    fail_next: str | None = None  # a method name that raises once

    def link(self, user_id: UUID, chat_id: int | None = None, **changes: Any) -> None:
        values: dict[str, Any] = {
            "username": None,
            "first_name": None,
            "linked_at": NOW,
            "blocked_at": None,
        }
        chat = chat_id if chat_id is not None else user_id.int % 100_000
        self.links[user_id] = Linked(chat, TelegramLink(**{**values, **changes}))

    def _boom(self, name: str) -> None:
        if self.fail_next == name:
            self.fail_next = None
            raise RuntimeError(f"{name} failed")

    # AlertStore ------------------------------------------------------------------------------

    def pending_events(self, limit: int, after: int = 0) -> list[FeedEvent]:
        found = [e for e in self.events if e.id > max(self.floor, after) and e.id not in self.done]
        return sorted(found, key=lambda e: e.id)[:limit]

    def followers(self, instrument_ids: Collection[int]) -> dict[int, frozenset[UUID]]:
        return {i: frozenset(self.follows[i]) for i in instrument_ids if i in self.follows}

    def admin_ids(self) -> frozenset[UUID]:
        return frozenset(self.admins)

    def recipients(self, user_ids: Collection[UUID]) -> dict[UUID, Recipient]:
        out = {}
        for u in user_ids:
            linked = self.links.get(u)
            if linked is None or linked.link.blocked_at is not None:
                continue
            role = "admin" if u in self.admins else "trader"
            out[u] = parse_recipient(u, linked.chat_id, role, self.settings.get(u))
        return out

    def _insert(self, drafts: Sequence[AlertDraft], now: datetime) -> CommitResult:
        latest: dict[tuple[UUID, str], datetime] = {}
        for r in self.rows:
            if r.status in (AlertStatus.PENDING, AlertStatus.SENDING, AlertStatus.SENT):
                key = (r.draft.user_id, r.draft.dedupe_key)
                latest[key] = max(latest.get(key, r.created_at), r.created_at)
        written = suppressed = held = 0
        for d, duplicate in dedupe(drafts, latest, now):
            if any(
                (r.draft.user_id, r.draft.dedupe_key) == (d.user_id, d.dedupe_key)
                and (
                    (d.event_id is not None and r.draft.event_id == d.event_id)
                    or (d.type in ROAD_MAP_ALERTS and r.draft.type in ROAD_MAP_ALERTS)
                )
                for r in self.rows
            ):
                continue
            if d.type in FEED_ALERTS:
                d, duplicate = self._feed_draft(d, now)
            status = AlertStatus.SUPPRESSED if duplicate else AlertStatus.PENDING
            reason = (
                AlertReason.DUPLICATE if duplicate else AlertReason.QUIET_HOURS if d.held else None
            )
            row = Row(len(self.rows) + 1, d, now, status, reason, d.deliver_after)
            row.held_until = d.deliver_after if d.deliver_after > now else None
            self.rows.append(row)
            written += 1
            suppressed += duplicate
            held += not duplicate and d.held
        return CommitResult(written, suppressed, held)

    def _feed_draft(self, d: AlertDraft, now: datetime) -> tuple[AlertDraft, bool]:
        mine = [
            r
            for r in self.rows
            if r.draft.user_id == d.user_id
            and r.draft.ref_id == d.ref_id
            and r.draft.type in FEED_ALERTS
        ]
        for r in mine:
            if r.status is AlertStatus.PENDING:
                r.status, r.reason = AlertStatus.EXPIRED, AlertReason.OUTDATED
        delivered: dict[AlertType, datetime] = {}
        for r in mine:
            at = r.sent_at or r.claimed_at
            if r.status in (AlertStatus.SENDING, AlertStatus.SENT) and at:
                delivered[r.draft.type] = max(delivered.get(r.draft.type, at), at)
        last = max(delivered, key=lambda t: delivered[t], default=None)
        duplicate, deliver_after = feed_delivery(
            d, last, delivered.get(last) if last else None, delivered.get(d.type), now
        )
        return replace(d, deliver_after=deliver_after), duplicate

    def commit_events(
        self, event_ids: Sequence[int], drafts: Sequence[AlertDraft], now: datetime
    ) -> CommitResult:
        self._boom("commit_events")
        claimed = {i for i in event_ids if i not in self.done}
        self.done.update({i: now for i in claimed})
        result = self._insert([d for d in drafts if d.event_id in claimed], now)
        self.settle(now)
        return result

    def settle(self, now: datetime) -> None:
        old = [i for i, at in self.done.items() if at < now - DONE_GRACE]
        waiting = [e.id for e in self.events if e.id > self.floor and e.id not in self.done]
        top = max(old, default=self.floor)
        self.floor = max(self.floor, min([top, *(i - 1 for i in waiting)]))
        self.done = {i: at for i, at in self.done.items() if i > self.floor}

    def proximity_fired(self, gap_ids: Collection[int]) -> dict[tuple[UUID, int], AlertSettings]:
        return {k: alert_settings(self.settings.get(k[0])) for k in self.fired if k[1] in gap_ids}

    def commit_proximity(
        self,
        changes: Sequence[Fire | Rearm],
        drafts: Sequence[AlertDraft],
        open_gap_ids: Collection[int],
        instrument_id: int,
        now: datetime,
    ) -> CommitResult:
        new: set[tuple[UUID, str | None]] = set()
        for c in changes:
            if isinstance(c, Rearm):
                self.fired.pop((c.user_id, c.gap_id), None)
            elif (c.user_id, c.gap_id) not in self.fired:
                self.fired[(c.user_id, c.gap_id)] = c.distance
                self.gap_instruments[c.gap_id] = instrument_id
                new.add((c.user_id, str(c.gap_id)))
        self.fired = {
            k: v
            for k, v in self.fired.items()
            if self.gap_instruments.get(k[1]) != instrument_id or k[1] in open_gap_ids
        }
        return self._insert([d for d in drafts if (d.user_id, d.ref_id) in new], now)

    def _paused(self, r: Row) -> bool:
        return bool(self.stale.intersection(r.draft.feeds))

    def _may_receive(self, r: Row) -> bool:
        return r.draft.user_id not in self.one_time

    def _feed_moved_on(self, r: Row) -> bool:
        feed = r.draft.payload.get("instrument_id")
        if r.draft.type is AlertType.FEED_STALE:
            return feed in self.live
        return r.draft.type is AlertType.FEED_RECOVERED and feed in self.stale

    def claim_due(self, now: datetime, limit: int) -> list[Claimed]:
        for r in self.rows:
            claimed = r.claimed_at
            if r.status is AlertStatus.SENDING and claimed and claimed < now - CLAIM_TIMEOUT:
                r.status = AlertStatus.PENDING
            if r.status is not AlertStatus.PENDING:
                continue
            if r.deliver_after < now - PAUSE_MAX_AGE and self._paused(r):
                r.status, r.reason = AlertStatus.EXPIRED, AlertReason.FEED_STALE
                continue
            if (
                r.reason is AlertReason.QUIET_HOURS
                and r.deliver_after > now
                and self._may_receive(r)
            ):
                end = quiet_end(self.settings.get(r.draft.user_id), now) or now
                r.deliver_after = r.held_until = end
            keep = r.created_at + MAX_ALERT_AGE
            if r.held_until:
                keep = max(keep, r.held_until + HELD_GRACE)
            stale = r.draft.type is AlertType.NEWS and r.created_at < now - NEWS_MAX_AGE
            if r.draft.type is AlertType.PRICE_MOVE:
                ended = datetime.fromisoformat(r.draft.payload["ended_at"])
                stale = ended <= now - MOVE_MAX_AGE
            if keep < now or stale:
                r.status, r.reason = AlertStatus.EXPIRED, AlertReason.TOO_OLD
                continue
            if r.deliver_after > now:
                continue
            linked = self.links.get(r.draft.user_id)
            if self._feed_moved_on(r):
                r.status, r.reason = AlertStatus.EXPIRED, AlertReason.OUTDATED
            elif linked is None:
                r.status, r.reason = AlertStatus.FAILED, AlertReason.NOT_LINKED
            elif linked.link.blocked_at is not None:
                r.status, r.reason = AlertStatus.FAILED, AlertReason.CHAT_BLOCKED
            elif r.draft.type not in UNHELD_ALERTS and not self._paused(r) and self._may_receive(r):
                until = quiet_end(self.settings.get(r.draft.user_id), now)
                if until is not None:
                    r.deliver_after = r.held_until = until
                    r.reason = AlertReason.QUIET_HOURS
        turns: dict[UUID, int] = {}
        ranked = []
        for r in sorted(self.rows, key=lambda r: (r.created_at, r.id)):
            if (
                r.status is AlertStatus.PENDING
                and r.deliver_after <= now
                and not self._paused(r)
                and self._may_receive(r)
            ):
                turns[r.draft.user_id] = turns.get(r.draft.user_id, 0) + 1
                ranked.append((turns[r.draft.user_id], r.created_at, r.id, r))
        due = [entry[3] for entry in sorted(ranked, key=lambda e: e[:3])][:limit]
        for r in due:
            r.status, r.claimed_at, r.attempts = AlertStatus.SENDING, now, r.attempts + 1
        out = []
        for u in sorted({r.draft.user_id for r in due}):
            alerts = tuple(
                ClaimedAlert(
                    r.id,
                    r.draft.type,
                    r.draft.summary,
                    r.draft.message,
                    r.created_at,
                    r.attempts,
                )
                for r in sorted(due, key=lambda r: (r.created_at, r.id))
                if r.draft.user_id == u
            )
            out.append(Claimed(u, self.links[u].chat_id, time_zone(self.settings.get(u)), alerts))
        return out

    def finish(self, results: Sequence[Delivery], now: datetime) -> None:
        self._boom("finish")
        for d in results:
            mine = [r for r in self.rows if r.id in d.alert_ids and r.status is AlertStatus.SENDING]
            for r in mine:
                r.last_error = d.error
                match d.outcome:
                    case "sent":
                        r.status, r.reason, r.sent_at = AlertStatus.SENT, None, now
                        r.chat_id, r.message_id = d.chat_id, d.message_id
                    case "retry_after":
                        r.status, r.reason = AlertStatus.PENDING, AlertReason.RETRY
                        r.deliver_after = now + timedelta(seconds=d.retry_after or 0)
                        r.attempts -= 1
                    case "deferred":
                        r.status, r.attempts = AlertStatus.PENDING, r.attempts - 1
                    case "transient" if r.attempts >= MAX_ATTEMPTS:
                        r.status, r.reason = AlertStatus.FAILED, AlertReason.TOO_MANY_ATTEMPTS
                        self.written.append(
                            (d.user_id, str(r.id), {"kind": "failed", "alert_ids": [r.id]})
                        )
                    case "transient":
                        r.status, r.reason = AlertStatus.PENDING, AlertReason.RETRY
                        r.deliver_after = now + RETRY_DELAYS[max(r.attempts, 1) - 1]
                    case "blocked":
                        r.status, r.reason = AlertStatus.FAILED, AlertReason.CHAT_BLOCKED
                    case "rejected":
                        r.status, r.reason = AlertStatus.FAILED, AlertReason.REJECTED
                    case "unauthorized":
                        r.status, r.attempts = AlertStatus.PENDING, r.attempts - 1
            if d.outcome == "retry_after":
                until = now + timedelta(seconds=d.retry_after or 0)
                for r in self.rows:
                    if (
                        r.draft.user_id == d.user_id
                        and r.status is AlertStatus.PENDING
                        and r.deliver_after < until
                    ):
                        r.deliver_after, r.reason = until, AlertReason.RETRY
            if d.outcome == "rejected" and mine:
                ids = [r.id for r in mine]
                self.written.append((d.user_id, str(ids[0]), {"kind": "failed", "alert_ids": ids}))
            if d.outcome == "sent" and mine:
                self.written.append(
                    (
                        d.user_id,
                        str(mine[0].id),
                        {
                            "kind": "sent",
                            "alert_ids": [r.id for r in mine],
                            "count": len(mine),
                            "summary": sent_summary([r.draft.summary for r in mine]),
                        },
                    )
                )
            linked = self.links.get(d.user_id)
            if (
                d.outcome == "blocked"
                and linked is not None
                and linked.chat_id == d.chat_id
                and linked.link.blocked_at is None
            ):
                linked.link = replace(linked.link, blocked_at=now)
                self.written.append((d.user_id, "telegram", {"kind": "telegram_blocked"}))

    def recent(self, user_id: UUID, limit: int) -> list[StoredAlert]:
        mine = sorted(
            (r for r in self.rows if r.draft.user_id == user_id),
            key=lambda r: (r.created_at, r.id),
            reverse=True,
        )
        return [
            StoredAlert(
                r.id,
                r.draft.type,
                r.status,
                r.reason,
                r.status is AlertStatus.PENDING and self._paused(r),
                r.draft.summary,
                r.draft.link,
                r.created_at,
                r.deliver_after,
                r.sent_at,
            )
            for r in mine[:limit]
        ]

    def enqueue_test(self, user_id: UUID, draft: AlertDraft, now: datetime) -> int | None:
        linked = self.links.get(user_id)
        if linked is None or linked.link.blocked_at is not None:
            raise NotLinked
        if any(
            r.draft.user_id == user_id
            and r.draft.type is AlertType.TEST
            and r.created_at > now - TEST_ALERT_INTERVAL
            for r in self.rows
        ):
            return None
        self.rows.append(Row(len(self.rows) + 1, draft, now, AlertStatus.PENDING, None, now))
        return len(self.rows)

    def move_alerts(self, user_id: UUID, since: datetime) -> list[SentMove]:
        self._boom("move_alerts")
        return [
            SentMove(r.draft.dedupe_key, r.created_at, r.draft.payload["size"], r.status)
            for r in self.rows
            if r.draft.user_id == user_id
            and r.draft.type is AlertType.PRICE_MOVE
            and r.created_at >= since
        ]

    def commit_move_alerts(self, drafts: Sequence[AlertDraft], now: datetime) -> int:
        self._boom("commit_move_alerts")
        stored = {
            (r.draft.user_id, r.draft.dedupe_key)
            for r in self.rows
            if r.draft.type is AlertType.PRICE_MOVE
        }
        new = [d for d in drafts if (d.user_id, d.dedupe_key) not in stored]
        return self._insert(new, now).alerts

    def brief_members(self) -> list[BriefMember]:
        self._boom("brief_members")
        return [
            brief_member(u, self.settings.get(u), self.brief_due.get(u))
            for u, linked in sorted(self.links.items())
            if linked.link.blocked_at is None and u not in self.one_time
        ]

    def commit_brief(
        self,
        user_id: UUID,
        previous: datetime | None,
        due: datetime,
        draft: AlertDraft,
        now: datetime,
    ) -> bool:
        self._boom("commit_brief")
        if user_id in self.brief_due and self.brief_due[user_id] != previous:
            return False
        self.brief_due[user_id] = due
        self._insert([draft], now)
        return True

    def commit_release_alerts(self, drafts: Sequence[AlertDraft], now: datetime) -> int:
        self._boom("commit_release_alerts")
        stored = {
            (r.draft.user_id, r.draft.dedupe_key)
            for r in self.rows
            if r.draft.type is AlertType.RELEASE_HEADS_UP
        }
        new = [d for d in drafts if (d.user_id, d.dedupe_key) not in stored]
        return self._insert(new, now).alerts

    def news_alerts(
        self, user_id: UUID, keys: Collection[str], since: datetime
    ) -> tuple[set[str], int]:
        self._boom("news_alerts")
        mine = [
            r for r in self.rows if r.draft.user_id == user_id and r.draft.type is AlertType.NEWS
        ]
        stored = {r.draft.dedupe_key for r in mine} & set(keys)
        return stored, sum(r.created_at > since for r in mine)

    def news_told(self, user_id: UUID, since: datetime) -> list[dict[str, str]]:
        told = (AlertStatus.PENDING, AlertStatus.SENDING, AlertStatus.SENT)
        return [
            dict(r.draft.payload or {})
            for r in self.rows
            if r.draft.user_id == user_id
            and r.draft.type is AlertType.NEWS
            and r.created_at > since
            and r.status in told
        ]

    def commit_news_alerts(self, drafts: Sequence[AlertDraft], now: datetime) -> int:
        self._boom("commit_news_alerts")
        stored = {
            (r.draft.user_id, r.draft.dedupe_key)
            for r in self.rows
            if r.draft.type is AlertType.NEWS
        }
        new = [d for d in drafts if (d.user_id, d.dedupe_key) not in stored]
        return self._insert(new, now).alerts

    # TelegramStore ---------------------------------------------------------------------------

    def set_bot_username(self, username: str | None) -> None:
        self.bot_username = username

    def _offset_stale(self, now: datetime) -> bool:
        return self.offset_at is not None and self.offset_at <= now - OFFSET_TTL

    def update_offset(self, now: datetime) -> int:
        return 0 if self._offset_stale(now) else self.offset

    def _chat(self, chat_id: int) -> UUID | None:
        return next((u for u, v in self.links.items() if v.chat_id == chat_id), None)

    def apply_update(
        self, update_id: int, change: LinkChange | None, now: datetime
    ) -> UpdateOutcome:
        self._boom("apply_update")  # before any change: the transaction rolled back
        if update_id < self.offset and not self._offset_stale(now):
            return UpdateOutcome(False)
        self.offset, self.offset_at = update_id + 1, now
        user: UUID | None = None
        event = None
        match change:
            case Link():
                code = self.codes.get(change.digest)
                if code is not None and not code[2] and code[1] > now:
                    user = code[0]
                    self.codes[change.digest] = (code[0], code[1], True)
                    other = self._chat(change.chat_id)
                    if other is not None and other != user:
                        del self.links[other]
                        self.written.append((other, "telegram", {"kind": "telegram_unlinked"}))
                    self.link(
                        user,
                        change.chat_id,
                        username=change.username,
                        first_name=change.first_name,
                        linked_at=now,
                    )
                    event = "telegram_linked"
            case Unlink():
                user = self._chat(change.chat_id)
                if user is not None:
                    del self.links[user]
                    event = "telegram_unlinked"
            case Block() | Unblock():
                found = self._chat(change.chat_id)
                if found is not None:
                    blocked = self.links[found].link.blocked_at is not None
                    if blocked != isinstance(change, Block):
                        user = found
                        link = self.links[found].link
                        at = now if isinstance(change, Block) else None
                        self.links[found].link = replace(link, blocked_at=at)
                        event = (
                            "telegram_blocked" if isinstance(change, Block) else "telegram_linked"
                        )
        if user is None:
            return UpdateOutcome(True)
        if event is not None:
            self.written.append((user, "telegram", {"kind": event}))
        return UpdateOutcome(True, user, self.names.get(user), linked=isinstance(change, Link))

    def chat_user(self, chat_id: int) -> tuple[UUID, str | None] | None:
        user = self._chat(chat_id)
        return None if user is None else (user, self.names.get(user))

    def status(self, user_id: UUID) -> TelegramStatus:
        linked = self.links.get(user_id)
        return TelegramStatus(self.bot_username, None if linked is None else linked.link)

    def create_code(self, user_id: UUID, digest: bytes, expires_at: datetime) -> None:
        self.codes = {d: v for d, v in self.codes.items() if v[0] != user_id}
        self.codes[digest] = (user_id, expires_at, False)

    def unlink(self, user_id: UUID, now: datetime) -> bool:
        self.codes = {d: v for d, v in self.codes.items() if v[0] != user_id}
        if self.links.pop(user_id, None) is None:
            return False
        self.written.append((user_id, "telegram", {"kind": "telegram_unlinked"}))
        return True
