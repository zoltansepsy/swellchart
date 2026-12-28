# ruff: noqa: S608
# The f-strings below splice in only module constants; every value goes through query parameters.
"""Where alerts are stored and how the worker reads what to alert (spec: Core tables › alert;
Users and access › Isolation).

The worker's loops read across users: `pending_events`, `followers`, `admin_ids`, `recipients`,
`claim_due`, `proximity_fired` and `brief_members`. Every method the API calls takes the user id and
filters on it.

`PostgresAlertStore` opens one `exact_connection` per method and never a second one inside it; the
multi-statement methods are one transaction each. `tests/alert_fakes.py` mirrors it in memory.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import ValidationError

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
)
from swellchart.alerts.quiet import quiet_until
from swellchart.db import exact_connection, get_pool
from swellchart.domain import AlertReason, AlertStatus, AlertType, EventType
from swellchart.settings import AlertSettings, UserSettings

log = logging.getLogger(__name__)

ERROR_LIMIT = 500


class AlertStore(Protocol):
    # The worker -----------------------------------------------------------------------------
    def pending_events(self, limit: int, after: int = 0) -> list[FeedEvent]:
        """Events with an id above `after` not yet handled, oldest first."""
        ...

    def followers(self, instrument_ids: Collection[int]) -> dict[int, frozenset[UUID]]: ...

    def admin_ids(self) -> frozenset[UUID]: ...

    def recipients(self, user_ids: Collection[UUID]) -> dict[UUID, Recipient]: ...

    def commit_events(
        self, event_ids: Sequence[int], drafts: Sequence[AlertDraft], now: datetime
    ) -> CommitResult:
        """One transaction: marks the events handled and writes the alerts of those this call
        marked (another worker may have handled some)."""
        ...

    def settle(self, now: datetime) -> None:
        """Moves the cursor's floor past events handled long ago and forgets their markers."""
        ...

    def proximity_fired(self, gap_ids: Collection[int]) -> dict[tuple[UUID, int], AlertSettings]:
        """The fired (user, gap) pairs with that user's settings, linked or not."""
        ...

    def commit_proximity(
        self,
        changes: Sequence[Fire | Rearm],
        drafts: Sequence[AlertDraft],
        open_gap_ids: Collection[int],
        instrument_id: int,
        now: datetime,
    ) -> CommitResult:
        """One transaction: fires and re-arms, forgets the instrument's gaps that are no longer
        open, and writes the alerts of the fires this call made."""
        ...

    def claim_due(self, now: datetime, limit: int) -> list[Claimed]: ...

    def finish(self, results: Sequence[Delivery], now: datetime) -> None: ...

    def brief_members(self) -> list[BriefMember]:
        """Every member who can receive messages, with their settings. A worker's loop."""
        ...

    def commit_brief(
        self,
        user_id: UUID,
        previous: datetime | None,
        due: datetime,
        draft: AlertDraft,
        now: datetime,
    ) -> bool:
        """One transaction: moves the user's last brief from `previous` to `due` and queues the
        alert. False, with nothing written, when another worker already moved it."""
        ...

    def commit_release_alerts(self, drafts: Sequence[AlertDraft], now: datetime) -> int:
        """Queues the release heads-ups not stored before, in one transaction. The job asks
        every minute, so the ones already stored are left out first: `_insert_drafts` would log
        each as a repeat."""
        ...

    def news_alerts(
        self, user_id: UUID, keys: Collection[str], since: datetime
    ) -> tuple[set[str], int]:
        """Which of `keys` the member was ever told of as news, and how many news alerts they got
        after `since`."""
        ...

    def news_told(self, user_id: UUID, since: datetime) -> list[dict[str, str]]:
        """What was stored with the member's news alerts made after `since`, of those sent or
        still to be sent."""
        ...

    def commit_news_alerts(self, drafts: Sequence[AlertDraft], now: datetime) -> int:
        """Queues the news alerts, in one transaction; one stored before is not stored again."""
        ...

    def move_alerts(self, user_id: UUID, since: datetime) -> list[SentMove]:
        """The member's messages about sudden moves made from `since` on."""
        ...

    def commit_move_alerts(self, drafts: Sequence[AlertDraft], now: datetime) -> int:
        """Queues the messages about sudden moves; one per member and move."""
        ...

    # The signed-in user (API) -----------------------------------------------------------------
    def recent(self, user_id: UUID, limit: int) -> list[StoredAlert]:
        """Newest first."""
        ...

    def enqueue_test(self, user_id: UUID, draft: AlertDraft, now: datetime) -> int | None:
        """NotLinked without a chat that can receive; None within a minute of the last test."""
        ...


def dedupe(
    drafts: Sequence[AlertDraft], latest: Mapping[tuple[UUID, str], datetime], now: datetime
) -> list[tuple[AlertDraft, bool]]:
    """Each draft with whether it is a duplicate: an alert with its user and key newer than its
    window, or an earlier draft of this batch. A window of 0 turns dedupe off."""
    seen: set[tuple[UUID, str]] = set()
    out: list[tuple[AlertDraft, bool]] = []
    for d in drafts:
        key = (d.user_id, d.dedupe_key)
        previous = latest.get(key)
        duplicate = (
            d.type not in FEED_ALERTS
            and d.dedupe_window > timedelta(0)
            and (key in seen or (previous is not None and previous > now - d.dedupe_window))
        )
        if not duplicate:
            seen.add(key)
        out.append((d, duplicate))
    return out


def feed_delivery(
    draft: AlertDraft,
    last: AlertType | None,
    last_at: datetime | None,
    same_at: datetime | None,
    now: datetime,
) -> tuple[bool, datetime]:
    """(duplicate, deliver_after) of a feed alert. `last` is the state last delivered for this
    feed, `same_at` when this draft's state was last delivered. A duplicate only if the member's
    last message already says this, within the window; else it goes once the window since the
    last message saying the same has passed. So a flapping feed sends at most one of each per
    window, and the last state always arrives.

    "Live again" is only news to someone who was told "stale": without that it is a duplicate."""
    if draft.type is AlertType.FEED_RECOVERED and last is not AlertType.FEED_STALE:
        return True, draft.deliver_after
    window = draft.dedupe_window
    if window <= timedelta(0):
        return False, draft.deliver_after
    if last is draft.type and last_at is not None and last_at > now - window:
        return True, draft.deliver_after
    if same_at is None:
        return False, draft.deliver_after
    return False, max(draft.deliver_after, same_at + window)


def _valid_alert_settings(data: Mapping[str, Any] | None) -> AlertSettings | None:
    try:
        settings = UserSettings.from_overrides(dict(data or {})).alerts
        ZoneInfo(settings.timezone)
    except (ValidationError, ValueError, KeyError):
        return None
    return settings


def alert_settings(data: Mapping[str, Any] | None) -> AlertSettings:
    """The user's alert settings, the defaults if the stored ones do not validate."""
    return _valid_alert_settings(data) or AlertSettings()


def brief_member(
    user_id: UUID, data: Mapping[str, Any] | None, last_due_at: datetime | None
) -> BriefMember:
    settings = _valid_alert_settings(data)
    return BriefMember(user_id, settings or AlertSettings(), last_due_at, settings is not None)


def quiet_end(data: Mapping[str, Any] | None, now: datetime) -> datetime | None:
    s = alert_settings(data)
    return quiet_until(now, s.quiet_hours, ZoneInfo(s.timezone))


def sent_summary(summaries: Sequence[str]) -> str:
    what = summaries[0] if len(summaries) == 1 else f"{len(summaries)} alerts"
    return f"Sent to Telegram: {what}"


def time_zone(data: Mapping[str, Any] | None) -> str:
    try:
        return UserSettings.from_overrides(dict(data or {})).alerts.timezone
    except ValidationError:
        return "UTC"


def parse_recipient(
    user_id: UUID, chat_id: int, role: str, data: Mapping[str, Any] | None
) -> Recipient:
    try:
        settings = UserSettings.from_overrides(dict(data or {})).alerts
        ZoneInfo(settings.timezone)
    except (ValidationError, ValueError, KeyError):
        log.warning("The settings of user %s do not validate: only feed alerts for them", user_id)
        settings = None
    return Recipient(user_id, chat_id, role == "admin", settings)


def write_event(conn: Connection[Any], user_id: UUID, ref_id: str, payload: dict[str, Any]) -> None:
    """An `alert` event: the web app's tray and Settings page refresh on it."""
    conn.execute(
        "insert into event (type, ref_id, user_id, payload) values ('alert', %s, %s, %s)",
        [ref_id, user_id, Jsonb(payload)],
    )


_PAUSED = (
    "exists (select 1 from feed_status f where f.instrument_id = any(a.feed_instrument_ids) "
    "and f.status = 'stale')"
)


# A position's warning that is no longer true: the position closed, or the flag was cleared, maybe
# before the alert was even made.
_POSITION_MOVED_ON = (
    "update alert a set status = 'expired', reason = 'outdated' "
    "where a.status = 'pending' and a.deliver_after <= %s "
    "and a.type in ('position_no_stop', 'position_near_liquidation') and not exists ("
    "select 1 from exchange_account x join position p on p.account_id = x.id "
    "where x.user_id = a.user_id and p.symbol || ':' || p.position_idx = a.ref_id "
    "and p.side = a.payload ->> 'side' "
    "and p.opened_at is not distinct from (a.payload ->> 'opened_at')::timestamptz "
    "and case a.type when 'position_no_stop' then p.no_stop_since is not null "
    "else p.near_liq_at is not null end)"
)


_MAY_RECEIVE = (
    "exists (select 1 from private.app_user m where m.user_id = a.user_id "
    "and not m.must_change_password)"
)


def _follow_quiet_hours(conn: Connection[Any], now: datetime) -> None:
    """Alerts waiting for quiet hours to end follow a change of them: a new end, or none."""
    held = (
        "a.status = 'pending' and a.reason = 'quiet_hours' and a.deliver_after > %s "
        f"and {_MAY_RECEIVE}"
    )
    for user_id, data in conn.execute(
        "select distinct a.user_id, s.data from alert a "
        f"left join user_settings s on s.user_id = a.user_id where {held}",
        [now],
    ).fetchall():
        until = quiet_end(data, now) or now
        conn.execute(
            "update alert a set deliver_after = %s, held_until = %s "
            f"where a.user_id = %s and {held} and a.deliver_after <> %s",
            [until, until, user_id, now, until],
        )


def _insert_drafts(
    conn: Connection[Any], drafts: Sequence[AlertDraft], now: datetime
) -> CommitResult:
    if not drafts:
        return CommitResult()
    latest: dict[tuple[UUID, str], datetime] = {}
    by_user: dict[UUID, list[AlertDraft]] = {}
    for d in drafts:
        by_user.setdefault(d.user_id, []).append(d)
    for user_id, mine in by_user.items():
        oldest = now - max(d.dedupe_window for d in mine)
        rows = conn.execute(
            "select dedupe_key, max(created_at) from alert where user_id = %s "
            "and dedupe_key = any(%s) and status in ('pending', 'sending', 'sent') "
            "and created_at > %s group by dedupe_key",
            [user_id, sorted({d.dedupe_key for d in mine}), oldest],
        ).fetchall()
        latest.update({(user_id, key): at for key, at in rows})
    written = suppressed = held = 0
    for d, duplicate in dedupe(drafts, latest, now):
        if d.type in FEED_ALERTS:  # in event order: each replaces what is still waiting
            d, duplicate = _feed_draft(conn, d, now)
        status = AlertStatus.SUPPRESSED if duplicate else AlertStatus.PENDING
        reason = AlertReason.DUPLICATE if duplicate else AlertReason.QUIET_HOURS if d.held else None
        row = conn.execute(
            "insert into alert (user_id, type, ref_id, dedupe_key, payload, created_at, status, "
            "reason, event_id, summary, message, link, feed_instrument_ids, deliver_after, "
            "held_until) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::bigint[], %s, %s) "
            # Nothing for an alert stored before: the same event, member and key, or a road map
            # transition the member was told of (alert_road_map_once_idx).
            "on conflict do nothing returning id",
            [
                d.user_id,
                d.type.value,
                d.ref_id,
                d.dedupe_key,
                Jsonb(dict(d.payload)),
                now,
                status.value,
                reason.value if reason else None,
                d.event_id,
                d.summary,
                d.message,
                d.link,
                list(d.feeds),
                d.deliver_after,
                d.deliver_after if d.deliver_after > now else None,
            ],
        ).fetchone()
        if row is None:
            log.warning(
                "alerts: an alert was stored before, not again (event %s, type %s)",
                d.event_id,
                d.type.value,
            )
            continue
        written += 1
        suppressed += duplicate
        held += not duplicate and d.held
    return CommitResult(written, suppressed, held)


def _feed_draft(conn: Connection[Any], d: AlertDraft, now: datetime) -> tuple[AlertDraft, bool]:
    feed = [t.value for t in FEED_ALERTS]
    conn.execute(
        "update alert set status = 'expired', reason = 'outdated' "
        "where user_id = %s and ref_id = %s and type = any(%s) and status = 'pending'",
        [d.user_id, d.ref_id, feed],
    )
    delivered = conn.execute(
        "select type, max(coalesce(sent_at, claimed_at)) from alert "
        "where user_id = %s and ref_id = %s and type = any(%s) "
        "and status in ('sending', 'sent') group by type order by 2 desc",
        [d.user_id, d.ref_id, feed],
    ).fetchall()
    last, last_at = (AlertType(delivered[0][0]), delivered[0][1]) if delivered else (None, None)
    same_at = next((at for t, at in delivered if t == d.type.value), None)
    duplicate, deliver_after = feed_delivery(d, last, last_at, same_at, now)
    return replace(d, deliver_after=deliver_after), duplicate


def _settle(conn: Connection[Any], now: datetime) -> None:
    conn.execute(
        "update alert_cursor c set floor_id = greatest(c.floor_id, least("
        # No marker old enough means the floor stays: least() would skip a null and jump past
        # an event whose transaction has not committed yet.
        "coalesce((select max(event_id) from alert_event_done where done_at < %s), c.floor_id), "
        "(select min(e.id) - 1 from event e where e.id > c.floor_id and not exists "
        "(select 1 from alert_event_done d where d.event_id = e.id)))), "
        "updated_at = %s where c.id = 1",
        [now - DONE_GRACE, now],
    )
    conn.execute(
        "delete from alert_event_done where event_id <= "
        "(select floor_id from alert_cursor where id = 1)"
    )


class PostgresAlertStore:
    """`AlertStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def _rows(self, sql: str, params: Iterable[Any] = ()) -> list[tuple[Any, ...]]:
        with exact_connection(self._pool()) as conn:
            return conn.execute(sql, list(params)).fetchall()

    def pending_events(self, limit: int, after: int = 0) -> list[FeedEvent]:
        rows = self._rows(
            "select e.id, e.ts, e.type, e.ref_id, e.user_id, e.payload from event e "
            "where e.id > (select floor_id from alert_cursor where id = 1) "
            "and e.id > %s "
            "and not exists (select 1 from alert_event_done d where d.event_id = e.id) "
            "order by e.id limit %s",
            [after, limit],
        )
        return [FeedEvent(r[0], r[1], EventType(r[2]), r[3], r[4], r[5]) for r in rows]

    def followers(self, instrument_ids: Collection[int]) -> dict[int, frozenset[UUID]]:
        rows = self._rows(
            "select w.instrument_id, w.user_id from user_watchlist w "
            "join instrument i on i.id = w.instrument_id "
            "join private.app_user m on m.user_id = w.user_id "
            "where i.watched and not m.must_change_password "
            "and w.instrument_id = any(%s::bigint[])",
            [list(instrument_ids)],
        )
        out: dict[int, set[UUID]] = {}
        for instrument_id, user_id in rows:
            out.setdefault(instrument_id, set()).add(user_id)
        return {k: frozenset(v) for k, v in out.items()}

    def admin_ids(self) -> frozenset[UUID]:
        rows = self._rows(
            "select user_id from private.app_user where role = 'admin' and not must_change_password"
        )
        return frozenset(r[0] for r in rows)

    def recipients(self, user_ids: Collection[UUID]) -> dict[UUID, Recipient]:
        rows = self._rows(
            "select l.user_id, l.chat_id, m.role, s.data from telegram_link l "
            "join private.app_user m on m.user_id = l.user_id "
            "left join user_settings s on s.user_id = l.user_id "
            "where l.user_id = any(%s::uuid[]) and l.blocked_at is null "
            "and not m.must_change_password",
            [list(user_ids)],
        )
        return {r[0]: parse_recipient(r[0], r[1], r[2], r[3]) for r in rows}

    def commit_events(
        self, event_ids: Sequence[int], drafts: Sequence[AlertDraft], now: datetime
    ) -> CommitResult:
        with exact_connection(self._pool()) as conn, conn.transaction():
            claimed = {
                r[0]
                for r in conn.execute(
                    "insert into alert_event_done (event_id, done_at) "
                    "select unnest(%s::bigint[]), %s on conflict do nothing returning event_id",
                    [list(event_ids), now],
                ).fetchall()
            }
            result = _insert_drafts(conn, [d for d in drafts if d.event_id in claimed], now)
            _settle(conn, now)
        return result

    def settle(self, now: datetime) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            _settle(conn, now)

    def proximity_fired(self, gap_ids: Collection[int]) -> dict[tuple[UUID, int], AlertSettings]:
        rows = self._rows(
            "select p.user_id, p.gap_id, s.data from alert_gap_proximity p "
            "left join user_settings s on s.user_id = p.user_id "
            "where p.gap_id = any(%s::bigint[])",
            [list(gap_ids)],
        )
        return {(r[0], r[1]): alert_settings(r[2]) for r in rows}

    def commit_proximity(
        self,
        changes: Sequence[Fire | Rearm],
        drafts: Sequence[AlertDraft],
        open_gap_ids: Collection[int],
        instrument_id: int,
        now: datetime,
    ) -> CommitResult:
        with exact_connection(self._pool()) as conn, conn.transaction():
            fired: set[tuple[UUID, str]] = set()
            for c in changes:
                if isinstance(c, Rearm):
                    conn.execute(
                        "delete from alert_gap_proximity where user_id = %s and gap_id = %s",
                        [c.user_id, c.gap_id],
                    )
                    continue
                row = conn.execute(
                    "insert into alert_gap_proximity (user_id, gap_id, fired_at, distance) "
                    "values (%s, %s, %s, %s) on conflict do nothing returning gap_id",
                    [c.user_id, c.gap_id, now, c.distance],
                ).fetchone()
                if row is not None:
                    fired.add((c.user_id, str(c.gap_id)))
            conn.execute(
                "delete from alert_gap_proximity p using gap g where p.gap_id = g.id "
                "and g.instrument_id = %s and not (g.id = any(%s::bigint[]))",
                [instrument_id, list(open_gap_ids)],
            )
            return _insert_drafts(conn, [d for d in drafts if (d.user_id, d.ref_id) in fired], now)

    def claim_due(self, now: datetime, limit: int) -> list[Claimed]:
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute(
                "update alert set status = 'pending' where status = 'sending' and claimed_at < %s",
                [now - CLAIM_TIMEOUT],
            )
            conn.execute(
                "update alert a set status = 'expired', reason = 'feed_stale' "
                f"where a.status = 'pending' and a.deliver_after < %s and {_PAUSED}",
                [now - PAUSE_MAX_AGE],
            )
            _follow_quiet_hours(conn, now)
            conn.execute(
                "update alert set status = 'expired', reason = 'too_old' "
                "where status = 'pending' "
                "and (greatest(created_at + %s, coalesce(held_until + %s, created_at)) < %s "
                "or (type = 'news' and created_at < %s) "
                # By the age of the move, not of the message.
                "or (type = 'price_move' and (payload ->> 'ended_at')::timestamptz <= %s))",
                [MAX_ALERT_AGE, HELD_GRACE, now, now - NEWS_MAX_AGE, now - MOVE_MAX_AGE],
            )
            # A feed alert the feed has moved on from must not be the last word.
            conn.execute(
                "update alert a set status = 'expired', reason = 'outdated' from feed_status f "
                "where a.status = 'pending' and a.deliver_after <= %s and a.type = any(%s) "
                "and f.instrument_id = (a.payload ->> 'instrument_id')::bigint "
                "and f.status <> case a.type when 'feed_stale' then 'stale' else 'live' end",
                [now, [t.value for t in FEED_ALERTS]],
            )
            conn.execute(_POSITION_MOVED_ON, [now])
            conn.execute(
                "update alert a set status = 'failed', reason = 'not_linked' "
                "where a.status = 'pending' and a.deliver_after <= %s "
                "and not exists (select 1 from telegram_link l where l.user_id = a.user_id)",
                [now],
            )
            conn.execute(
                "update alert a set status = 'failed', reason = 'chat_blocked' "
                "from telegram_link l where l.user_id = a.user_id and l.blocked_at is not null "
                "and a.status = 'pending' and a.deliver_after <= %s",
                [now],
            )
            # Quiet hours again: an alert paused by a feed or retried may come due in them.
            unheld = [t.value for t in UNHELD_ALERTS]
            waiting = (
                "a.status = 'pending' and a.deliver_after <= %s and a.type <> all(%s) "
                f"and not {_PAUSED} and {_MAY_RECEIVE}"
            )
            for user_id, data in conn.execute(
                "select distinct a.user_id, s.data from alert a "
                f"left join user_settings s on s.user_id = a.user_id where {waiting}",
                [now, unheld],
            ).fetchall():
                until = quiet_end(data, now)
                if until is not None:
                    conn.execute(
                        "update alert a set deliver_after = %s, held_until = %s, "
                        f"reason = 'quiet_hours' where a.user_id = %s and {waiting}",
                        [until, until, user_id, now, unheld],
                    )
            with conn.cursor(row_factory=dict_row) as cur:
                rows = cur.execute(
                    # Each member's oldest first, members taking turns: one with more than
                    # `limit` due keeps their order and cannot fill the whole claim.
                    "with ranked as (select a.id, a.created_at, row_number() over "
                    "(partition by a.user_id order by a.created_at, a.id) as turn from alert a "
                    f"where a.status = 'pending' and a.deliver_after <= %s and not {_PAUSED} "
                    f"and {_MAY_RECEIVE}), "
                    "due as (select a.id from alert a join ranked r on r.id = a.id "
                    "where a.status = 'pending' order by r.turn, r.created_at, r.id limit %s "
                    "for update of a skip locked) "
                    "update alert a set status = 'sending', claimed_at = %s, "
                    "attempts = a.attempts + 1 from due where a.id = due.id "
                    "returning a.id, a.user_id, a.type, a.summary, a.message, a.created_at, "
                    "a.attempts",
                    [now, limit, now],
                ).fetchall()
            if not rows:
                return []
            users = sorted({r["user_id"] for r in rows})
            chats = {
                r[0]: (r[1], time_zone(r[2]))
                for r in conn.execute(
                    "select l.user_id, l.chat_id, s.data from telegram_link l "
                    "left join user_settings s on s.user_id = l.user_id "
                    "where l.user_id = any(%s::uuid[])",
                    [users],
                ).fetchall()
            }
        rows.sort(key=lambda r: (r["created_at"], r["id"]))
        out: list[Claimed] = []
        for user_id in users:
            if user_id not in chats:  # unlinked just now: the claim runs out and it fails then
                continue
            chat_id, tz = chats[user_id]
            alerts = tuple(
                ClaimedAlert(
                    r["id"],
                    AlertType(r["type"]),
                    r["summary"],
                    r["message"],
                    r["created_at"],
                    r["attempts"],
                )
                for r in rows
                if r["user_id"] == user_id
            )
            out.append(Claimed(user_id, chat_id, tz, alerts))
        return out

    def finish(self, results: Sequence[Delivery], now: datetime) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            for d in results:
                _finish_one(conn, d, now)

    def brief_members(self) -> list[BriefMember]:
        rows = self._rows(
            "select l.user_id, s.data, b.last_due_at from telegram_link l "
            "join private.app_user m on m.user_id = l.user_id "
            "left join user_settings s on s.user_id = l.user_id "
            "left join daily_brief b on b.user_id = l.user_id "
            "where l.blocked_at is null and not m.must_change_password order by l.user_id"
        )
        return [brief_member(r[0], r[1], r[2]) for r in rows]

    def commit_brief(
        self,
        user_id: UUID,
        previous: datetime | None,
        due: datetime,
        draft: AlertDraft,
        now: datetime,
    ) -> bool:
        with exact_connection(self._pool()) as conn, conn.transaction():
            # A second worker waits on the row, then finds it moved.
            moved = conn.execute(
                "insert into daily_brief (user_id, last_due_at, updated_at) values (%s, %s, %s) "
                "on conflict (user_id) do update "
                "set last_due_at = excluded.last_due_at, updated_at = excluded.updated_at "
                "where daily_brief.last_due_at is not distinct from %s::timestamptz "
                "returning user_id",
                [user_id, due, now, previous],
            ).fetchone()
            if moved is None:
                return False
            _insert_drafts(conn, [draft], now)
        return True

    def commit_release_alerts(self, drafts: Sequence[AlertDraft], now: datetime) -> int:
        if not drafts:
            return 0
        with exact_connection(self._pool()) as conn, conn.transaction():
            rows = conn.execute(
                "select user_id, dedupe_key from alert where type = %s "
                "and user_id = any(%s) and dedupe_key = any(%s)",
                [
                    AlertType.RELEASE_HEADS_UP.value,
                    [d.user_id for d in drafts],
                    [d.dedupe_key for d in drafts],
                ],
            ).fetchall()
            stored = {(user_id, key) for user_id, key in rows}
            new = [d for d in drafts if (d.user_id, d.dedupe_key) not in stored]
            return _insert_drafts(conn, new, now).alerts

    def news_alerts(
        self, user_id: UUID, keys: Collection[str], since: datetime
    ) -> tuple[set[str], int]:
        with exact_connection(self._pool()) as conn:
            # The type is written out so that the partial index alert_news_once_idx serves it.
            stored = conn.execute(
                "select dedupe_key from alert where type = 'news' and user_id = %s "
                "and dedupe_key = any(%s)",
                [user_id, list(keys)],
            ).fetchall()
            row = conn.execute(
                "select count(*) from alert where user_id = %s and type = 'news' "
                "and created_at > %s",
                [user_id, since],
            ).fetchone()
        return {key for (key,) in stored}, int(row[0]) if row else 0

    def news_told(self, user_id: UUID, since: datetime) -> list[dict[str, str]]:
        rows = self._rows(
            "select payload from alert where user_id = %s and type = 'news' "
            "and created_at > %s and status in ('pending', 'sending', 'sent')",
            [user_id, since],
        )
        return [r[0] or {} for r in rows]

    def commit_news_alerts(self, drafts: Sequence[AlertDraft], now: datetime) -> int:
        with exact_connection(self._pool()) as conn, conn.transaction():
            return _insert_drafts(conn, drafts, now).alerts

    def move_alerts(self, user_id: UUID, since: datetime) -> list[SentMove]:
        rows = self._rows(
            "select dedupe_key, created_at, (payload ->> 'size')::float8, status from alert "
            "where user_id = %s and type = 'price_move' and created_at >= %s",
            [user_id, since],
        )
        return [SentMove(r[0], r[1], r[2], AlertStatus(r[3])) for r in rows]

    def commit_move_alerts(self, drafts: Sequence[AlertDraft], now: datetime) -> int:
        with exact_connection(self._pool()) as conn, conn.transaction():
            return _insert_drafts(conn, drafts, now).alerts

    def recent(self, user_id: UUID, limit: int) -> list[StoredAlert]:
        rows = self._rows(
            "select a.id, a.type, a.status, a.reason, "
            f"a.status = 'pending' and {_PAUSED}, a.summary, a.link, a.created_at, "
            "a.deliver_after, a.sent_at from alert a where a.user_id = %s "
            "order by a.created_at desc, a.id desc limit %s",
            [user_id, limit],
        )
        return [
            StoredAlert(
                r[0],
                AlertType(r[1]),
                AlertStatus(r[2]),
                None if r[3] is None else AlertReason(r[3]),
                r[4],
                r[5],
                r[6],
                r[7],
                r[8],
                r[9],
            )
            for r in rows
        ]

    def enqueue_test(self, user_id: UUID, draft: AlertDraft, now: datetime) -> int | None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            # The row lock serialises two requests of one user.
            link = conn.execute(
                "select 1 from telegram_link where user_id = %s and blocked_at is null for update",
                [user_id],
            ).fetchone()
            if link is None:
                raise NotLinked
            recent = conn.execute(
                "select 1 from alert where user_id = %s and type = 'test' and created_at > %s",
                [user_id, now - TEST_ALERT_INTERVAL],
            ).fetchone()
            if recent is not None:
                return None
            row = conn.execute(
                "insert into alert (user_id, type, dedupe_key, created_at, summary, message, "
                "link, deliver_after) values (%s, 'test', %s, %s, %s, %s, %s, %s) returning id",
                [user_id, draft.dedupe_key, now, draft.summary, draft.message, draft.link, now],
            ).fetchone()
        if row is None:
            raise RuntimeError("alert insert returned no row")
        return int(row[0])


def _write_failed(conn: Connection[Any], user_id: UUID, ids: Sequence[int]) -> None:
    write_event(
        conn,
        user_id,
        str(ids[0]),
        {
            "kind": "failed",
            "alert_ids": list(ids),
            "count": len(ids),
            "summary": "An alert could not be delivered",
        },
    )


def _finish_one(conn: Connection[Any], d: Delivery, now: datetime) -> None:
    ids = list(d.alert_ids)
    error = d.error[:ERROR_LIMIT] if d.error else None
    # Only alerts still claimed: a claim recovered and sent again elsewhere is not rewritten.
    mine = "id = any(%s::bigint[]) and user_id = %s and status = 'sending'"
    match d.outcome:
        case "sent":
            rows = conn.execute(
                "update alert set status = 'sent', sent_at = %s, chat_id = %s, "
                "telegram_message_id = %s, reason = null, last_error = null "
                f"where {mine} returning id, summary",
                [now, d.chat_id, d.message_id, ids, d.user_id],
            ).fetchall()
            if rows:
                rows.sort()
                write_event(
                    conn,
                    d.user_id,
                    str(rows[0][0]),
                    {
                        "kind": "sent",
                        "alert_ids": [r[0] for r in rows],
                        "count": len(rows),
                        "summary": sent_summary([r[1] for r in rows]),
                    },
                )
        case "retry_after":
            # Telegram's wait, not a failed attempt; it holds for the user's whole chat.
            until = now + timedelta(seconds=d.retry_after or 0)
            conn.execute(
                "update alert set status = 'pending', reason = 'retry', deliver_after = %s, "
                f"attempts = attempts - 1, last_error = %s where {mine}",
                [until, error, ids, d.user_id],
            )
            conn.execute(
                "update alert set reason = 'retry', deliver_after = %s "
                "where user_id = %s and status = 'pending' and deliver_after < %s",
                [until, d.user_id, until],
            )
        case "deferred":
            conn.execute(
                f"update alert set status = 'pending', attempts = attempts - 1 where {mine}",
                [ids, d.user_id],
            )
        case "transient":
            rows = conn.execute(
                f"select id, attempts from alert where {mine} order by id", [ids, d.user_id]
            ).fetchall()
            failed: list[int] = []
            for alert_id, attempts in rows:
                if attempts >= MAX_ATTEMPTS:
                    failed.append(alert_id)
                    conn.execute(
                        "update alert set status = 'failed', reason = 'too_many_attempts', "
                        "last_error = %s where id = %s",
                        [error, alert_id],
                    )
                    continue
                conn.execute(
                    "update alert set status = 'pending', reason = 'retry', deliver_after = %s, "
                    "last_error = %s where id = %s",
                    [now + RETRY_DELAYS[max(attempts, 1) - 1], error, alert_id],
                )
            if failed:
                _write_failed(conn, d.user_id, failed)
        case "blocked" | "rejected":
            reason = "chat_blocked" if d.outcome == "blocked" else "rejected"
            rows = conn.execute(
                f"update alert set status = 'failed', reason = %s, last_error = %s where {mine} "
                "returning id",
                [reason, error, ids, d.user_id],
            ).fetchall()
            if d.outcome == "rejected" and rows:
                _write_failed(conn, d.user_id, sorted(r[0] for r in rows))
            if d.outcome == "blocked":
                blocked = conn.execute(
                    "update telegram_link set blocked_at = %s where user_id = %s and chat_id = %s "
                    "and blocked_at is null returning 1",
                    [now, d.user_id, d.chat_id],
                ).fetchone()
                if blocked is not None:
                    write_event(
                        conn,
                        d.user_id,
                        "telegram",
                        {"kind": "telegram_blocked", "summary": "Telegram cannot reach your chat"},
                    )
        case "unauthorized":
            # A bad bot token is not the alert's fault: no attempt counted.
            conn.execute(
                f"update alert set status = 'pending', attempts = attempts - 1 where {mine}",
                [ids, d.user_id],
            )


def get_alert_store() -> AlertStore:
    return PostgresAlertStore()
