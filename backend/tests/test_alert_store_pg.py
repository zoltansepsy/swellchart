"""Integration tests for PostgresAlertStore. They need a database with the migrations applied:
set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped.

The pool holds one connection, so a method that opened a second inside a transaction would hang.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.alerts.model import (
    FEED_STALE_GRACE,
    AlertDraft,
    Delivery,
    Fire,
    NotLinked,
    Rearm,
)
from swellchart.alerts.store import PostgresAlertStore
from swellchart.domain import ROAD_MAP_ALERTS, AlertReason, AlertStatus, AlertType
from swellchart.moves.rule import Direction, Move
from swellchart.moves.store import PostgresMoveStore
from swellchart.news.store import PostgresNewsStore
from tests.test_news_store import pushed

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

NOW = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, open=True, timeout=10) as pool:
        yield pool


def one(pool: ConnectionPool, sql: str, params: list[Any] | None = None) -> Any:
    with pool.connection() as conn:
        row = conn.execute(sql, params or []).fetchone()
    return None if row is None else row[0]


def run(pool: ConnectionPool, sql: str, params: list[Any] | None = None) -> None:
    with pool.connection() as conn:
        conn.execute(sql, params or [])


@dataclass
class World:
    store: PostgresAlertStore
    pool: ConnectionPool
    admin: UUID
    trader: UUID
    pending: UUID  # still on a one-time password
    instrument: int
    unwatched: int
    events: list[int]

    def event(self, type: str = "gap", user: UUID | None = None) -> int:
        event_id = one(
            self.pool,
            "insert into event (type, ref_id, user_id, payload) values (%s, '1', %s, %s) "
            "returning id",
            [type, user, Jsonb({"n": 1})],
        )
        self.events.append(event_id)
        return int(event_id)

    def link(self, user: UUID, chat: int) -> None:
        run(self.pool, "insert into telegram_link (user_id, chat_id) values (%s, %s)", [user, chat])


@pytest.fixture
def world(pool: ConnectionPool) -> Iterator[World]:
    admin, trader, pending = uuid4(), uuid4(), uuid4()
    for user, role, must in (
        (admin, "admin", False),
        (trader, "trader", False),
        (pending, "trader", True),
    ):
        run(
            pool,
            "insert into auth.users (id, instance_id, aud, role, email) values "
            "(%s, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', %s)",
            [user, f"{user}@example.test"],
        )
        run(
            pool,
            "insert into private.app_user (user_id, role, must_change_password, "
            "one_time_password_digest) values (%s, %s, %s, %s)",
            [user, role, must, "x" if must else None],
        )
    ids = [
        int(
            one(
                pool,
                "insert into instrument (symbol, venue, kind, tick_size, watched) "
                "values (%s, 'test', 'spot', 0.01, %s) returning id",
                [f"T{uuid4().hex[:10]}", watched],
            )
        )
        for watched in (True, False)
    ]
    run(pool, "update alert_cursor set floor_id = (select coalesce(max(id), 0) from event)")
    run(pool, "delete from alert_event_done")
    w = World(PostgresAlertStore(pool), pool, admin, trader, pending, ids[0], ids[1], [])
    yield w
    run(pool, "delete from feed_status where instrument_id = any(%s)", [ids])
    run(pool, "delete from gap where instrument_id = any(%s)", [ids])
    run(pool, "delete from auth.users where id = any(%s)", [[admin, trader, pending]])
    run(pool, "delete from event where id = any(%s)", [w.events])
    run(pool, "delete from instrument where id = any(%s)", [ids])


def draft(
    user: UUID,
    *,
    key: str = "k",
    event_id: int | None = None,
    window: int = 30,
    feeds: tuple[int, ...] = (),
    deliver_after: datetime = NOW,
    held: bool = False,
    ref_id: str | None = None,
    type: AlertType = AlertType.GAP_FILLED,
) -> AlertDraft:
    return AlertDraft(
        user,
        type,
        key,
        timedelta(minutes=window),
        f"summary {key}",
        f"<b>{key}</b>",
        "http://app.test/gaps",
        ref_id,
        event_id,
        feeds,
        deliver_after,
        held,
    )


def statuses(w: World, user: UUID) -> list[tuple[str, str | None]]:
    with w.pool.connection() as conn:
        rows = conn.execute(
            "select status, reason from alert where user_id = %s order by id", [user]
        ).fetchall()
    return [(r[0], r[1]) for r in rows]


def test_events_are_read_above_the_floor_until_marked(world: World) -> None:
    first, second = world.event(), world.event("plan", world.trader)
    found = [e.id for e in world.store.pending_events(100)]
    assert found == [first, second]
    world.store.commit_events([first], [], NOW)
    assert [e.id for e in world.store.pending_events(100)] == [second]


def test_commit_marks_inserts_dedupes_once(world: World) -> None:
    e1, e2, e3 = world.event(), world.event(), world.event()
    drafts = [draft(world.trader, event_id=e1), draft(world.trader, event_id=e2)]
    result = world.store.commit_events([e1, e2], drafts, NOW)
    assert (result.alerts, result.suppressed) == (2, 1)
    assert statuses(world, world.trader) == [("pending", None), ("suppressed", "duplicate")]
    again = world.store.commit_events([e1, e2], drafts, NOW)
    assert again.alerts == 0
    later = NOW + timedelta(minutes=31)
    held = draft(world.trader, event_id=e3, held=True, deliver_after=later + timedelta(hours=1))
    assert world.store.commit_events([e3], [held], later).held == 1
    assert statuses(world, world.trader)[-1] == ("pending", "quiet_hours")


def test_settle_moves_the_floor_and_forgets_markers(world: World) -> None:
    e1 = world.event()
    world.store.commit_events([e1], [], NOW - timedelta(minutes=31))
    world.store.settle(NOW)
    assert one(world.pool, "select floor_id from alert_cursor") >= e1
    assert one(world.pool, "select count(*) from alert_event_done") == 0


def test_followers_admins_and_recipients(world: World) -> None:
    for user in (world.trader, world.admin, world.pending):
        for instrument in (world.instrument, world.unwatched):
            run(
                world.pool,
                "insert into user_watchlist (user_id, instrument_id) values (%s, %s)",
                [user, instrument],
            )
    followers = world.store.followers([world.instrument, world.unwatched])
    assert followers == {world.instrument: frozenset({world.trader, world.admin})}
    assert world.admin in world.store.admin_ids()
    assert world.pending not in world.store.admin_ids()
    for user, chat in ((world.trader, 1001), (world.admin, 1002), (world.pending, 1003)):
        world.link(user, chat)
    run(
        world.pool,
        "insert into user_settings (user_id, data) values (%s, %s)",
        [world.trader, Jsonb({"alerts": {"timezone": "Europe/Budapest"}})],
    )
    run(
        world.pool,
        "update telegram_link set blocked_at = now() where user_id = %s",
        [world.admin],
    )
    found = world.store.recipients([world.trader, world.admin, world.pending])
    assert list(found) == [world.trader]
    settings = found[world.trader].settings
    assert settings is not None
    assert settings.timezone == "Europe/Budapest"


def test_claim_skips_held_and_stale_recovers_and_fails_unlinked(world: World) -> None:
    world.link(world.trader, 2001)
    run(
        world.pool,
        "insert into feed_status (instrument_id, cadence, last_bar_close, last_received_at, "
        "status) values (%s, interval '1 minute', now(), now(), 'stale')",
        [world.instrument],
    )
    drafts = [
        draft(world.trader, key="due"),
        draft(world.trader, key="held", held=True, deliver_after=NOW + timedelta(hours=1)),
        draft(world.trader, key="paused", feeds=(world.instrument,)),
        draft(world.admin, key="nolink"),
    ]
    events = [world.event() for _ in drafts]
    drafts = [
        draft(
            d.user_id,
            key=d.dedupe_key,
            event_id=e,
            feeds=d.feeds,
            deliver_after=d.deliver_after,
        )
        for d, e in zip(drafts, events, strict=True)
    ]
    world.store.commit_events(events, drafts, NOW)
    [claimed] = world.store.claim_due(NOW, 10)
    assert (claimed.user_id, claimed.chat_id) == (world.trader, 2001)
    assert [a.summary for a in claimed.alerts] == ["summary due"]
    assert claimed.alerts[0].attempts == 1
    assert statuses(world, world.admin) == [("failed", "not_linked")]
    paused = {a.summary: a.paused for a in world.store.recent(world.trader, 10)}
    assert paused == {"summary due": False, "summary held": False, "summary paused": True}
    assert world.store.claim_due(NOW, 10) == []  # claimed, not yet timed out
    [again] = world.store.claim_due(NOW + timedelta(minutes=3), 10)
    assert again.alerts[0].attempts == 2
    world.store.claim_due(NOW + timedelta(hours=7), 10)
    assert ("expired", "feed_stale") in statuses(world, world.trader)
    run(
        world.pool, "update telegram_link set blocked_at = now() where user_id = %s", [world.trader]
    )
    world.store.claim_due(NOW + timedelta(hours=8), 10)
    assert ("failed", "chat_blocked") in statuses(world, world.trader)


def claim_one(world: World, key: str = "k") -> int:
    e = world.event()
    world.store.commit_events([e], [draft(world.trader, key=key, event_id=e)], NOW)
    [claimed] = world.store.claim_due(NOW, 10)
    return claimed.alerts[-1].id


def delivery(world: World, alert_id: int, outcome: Any, **extra: Any) -> Delivery:
    return Delivery(world.trader, 3001, (alert_id,), outcome, **extra)


def test_finish_sent_writes_an_alert_event(world: World) -> None:
    world.link(world.trader, 3001)
    alert_id = claim_one(world)
    world.store.finish([delivery(world, alert_id, "sent", message_id=55)], NOW)
    [stored] = world.store.recent(world.trader, 5)
    assert (stored.status, stored.sent_at) == (AlertStatus.SENT, NOW)
    assert one(world.pool, "select telegram_message_id from alert where id = %s", [alert_id]) == 55
    payload = one(
        world.pool,
        "select payload from event where user_id = %s and type = 'alert' order by id desc",
        [world.trader],
    )
    assert payload["kind"] == "sent"
    assert payload["alert_ids"] == [alert_id]
    assert payload["summary"] == "Sent to Telegram: summary k"


def test_finish_retries_and_failures(world: World) -> None:
    world.link(world.trader, 3001)
    alert_id = claim_one(world)
    world.store.finish([delivery(world, alert_id, "retry_after", retry_after=30)], NOW)
    [a] = world.store.recent(world.trader, 5)
    assert (a.reason, a.deliver_after) == (AlertReason.RETRY, NOW + timedelta(seconds=30))
    [claimed] = world.store.claim_due(NOW + timedelta(seconds=31), 10)
    world.store.finish([delivery(world, alert_id, "unauthorized")], NOW)
    assert one(world.pool, "select attempts from alert where id = %s", [alert_id]) == 0
    for _ in range(10):
        later = NOW + timedelta(days=1)
        if not world.store.claim_due(later, 10):
            break
        world.store.finish([delivery(world, alert_id, "transient", error="x" * 900)], NOW)
    [a] = world.store.recent(world.trader, 5)
    assert (a.status, a.reason) == (AlertStatus.FAILED, AlertReason.TOO_MANY_ATTEMPTS)
    assert claimed.alerts[0].attempts == 1  # a 429 counts no attempt


def test_finish_blocked_marks_the_link(world: World) -> None:
    world.link(world.trader, 3001)
    alert_id = claim_one(world)
    world.store.finish([delivery(world, alert_id, "blocked")], NOW)
    assert (
        one(world.pool, "select blocked_at from telegram_link where user_id = %s", [world.trader])
        == NOW
    )
    kind = one(
        world.pool,
        "select payload ->> 'kind' from event where user_id = %s and type = 'alert'",
        [world.trader],
    )
    assert kind == "telegram_blocked"


def test_enqueue_test_needs_a_link_and_limits_the_rate(world: World) -> None:
    d = draft(world.trader, key="test", type=AlertType.TEST)
    with pytest.raises(NotLinked):
        world.store.enqueue_test(world.trader, d, NOW)
    world.link(world.trader, 4001)
    assert world.store.enqueue_test(world.trader, d, NOW) is not None
    assert world.store.enqueue_test(world.trader, d, NOW + timedelta(seconds=30)) is None
    assert world.store.enqueue_test(world.trader, d, NOW + timedelta(seconds=61)) is not None
    assert [a.type for a in world.store.recent(world.trader, 5)] == [AlertType.TEST] * 2
    assert world.store.recent(world.admin, 5) == []


def test_proximity_fires_once_rearms_and_prunes(world: World) -> None:
    gap = int(
        one(
            world.pool,
            "insert into gap (instrument_id, kind, tier, formed_at, fill_target, source) "
            "values (%s, 'cme_session', 'primary', now(), 100, 'seed') returning id",
            [world.instrument],
        )
    )
    fire = Fire(world.trader, gap, 0.005)
    d = draft(world.trader, key=f"gap_near:{gap}", ref_id=str(gap), type=AlertType.GAP_PROXIMITY)
    first = world.store.commit_proximity([fire], [d], [gap], world.instrument, NOW)
    second = world.store.commit_proximity([fire], [d], [gap], world.instrument, NOW)
    assert (first.alerts, second.alerts) == (1, 0)
    assert set(world.store.proximity_fired([gap])) == {(world.trader, gap)}
    world.store.commit_proximity([Rearm(world.trader, gap)], [], [gap], world.instrument, NOW)
    assert world.store.proximity_fired([gap]) == {}
    world.store.commit_proximity([fire], [d], [gap], world.instrument, NOW)
    world.store.commit_proximity([], [], [], world.instrument, NOW)
    assert world.store.proximity_fired([gap]) == {}


@pytest.mark.parametrize(
    ("constraint", "enum"),
    [
        ("alert_type_known", AlertType),
        ("alert_status_known", AlertStatus),
        ("alert_reason_known", AlertReason),
    ],
)
def test_the_checks_mirror_the_enums(
    pool: ConnectionPool, constraint: str, enum: type[AlertType | AlertStatus | AlertReason]
) -> None:
    definition = one(
        pool, "select pg_get_constraintdef(oid) from pg_constraint where conname = %s", [constraint]
    )
    assert set(re.findall(r"'([a-z_]+)'", definition)) == {m.value for m in enum}


def test_a_road_map_transition_is_stored_once(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    world.link(world.trader, 4101)
    world.link(world.admin, 4102)

    def told(user: UUID, at: datetime) -> int:
        e = world.event("road_map", world.trader)
        d = draft(user, key="road_map:5:1:entered:1", event_id=e, type=AlertType.ROAD_MAP_ZONE)
        return world.store.commit_events([e], [d], at).alerts

    assert told(world.trader, NOW) == 1
    # Under a new event, after the repeat window: the database still refuses it.
    caplog.clear()
    assert told(world.trader, NOW + timedelta(days=2)) == 0
    [line] = [r.getMessage() for r in caplog.records]
    assert f"(event {world.events[-1]}, type road_map_zone)" in line
    assert "summary" not in line
    assert told(world.admin, NOW) == 1  # the key is per member


def test_the_once_index_covers_the_road_map_types(pool: ConnectionPool) -> None:
    definition = one(pool, "select pg_get_indexdef('alert_road_map_once_idx'::regclass)")
    assert set(re.findall(r"'([a-z_]+)'", definition)) == {t.value for t in ROAD_MAP_ALERTS}


def queue(world: World, user: UUID, **changes: Any) -> None:
    e = world.event()
    world.store.commit_events([e], [draft(user, event_id=e, **changes)], NOW)


def set_settings(world: World, user: UUID, alerts: dict[str, Any]) -> None:
    run(
        world.pool,
        "insert into user_settings (user_id, data) values (%s, %s) "
        "on conflict (user_id) do update set data = excluded.data",
        [user, Jsonb({"alerts": alerts})],
    )


def test_claim_checks_quiet_hours_and_the_password_again(world: World) -> None:
    world.link(world.trader, 2001)
    world.link(world.pending, 2002)
    queue(world, world.trader)
    queue(world, world.pending)
    end = NOW + timedelta(hours=1)
    quiet = [f"{NOW - timedelta(hours=1):%H:%M}", f"{end:%H:%M}"]
    set_settings(world, world.trader, {"timezone": "UTC", "quiet_hours": quiet})
    assert world.store.claim_due(NOW, 10) == []
    [held] = world.store.recent(world.trader, 5)
    assert (held.reason, held.deliver_after) == (AlertReason.QUIET_HOURS, end.replace(second=0))
    [claimed] = world.store.claim_due(end, 10)
    assert claimed.user_id == world.trader


def test_a_429_moves_the_whole_chat_and_a_deferred_alert_stays_due(world: World) -> None:
    world.link(world.trader, 3001)
    first = claim_one(world, "a")
    queue(world, world.trader, key="b")
    world.store.finish([delivery(world, first, "retry_after", retry_after=600)], NOW)
    later = NOW + timedelta(seconds=600)
    assert [a.deliver_after for a in world.store.recent(world.trader, 5)] == [later, later]
    [claimed] = world.store.claim_due(later, 10)
    ids = tuple(a.id for a in claimed.alerts)
    world.store.finish([Delivery(world.trader, 3001, ids, "deferred")], later)
    [again] = world.store.claim_due(later, 10)
    assert [a.attempts for a in again.alerts] == [1, 1]


def test_a_rejected_alert_writes_an_event(world: World) -> None:
    world.link(world.trader, 3001)
    alert_id = claim_one(world)
    world.store.finish([delivery(world, alert_id, "rejected")], NOW)
    kind = one(
        world.pool,
        "select payload ->> 'kind' from event where user_id = %s and type = 'alert'",
        [world.trader],
    )
    assert kind == "failed"


def test_a_flapping_feed_is_held_to_one_of_each_a_window(world: World) -> None:
    world.link(world.admin, 5001)

    def state(minute: int, type: AlertType) -> None:
        e = world.event("health")
        at = NOW + timedelta(minutes=minute)
        d = draft(world.admin, key=type.value, event_id=e, ref_id="F", type=type, deliver_after=at)
        world.store.commit_events([e], [d], at)

    def deliver(minute: int) -> list[str]:
        at = NOW + timedelta(minutes=minute)
        out: list[str] = []
        for claimed in world.store.claim_due(at, 10):
            out += [a.type.value for a in claimed.alerts]
            ids = tuple(a.id for a in claimed.alerts)
            world.store.finish([Delivery(world.admin, 5001, ids, "sent")], at)
        return out

    state(0, AlertType.FEED_STALE)
    assert deliver(0) == ["feed_stale"]
    state(5, AlertType.FEED_RECOVERED)
    assert deliver(5) == ["feed_recovered"]
    state(10, AlertType.FEED_STALE)
    assert deliver(10) == []
    state(15, AlertType.FEED_RECOVERED)  # back to what the admin already knows
    assert deliver(30) == []
    state(31, AlertType.FEED_STALE)
    assert deliver(31) == ["feed_stale"]


def test_a_gap_shorter_than_the_grace_sends_nothing(world: World) -> None:
    world.link(world.admin, 5001)
    for kind, at, deliver in (
        (AlertType.FEED_STALE, NOW, NOW + FEED_STALE_GRACE),
        (AlertType.FEED_RECOVERED, NOW + timedelta(seconds=28), NOW + timedelta(seconds=28)),
    ):
        e = world.event("health")
        d = draft(world.admin, key=kind.value, event_id=e, ref_id="F", type=kind)
        world.store.commit_events([e], [replace(d, deliver_after=deliver)], at)
    assert world.store.claim_due(NOW + timedelta(minutes=10), 10) == []
    assert statuses(world, world.admin) == [("expired", "outdated"), ("suppressed", "duplicate")]


def test_proximity_fired_comes_with_each_users_settings(world: World) -> None:
    gap = int(
        one(
            world.pool,
            "insert into gap (instrument_id, kind, tier, formed_at, fill_target, source) "
            "values (%s, 'cme_session', 'primary', now(), 100, 'seed') returning id",
            [world.instrument],
        )
    )
    set_settings(world, world.trader, {"gap_proximity_pct": 0.02})
    world.store.commit_proximity([Fire(world.trader, gap, 0.005)], [], [gap], world.instrument, NOW)
    assert world.store.proximity_fired([gap])[(world.trader, gap)].gap_proximity_pct == 0.02


def feed_status(world: World, status: str) -> None:
    run(
        world.pool,
        "insert into feed_status (instrument_id, cadence, last_bar_close, last_received_at, "
        "status) values (%s, interval '1 minute', now(), now(), %s) "
        "on conflict (instrument_id) do update set status = excluded.status",
        [world.instrument, status],
    )


def feed_alert(world: World, type: AlertType, at: datetime) -> None:
    e = world.event("health")
    d = replace(
        draft(world.admin, key=type.value, event_id=e, ref_id="F", type=type, deliver_after=at),
        payload={"instrument_id": world.instrument},
    )
    world.store.commit_events([e], [d], at)


def test_a_recovered_claim_the_feed_moved_on_from_is_not_sent(world: World) -> None:
    world.link(world.admin, 5001)
    feed_status(world, "stale")
    feed_alert(world, AlertType.FEED_STALE, NOW)
    [_] = world.store.claim_due(NOW, 10)  # the worker is killed while sending
    feed_status(world, "live")
    later = NOW + timedelta(minutes=1)
    feed_alert(world, AlertType.FEED_RECOVERED, later)
    [claimed] = world.store.claim_due(later, 10)
    assert [a.type for a in claimed.alerts] == [AlertType.FEED_RECOVERED]
    [again] = world.store.claim_due(NOW + timedelta(minutes=10), 10)  # only "live" again
    assert [a.type for a in again.alerts] == [AlertType.FEED_RECOVERED]
    assert ("expired", "outdated") in statuses(world, world.admin)


def test_alerts_expire_after_a_day_unless_quiet_hours_held_them(world: World) -> None:
    world.link(world.trader, 2001)
    world.link(world.pending, 2002)
    queue(world, world.pending)
    quiet = [f"{NOW:%H:%M}", f"{NOW - timedelta(minutes=1):%H:%M}"]
    set_settings(world, world.trader, {"timezone": "UTC", "quiet_hours": quiet})
    queue(world, world.trader, deliver_after=NOW + timedelta(hours=23, minutes=58), held=True)
    assert world.store.claim_due(NOW + timedelta(hours=23), 10) == []
    assert statuses(world, world.pending) == [("pending", None)]
    set_settings(world, world.trader, {"timezone": "UTC", "quiet_hours": None})
    [claimed] = world.store.claim_due(NOW + timedelta(hours=24, minutes=30), 10)
    assert claimed.user_id == world.trader
    assert statuses(world, world.pending) == [("expired", "too_old")]


def test_switching_quiet_hours_off_releases_held_alerts(world: World) -> None:
    world.link(world.trader, 2001)
    quiet = [f"{NOW - timedelta(hours=1):%H:%M}", f"{NOW + timedelta(hours=2):%H:%M}"]
    set_settings(world, world.trader, {"timezone": "UTC", "quiet_hours": quiet})
    queue(world, world.trader)
    assert world.store.claim_due(NOW, 10) == []
    set_settings(world, world.trader, {"timezone": "UTC", "quiet_hours": None})
    assert len(world.store.claim_due(NOW, 10)) == 1


def test_members_take_turns_in_a_claim_and_each_keeps_their_order(world: World) -> None:
    world.link(world.trader, 2001)
    world.link(world.admin, 5001)
    for key in "abc":
        queue(world, world.trader, key=key)
    queue(world, world.admin, key="z")
    first = world.store.claim_due(NOW, 3)
    got = {c.user_id: [a.summary for a in c.alerts] for c in first}
    assert got == {world.trader: ["summary a", "summary b"], world.admin: ["summary z"]}
    # What one run could not fit is given back, and comes out ahead of what is newer.
    world.store.finish(
        [Delivery(c.user_id, c.chat_id, tuple(a.id for a in c.alerts), "deferred") for c in first],
        NOW,
    )
    later = NOW + timedelta(seconds=30)
    e = world.event()
    world.store.commit_events(
        [e], [draft(world.trader, key="d", event_id=e, deliver_after=later)], later
    )
    [mine] = [c for c in world.store.claim_due(later, 4) if c.user_id == world.trader]
    assert [a.summary for a in mine.alerts] == ["summary a", "summary b", "summary c"]


def test_the_floor_stays_below_an_event_still_waiting(world: World) -> None:
    waiting, done = world.event(), world.event()
    world.store.commit_events([done], [], NOW - timedelta(hours=1))
    world.store.settle(NOW)
    assert one(world.pool, "select floor_id from alert_cursor") < waiting
    assert [e.id for e in world.store.pending_events(10)] == [waiting]
    assert world.store.pending_events(10, after=waiting) == []


def test_the_floor_waits_for_an_event_that_commits_late(world: World) -> None:
    run(world.pool, "delete from alert_event_done")  # no marker is older than the grace
    assert URL is not None
    with psycopg.connect(URL) as slow:  # a writer outside the store's pool
        row = slow.execute("insert into event (type) values ('health') returning id").fetchone()
        assert row is not None
        late = row[0]  # not committed until this block ends
        done = world.event()
        meanwhile = world.event()  # committed while the engine works on `done`
        world.store.commit_events([done], [], NOW)
        world.store.settle(NOW)
    world.events.append(late)
    assert [e.id for e in world.store.pending_events(10)] == [late, meanwhile]


def test_quiet_hours_are_stored_and_an_unchanged_end_is_not_rewritten(world: World) -> None:
    world.link(world.trader, 2001)
    end = (NOW + timedelta(hours=2)).replace(second=0, microsecond=0)
    queue(world, world.trader, key="made", deliver_after=end, held=True)
    q = "select held_until from alert where user_id = %s and dedupe_key = %s"
    assert one(world.pool, q, [world.trader, "made"]) == end
    quiet = [f"{NOW - timedelta(hours=1):%H:%M}", f"{end:%H:%M}"]
    set_settings(world, world.trader, {"timezone": "UTC", "quiet_hours": quiet})
    queue(world, world.trader, key="due")
    assert world.store.claim_due(NOW, 10) == []
    assert one(world.pool, q, [world.trader, "due"]) == end
    versions = "select string_agg(xmin::text, ',' order by id) from alert where user_id = %s"
    before = one(world.pool, versions, [world.trader])
    world.store.claim_due(NOW + timedelta(seconds=5), 10)
    assert one(world.pool, versions, [world.trader]) == before


def test_a_release_heads_up_is_stored_once(world: World, caplog: pytest.LogCaptureFixture) -> None:
    world.link(world.trader, 4103)
    world.link(world.admin, 4104)

    def heads_up(user: UUID) -> AlertDraft:
        return draft(user, key="release:cpi:x", window=0, type=AlertType.RELEASE_HEADS_UP)

    assert world.store.commit_release_alerts([heads_up(world.trader)], NOW) == 1
    caplog.clear()
    both = [heads_up(world.trader), heads_up(world.admin)]
    assert world.store.commit_release_alerts(both, NOW + timedelta(days=2)) == 1
    assert world.store.commit_release_alerts(both, NOW + timedelta(days=2)) == 0
    assert caplog.records == []  # a repeat is not a warning every minute
    definition = one(world.pool, "select pg_get_indexdef('alert_release_once_idx'::regclass)")
    assert "'release_heads_up'" in definition


def test_news_alerts_are_counted_and_stored_once(world: World) -> None:
    world.link(world.trader, 4105)

    def news(key: str) -> AlertDraft:
        return draft(world.trader, key=key, window=0, type=AlertType.NEWS)

    store, since = world.store, NOW - timedelta(hours=1)
    assert store.news_alerts(world.trader, ["news:1"], since) == (set(), 0)
    assert store.commit_news_alerts([news("news:1"), news("news:2")], NOW) == 2
    assert store.commit_news_alerts([news("news:1")], NOW + timedelta(days=2)) == 0
    assert store.news_alerts(world.trader, ["news:1", "news:3"], since) == ({"news:1"}, 2)
    assert store.news_alerts(world.trader, ["news:1"], NOW) == ({"news:1"}, 0)
    definition = one(world.pool, "select pg_get_indexdef('alert_news_once_idx'::regclass)")
    assert "'news'" in definition


def test_only_news_expires_after_ten_minutes(world: World) -> None:
    world.link(world.trader, 4106)
    queue(world, world.trader, key="other")
    world.store.commit_news_alerts(
        [draft(world.trader, key="news:1", window=0, type=AlertType.NEWS)], NOW
    )
    # Held by quiet hours right after it was queued, as at 21:59:55.
    quiet = [f"{NOW:%H:%M}", f"{NOW + timedelta(hours=8):%H:%M}"]
    set_settings(world, world.trader, {"timezone": "UTC", "quiet_hours": quiet})
    assert world.store.claim_due(NOW + timedelta(seconds=5), 10) == []
    [claimed] = world.store.claim_due(NOW + timedelta(hours=8, minutes=1), 10)
    assert [a.type for a in claimed.alerts] == [AlertType.GAP_FILLED]
    assert statuses(world, world.trader) == [("sending", "quiet_hours"), ("expired", "too_old")]


@pytest.mark.parametrize(("age", "expired"), [(9, False), (11, True)])
def test_the_ten_minutes_of_a_news_alert(world: World, age: int, expired: bool) -> None:
    world.link(world.trader, 4107)
    world.store.commit_news_alerts(
        [draft(world.trader, key="news:1", window=0, type=AlertType.NEWS)], NOW
    )
    claimed = world.store.claim_due(NOW + timedelta(minutes=age), 10)
    assert (claimed == []) is expired


def move_draft(user: UUID, key: str, ended: datetime) -> AlertDraft:
    return AlertDraft(
        user_id=user,
        type=AlertType.PRICE_MOVE,
        dedupe_key=key,
        dedupe_window=timedelta(0),
        summary="s",
        message="m",
        link=None,
        ref_id=None,
        event_id=None,
        feeds=(),
        deliver_after=NOW,
        held=False,
        payload={"size": 0.016, "ended_at": ended.isoformat()},
    )


def test_messages_about_moves(world: World) -> None:
    store, who = world.store, world.trader
    fresh = move_draft(who, "price_move:1", NOW - timedelta(minutes=9))
    old = move_draft(who, "price_move:2", NOW - timedelta(minutes=10))
    assert store.commit_move_alerts([fresh, old], NOW) == 2
    assert store.commit_move_alerts([fresh], NOW) == 0  # once per member and move
    found = sorted(store.move_alerts(who, NOW), key=lambda m: m.dedupe_key)
    assert [(m.dedupe_key, m.size, m.status) for m in found] == [
        ("price_move:1", 0.016, AlertStatus.PENDING),
        ("price_move:2", 0.016, AlertStatus.PENDING),
    ]
    assert store.move_alerts(who, NOW + timedelta(seconds=1)) == []
    store.claim_due(NOW, 10)
    after = {m.dedupe_key: m.status for m in store.move_alerts(who, NOW)}
    # By the age of the move, not of the message.
    assert after["price_move:2"] is AlertStatus.EXPIRED
    assert after["price_move:1"] is not AlertStatus.EXPIRED


def test_what_was_told_as_news_and_what_tree_forget_leaves(world: World) -> None:
    store, who = world.store, world.trader
    news, moves = PostgresNewsStore(world.pool), PostgresMoveStore(world.pool)
    run(world.pool, "delete from price_move")
    run(world.pool, "delete from news_headline")
    news.save_pushed([replace(pushed("a", "Secretword"), author="example")])
    item = one(world.pool, "select id from news_headline where source = 'tree'")
    move = Move(Direction.DOWN, 5, NOW - timedelta(minutes=5), NOW, 100.0, 98.0, 0.02, 0.001, 0.01)
    number = moves.add(
        world.instrument,
        move,
        detected_at=NOW,
        tree_connected=True,
        headline_ids=[item],
    )
    told = draft(who, key=f"news:{item}", type=AlertType.NEWS)
    told = replace(told, message="Secretword", summary="Secretword")
    told = replace(told, payload={"title": "secretword", "link": "l", "source": "tree"})
    assert store.commit_news_alerts([told], NOW) == 1
    assert store.news_told(who, NOW - timedelta(hours=24)) == [told.payload]
    about = replace(
        move_draft(who, f"price_move:{number}", NOW), summary="The move", message="Secretword"
    )
    assert store.commit_move_alerts([about], NOW) == 1
    alert_id = one(world.pool, "select id from alert where user_id = %s and type = 'news'", [who])
    event_id = one(
        world.pool,
        "insert into event (type, ref_id, user_id, payload) values ('alert', 'x', %s, %s) "
        "returning id",
        [
            who,
            Jsonb(
                {
                    "kind": "sent",
                    "count": 1,
                    "alert_ids": [alert_id],
                    "summary": "Sent to Telegram: Secretword",
                }
            ),
        ],
    )
    world.events.append(event_id)

    assert news.forget() == 1
    with world.pool.connection() as conn:
        rows = conn.execute(
            "select type, message, summary, status, reason, payload ? 'title' "
            "from alert where user_id = %s order by id",
            [who],
        ).fetchall()
    gone = "A Tree News headline, removed"
    assert rows == [
        ("news", gone, gone, "expired", "outdated", False),
        ("price_move", "The move", "The move", "pending", None, False),
    ]
    assert one(world.pool, "select payload ->> 'summary' from event where id = %s", [event_id]) == (
        f"Sent to Telegram: {gone}"
    )
    run(world.pool, "delete from price_move")
