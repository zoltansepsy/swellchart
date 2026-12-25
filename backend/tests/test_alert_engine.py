"""The engine: exactly once, dedupe (acceptance), quiet hours, old events."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID

import pytest
from psycopg import Error as DatabaseError
from psycopg import OperationalError, errors
from psycopg.pq import DiagnosticField as F

from swellchart.alerts.engine import AlertEngine
from swellchart.alerts.model import FEED_STALE_GRACE, AlertDraft, CommitResult, Delivery
from swellchart.alerts.sources import PlanBrief
from swellchart.db import why
from swellchart.domain import AlertReason, AlertStatus, EventType, PlanStatus
from swellchart.releases.job import releases_now
from swellchart.releases.model import Release
from swellchart.releases.store import MemoryReleaseStore
from swellchart.roadmap import text as road_map_text
from swellchart.roadmap.model import Transition
from swellchart.settings import AnalysisSettings
from swellchart.trend import text as trend_text
from swellchart.waves.lifecycle import EventRow
from swellchart.waves.snapshot import Snapshot
from tests.alert_fakes import (
    NOW,
    WEB,
    MemoryAlertStore,
    event,
    gap_event,
    health_event,
    plan_brief_of,
    plan_event,
)
from tests.conftest import ADMIN_ID, TRADER_ID
from tests.data_fakes import BINANCE, BYBIT, CME_BTC, INSTRUMENTS
from tests.road_map_fakes import OWNER_STAGES
from tests.trend_fakes import day as trend_day


class NoScenarios:
    def get(self, scenario_id: str) -> Snapshot | None:
        return None

    def events(self, scenario_id: str, limit: int) -> list[EventRow]:
        return []


def engine(store: MemoryAlertStore, plan: PlanBrief | None = None, batch: int = 200) -> AlertEngine:
    return AlertEngine(
        store,
        plans=lambda user, plan_id: plan,
        scenarios=NoScenarios(),
        instruments=lambda: list(INSTRUMENTS),
        settings=AnalysisSettings,
        web_url=WEB,
        batch=batch,
    )


@pytest.fixture
def store() -> MemoryAlertStore:
    s = MemoryAlertStore()
    s.link(TRADER_ID)
    s.link(ADMIN_ID)
    s.follows[CME_BTC.id] = {TRADER_ID, ADMIN_ID}
    return s


def statuses(store: MemoryAlertStore, user: UUID) -> list[tuple[AlertStatus, AlertReason | None]]:
    return [(r.status, r.reason) for r in store.rows if r.draft.user_id == user]


PENDING = (AlertStatus.PENDING, None)
SUPPRESSED = (AlertStatus.SUPPRESSED, AlertReason.DUPLICATE)


def feed(store: MemoryAlertStore, event_id: int, at: datetime, **kwargs: object) -> None:
    store.events.append(gap_event(event_id, ts=at, **kwargs))  # type: ignore[arg-type]


def test_identical_alerts_within_the_window_are_suppressed_per_user(
    store: MemoryAlertStore,
) -> None:
    store.settings[ADMIN_ID] = {"alerts": {"dedupe_window_minutes": 5}}
    feed(store, 1, NOW)
    engine(store).run(NOW)
    later = NOW + timedelta(minutes=10)
    feed(store, 2, later)
    engine(store).run(later)
    assert statuses(store, TRADER_ID) == [PENDING, SUPPRESSED]
    assert statuses(store, ADMIN_ID) == [PENDING, PENDING]  # their window is 5 minutes
    much_later = NOW + timedelta(minutes=31)
    feed(store, 3, much_later)
    engine(store).run(much_later)
    # Suppressed rows do not extend the window.
    assert statuses(store, TRADER_ID)[-1] == PENDING


def test_a_window_of_zero_turns_dedupe_off(store: MemoryAlertStore) -> None:
    store.settings[TRADER_ID] = {"alerts": {"dedupe_window_minutes": 0}}
    feed(store, 1, NOW)
    feed(store, 2, NOW)
    engine(store).run(NOW)
    assert statuses(store, TRADER_ID) == [PENDING, PENDING]


def test_duplicates_within_one_batch(store: MemoryAlertStore) -> None:
    feed(store, 1, NOW)
    feed(store, 2, NOW)
    report = engine(store).run(NOW)
    assert (report.events, report.alerts, report.suppressed) == (2, 4, 2)


def test_quiet_hours_hold_and_urgent_ignores_them(store: MemoryAlertStore) -> None:
    quiet = {"alerts": {"quiet_hours": ["13:00", "14:00"]}}
    store.settings = {TRADER_ID: quiet, ADMIN_ID: quiet}
    store.events = [gap_event(1), health_event(2, "stale")]
    engine(store).run(NOW)
    held = [r for r in store.rows if r.draft.user_id == TRADER_ID]
    assert [(r.reason, r.deliver_after) for r in held] == [
        (AlertReason.QUIET_HOURS, NOW.replace(hour=14, minute=0))
    ]
    urgent = store.rows[-1]
    soon = NOW + FEED_STALE_GRACE  # not held until 14:00: only the grace every "stale" waits
    assert (urgent.draft.user_id, urgent.deliver_after, urgent.reason) == (ADMIN_ID, soon, None)


def test_running_again_adds_nothing(store: MemoryAlertStore) -> None:
    feed(store, 1, NOW)
    engine(store).run(NOW)
    n = len(store.rows)
    engine(store).run(NOW + timedelta(minutes=45))
    assert len(store.rows) == n


def test_a_failed_commit_leaves_the_events_to_be_read_again(store: MemoryAlertStore) -> None:
    feed(store, 1, NOW)
    store.fail_next = "commit_events"
    with pytest.raises(RuntimeError):
        engine(store).run(NOW)
    assert store.rows == []
    engine(store).run(NOW)
    assert len(store.rows) == 2


def test_events_another_worker_marked_are_dropped(store: MemoryAlertStore) -> None:
    feed(store, 1, NOW)
    store.done[1] = NOW
    assert store.pending_events(10) == []
    store.commit_events([1], [], NOW)
    assert store.rows == []


def test_old_events_are_marked_without_alerts(store: MemoryAlertStore) -> None:
    feed(store, 1, NOW - timedelta(hours=1, seconds=1))
    report = engine(store).run(NOW)
    assert (report.skipped_old, report.alerts) == (1, 0)
    assert store.pending_events(10) == []


def test_batches_and_settle(store: MemoryAlertStore) -> None:
    for i in range(1, 6):
        feed(store, i, NOW, gap=i)
    report = engine(store, batch=2).run(NOW)
    assert (report.events, report.alerts) == (5, 10)
    e = engine(store)
    e.run(NOW + timedelta(minutes=31))
    assert store.floor == 5
    assert store.done == {}


def test_a_plan_event_reaches_its_user(store: MemoryAlertStore) -> None:
    store.events = [plan_event(1, "proposed"), plan_event(2, "armed")]
    plan = plan_brief_of(status=PlanStatus.ARMED, armed_on_creation=True)
    engine(store, plan).run(NOW)
    assert [r.draft.user_id for r in store.rows] == [TRADER_ID]
    assert store.rows[0].draft.feeds[0] == BYBIT.id


def test_an_alert_is_sent_when_the_release_calendar_cannot_be_read(
    store: MemoryAlertStore,
) -> None:
    class Broken(MemoryReleaseStore):
        def releases(self, start: datetime, end: datetime | None = None) -> list[Release]:
            raise RuntimeError("the calendar is away")

    store.events = [plan_event(1, "proposed")]
    AlertEngine(
        store,
        plans=lambda user, plan_id: plan_brief_of(status=PlanStatus.ARMED, armed_on_creation=True),
        scenarios=NoScenarios(),
        instruments=lambda: list(INSTRUMENTS),
        settings=AnalysisSettings,
        web_url=WEB,
        releases=releases_now(Broken(), AnalysisSettings),
    ).run(NOW)
    [row] = store.rows
    assert "releases" not in row.draft.message


def test_an_unreadable_event_does_not_stop_the_others(store: MemoryAlertStore) -> None:
    bad = gap_event(1)
    store.events = [
        type(bad)(1, NOW, bad.type, "3", None, {"action": "filled", "instrument": None}),
        gap_event(2),
    ]
    engine(store).run(NOW)
    assert len(store.rows) == 2


def scenario_events_of(store: MemoryAlertStore) -> list[int]:
    return sorted(store.done)


def broken_engine(store: MemoryAlertStore, raising: Exception, batch: int = 200) -> AlertEngine:
    def plans(user: UUID, plan_id: int) -> PlanBrief | None:
        raise raising

    return AlertEngine(
        store,
        plans=plans,
        scenarios=NoScenarios(),
        instruments=lambda: list(INSTRUMENTS),
        settings=AnalysisSettings,
        web_url=WEB,
        batch=batch,
    )


def test_an_unreadable_plan_is_skipped_and_the_rest_are_alerted(
    store: MemoryAlertStore, caplog: pytest.LogCaptureFixture
) -> None:
    store.events.append(plan_event(1, "proposed"))
    feed(store, 2, NOW)
    broken_engine(store, KeyError("old format")).run(NOW)
    assert statuses(store, TRADER_ID) == [PENDING]
    assert scenario_events_of(store) == [1, 2]
    assert "event 1 could not be looked up" in caplog.text


@pytest.mark.parametrize("away", [OperationalError("gone"), TimeoutError()])
def test_a_database_outage_leaves_the_batch_to_be_retried(
    store: MemoryAlertStore, away: Exception
) -> None:
    store.events.append(plan_event(1, "proposed"))
    feed(store, 2, NOW)

    def down(event_ids: Sequence[int], drafts: Sequence[AlertDraft], now: datetime) -> CommitResult:
        raise away

    store.commit_events = down  # type: ignore[method-assign]
    with pytest.raises(type(away)):
        broken_engine(store, away).run(NOW)
    assert (store.done, store.rows) == ({}, [])


def test_a_gap_formed_days_ago_is_not_news(
    store: MemoryAlertStore, caplog: pytest.LogCaptureFixture
) -> None:
    for event_id, action, key, age in (
        (1, "formed", "formed_at", timedelta(days=6)),
        (2, "filled", "filled_at", timedelta(days=2)),
        (3, "formed", "formed_at", timedelta(hours=2)),
    ):
        e = gap_event(event_id, action, gap=event_id)
        store.events.append(replace(e, payload={**e.payload, key: (NOW - age).isoformat()}))
    report = engine(store).run(NOW)
    assert report.skipped_old == 2
    assert [r.draft.ref_id for r in store.rows if r.draft.user_id == TRADER_ID] == ["3"]
    assert "2 events were too old" in caplog.text


def test_a_flapping_feed_sends_one_of_each_a_window_and_ends_on_the_last_state(
    store: MemoryAlertStore,
) -> None:
    sent: list[tuple[int, str]] = []

    def step(minute: int, status: str | None) -> None:
        at = NOW + timedelta(minutes=minute)
        if status is not None:
            store.events.append(replace(health_event(minute + 1, status), ts=at))
            engine(store).run(at)
        for claimed in store.claim_due(at, 100):
            if claimed.user_id != ADMIN_ID:
                continue
            for a in claimed.alerts:
                sent.append((minute, a.type.value.removeprefix("feed_")))
            ids = tuple(a.id for a in claimed.alerts)
            store.finish([Delivery(ADMIN_ID, claimed.chat_id, ids, "sent")], at)

    for minute in range(0, 61, 1):
        step(minute, {0: "stale", 5: "live"}.get(minute % 10))
    # "Stale" goes out 2 minutes after its event, and the 30-minute window of the next one runs
    # from then: 2 + 30 = 32. The one of minute 60 waits until 62.
    assert sent == [
        (2, "stale"),
        (5, "recovered"),
        (32, "stale"),
        (35, "recovered"),
    ]
    sent.clear()
    # It stays down.
    step(62, None)
    assert sent == [(62, "stale")]
    sent.clear()
    step(70, "stale")
    step(72, None)
    assert sent == []  # already told at minute 62


def test_an_outage_right_after_a_recovery_is_delivered_later(store: MemoryAlertStore) -> None:
    def at(minute: int) -> datetime:
        return NOW + timedelta(minutes=minute)

    def deliver(minute: int) -> list[str]:
        out = []
        for claimed in store.claim_due(at(minute), 100):
            if claimed.user_id != ADMIN_ID:
                continue
            out += [a.type.value for a in claimed.alerts]
            ids = tuple(a.id for a in claimed.alerts)
            store.finish([Delivery(ADMIN_ID, claimed.chat_id, ids, "sent")], at(minute))
        return out

    for event_id, minute, status in ((1, 0, "stale"), (2, 5, "live"), (3, 10, "stale")):
        store.events.append(replace(health_event(event_id, status), ts=at(minute)))
        engine(store).run(at(minute))
        deliver(minute)
        if status == "stale" and minute == 0:
            assert deliver(2) == ["feed_stale"]  # after the grace
    assert deliver(31) == []
    assert deliver(32) == ["feed_stale"]  # the window after the message of minute 2


def admin_messages(store: MemoryAlertStore, events: dict[int, str], until: int) -> list[str]:
    """Runs the engine and the sender every 4 seconds; `events` by second. Returns what the
    admin was sent, as "second type"."""
    sent: list[str] = []
    for second in range(0, until, 4):
        at = NOW + timedelta(seconds=second)
        if status := events.get(second):
            store.events.append(replace(health_event(second + 1, status), ts=at))
            engine(store).run(at)
        for claimed in store.claim_due(at, 100):
            if claimed.user_id != ADMIN_ID:
                continue
            sent += [f"{second} {a.type.value}" for a in claimed.alerts]
            ids = tuple(a.id for a in claimed.alerts)
            store.finish([Delivery(ADMIN_ID, claimed.chat_id, ids, "sent")], at)
    return sent


def test_a_short_gap_sends_nothing(store: MemoryAlertStore) -> None:
    assert admin_messages(store, {0: "stale", 28: "live"}, until=600) == []
    # "Stale" was still waiting when the feed came back; "live again" then has nothing to follow.
    assert statuses(store, ADMIN_ID) == [(AlertStatus.EXPIRED, AlertReason.OUTDATED), SUPPRESSED]


def test_an_outage_is_reported_after_the_grace_and_then_its_end(store: MemoryAlertStore) -> None:
    sent = admin_messages(store, {0: "stale", 180: "live"}, until=600)
    assert sent == ["120 feed_stale", "180 feed_recovered"]


def test_live_again_is_no_news_without_a_stale_message(store: MemoryAlertStore) -> None:
    assert admin_messages(store, {0: "live"}, until=600) == []


def test_a_lookup_the_database_refuses_is_retried_and_holds_up_nothing(
    store: MemoryAlertStore, caplog: pytest.LogCaptureFixture
) -> None:
    store.events.append(plan_event(1, "proposed"))
    feed(store, 2, NOW)
    worker = broken_engine(store, errors.UndefinedColumn("not migrated yet"))
    for minute in range(0, 50, 5):
        worker.run(NOW + timedelta(minutes=minute))
    assert statuses(store, TRADER_ID) == [PENDING]
    assert 1 not in store.done
    assert store.floor < 1  # the floor never passes an event still waiting
    assert caplog.text.count("event 1 could not be looked up") == 1
    engine(store, plan_brief_of(status=PlanStatus.PROPOSED)).run(NOW + timedelta(minutes=50))
    assert len(statuses(store, TRADER_ID)) == 2


def test_a_batch_is_not_blocked_by_events_waiting_for_another_try(
    store: MemoryAlertStore,
) -> None:
    for event_id in (1, 2, 3):
        store.events.append(plan_event(event_id, "proposed"))
    feed(store, 4, NOW)
    worker = broken_engine(store, errors.UndefinedColumn("no"), batch=2)
    worker.run(NOW)
    assert statuses(store, TRADER_ID) == [PENDING]


def test_a_record_that_can_never_be_read_is_marked_handled(store: MemoryAlertStore) -> None:
    store.events.append(plan_event(1, "proposed"))
    broken_engine(store, errors.InvalidTextRepresentation("bad id")).run(NOW)
    assert 1 in store.done


@pytest.mark.parametrize(
    ("refusal", "handled"),
    [(errors.CharacterNotInRepertoire("nul"), True), (errors.UndefinedColumn("x"), False)],
)
def test_an_alert_the_database_will_not_store_holds_up_no_other(
    store: MemoryAlertStore, refusal: Exception, handled: bool, caplog: pytest.LogCaptureFixture
) -> None:
    feed(store, 1, NOW, gap=1)
    feed(store, 2, NOW, gap=2)
    commit = store.commit_events

    def picky(
        event_ids: Sequence[int], drafts: Sequence[AlertDraft], now: datetime
    ) -> CommitResult:
        if any(d.event_id == 1 for d in drafts):
            raise refusal
        return commit(event_ids, drafts, now)

    store.commit_events = picky  # type: ignore[method-assign]
    worker = engine(store)
    for second in (0, 5, 10):
        worker.run(NOW + timedelta(seconds=second))
    errors_logged = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors_logged) == 2  # the batch and the event, once
    assert [r.draft.ref_id for r in store.rows if r.draft.user_id == TRADER_ID] == ["2"]
    assert (1 in store.done) is handled


def test_a_partial_gap_is_judged_by_when_price_entered_it(store: MemoryAlertStore) -> None:
    for event_id, entered in enumerate((timedelta(days=6), None, timedelta(hours=2)), start=1):
        e = gap_event(event_id, "partial", gap=event_id)
        at = None if entered is None else (NOW - entered).isoformat()
        store.events.append(replace(e, payload={**e.payload, "entered_at": at}))
    store.events.append(gap_event(4, "partial", gap=4))  # stored before the field existed
    report = engine(store).run(NOW)
    assert report.skipped_old == 3
    assert [r.draft.ref_id for r in store.rows if r.draft.user_id == TRADER_ID] == ["3"]


def test_an_account_event_reaches_its_member(store: MemoryAlertStore) -> None:
    payload = {"kind": "margin_mode", "mode": "cross"}
    store.events.append(event(1, EventType.ACCOUNT, payload, user_id=TRADER_ID))
    engine(store).run(NOW)
    assert statuses(store, TRADER_ID) == [PENDING]
    assert statuses(store, ADMIN_ID) == []


def test_a_fill_eight_hours_old_is_news_and_one_over_a_day_old_is_not(
    store: MemoryAlertStore,
) -> None:
    for event_id, age in enumerate((timedelta(hours=8), timedelta(hours=24, minutes=1)), start=1):
        e = gap_event(event_id, gap=event_id)
        at = (NOW - age).isoformat()
        store.events.append(replace(e, payload={**e.payload, "filled_at": at}))
    report = engine(store).run(NOW)
    assert report.skipped_old == 1
    assert [r.draft.ref_id for r in store.rows if r.draft.user_id == TRADER_ID] == ["1"]


def trend_events(store: MemoryAlertStore, *ids: int, at: datetime = NOW) -> None:
    payload = trend_text.change(trend_day(1, 0.62), trend_day(2, 0.0), 0.05)
    assert payload is not None
    for event_id in ids:
        store.events.append(event(event_id, EventType.TREND_FILTER, payload, ts=at))


def test_a_trend_filter_change_is_told_once_to_the_followers_of_the_wave_series(
    store: MemoryAlertStore,
) -> None:
    store.follows[BYBIT.id] = {TRADER_ID}
    trend_events(store, 1, 2)
    report = engine(store).run(NOW)
    assert (report.alerts, report.suppressed) == (2, 1)  # one per alert key, the repeat dropped
    assert statuses(store, TRADER_ID) == [PENDING, SUPPRESSED]
    assert statuses(store, ADMIN_ID) == []
    assert engine(store).run(NOW).events == 0


def test_an_old_trend_filter_event_sends_nothing(store: MemoryAlertStore) -> None:
    store.follows[BINANCE.id] = {TRADER_ID}
    trend_events(store, 1, at=NOW - timedelta(hours=2))
    assert engine(store).run(NOW).alerts == 0


def test_a_refused_trend_alert_is_logged_without_its_text(
    store: MemoryAlertStore, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(
        event_ids: Sequence[int], drafts: Sequence[AlertDraft], now: datetime
    ) -> CommitResult:
        if drafts:
            raise errors.CheckViolation(f"Failing row contains ({drafts[0].message})")
        return CommitResult()

    store.follows[BINANCE.id] = {TRADER_ID}
    trend_events(store, 1)
    store.commit_events = refuse  # type: ignore[method-assign]
    engine(store).run(NOW)
    assert "CheckViolation" in caplog.text
    assert "Stand aside" not in caplog.text


def road_map_events(store: MemoryAlertStore, *ids: int, now: datetime = NOW) -> None:
    t = Transition("entered", 0, now, 32_990.0, 1, 33_000.0, 32_990.0)
    payload = road_map_text.payload(5, "Crash", OWNER_STAGES, BYBIT.key, 0.1, t)
    for event_id in ids:
        store.events.append(event(event_id, EventType.ROAD_MAP, payload, user_id=TRADER_ID, ts=now))


def test_a_road_map_transition_is_told_once(store: MemoryAlertStore) -> None:
    road_map_events(store, 1)
    store.events.append(event(2, EventType.ROAD_MAP, {"kind": "changed"}, user_id=TRADER_ID))
    assert engine(store).run(NOW).alerts == 1
    assert engine(store).run(NOW).events == 0  # a restart reads nothing again
    assert statuses(store, TRADER_ID) == [PENDING]
    assert statuses(store, ADMIN_ID) == []
    # The same transition under a new event, long after the repeat window: still not told again.
    later = NOW + timedelta(days=2)
    road_map_events(store, 3, now=later)
    assert engine(store).run(later).alerts == 0
    assert statuses(store, TRADER_ID) == [PENDING]


@pytest.mark.parametrize("error", [errors.CheckViolation, errors.DataError])
def test_a_refused_alert_is_logged_without_its_text(
    store: MemoryAlertStore, caplog: pytest.LogCaptureFixture, error: type[Exception]
) -> None:
    def refuse(
        event_ids: Sequence[int], drafts: Sequence[AlertDraft], now: datetime
    ) -> CommitResult:
        if drafts:
            raise error(f"Failing row contains ({drafts[0].message})")
        return CommitResult()

    road_map_events(store, 1)
    store.commit_events = refuse  # type: ignore[method-assign]
    engine(store).run(NOW)
    assert error.__name__ in caplog.text
    assert "Crash" not in caplog.text


@pytest.mark.parametrize(
    ("error", "info", "said"),
    [
        (
            errors.UndefinedColumn,
            {F.MESSAGE_PRIMARY: b'column "x" of relation "alert" does not exist'},
            'UndefinedColumn: column "x" of relation "alert" does not exist',
        ),
        (
            errors.NotNullViolation,
            {F.MESSAGE_PRIMARY: b"secret", F.COLUMN_NAME: b"summary"},
            "NotNullViolation (summary)",
        ),
        (
            errors.CheckViolation,
            {F.MESSAGE_PRIMARY: b"secret", F.CONSTRAINT_NAME: b"alert_type_known"},
            "CheckViolation (alert_type_known)",
        ),
    ],
)
def test_what_a_database_error_puts_in_the_log(
    error: type[DatabaseError], info: dict[int, bytes | None], said: str
) -> None:
    assert why(error("Failing row contains (secret)", info=info)) == said
