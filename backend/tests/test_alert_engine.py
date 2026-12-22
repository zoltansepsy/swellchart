"""The engine: exactly once, dedupe (acceptance), quiet hours, old events."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

import pytest

from swellchart.alerts.engine import AlertEngine
from swellchart.alerts.sources import PlanBrief
from swellchart.domain import AlertReason, AlertStatus, PlanStatus
from swellchart.settings import AnalysisSettings
from swellchart.waves.lifecycle import EventRow
from swellchart.waves.snapshot import Snapshot
from tests.alert_fakes import (
    NOW,
    WEB,
    MemoryAlertStore,
    gap_event,
    health_event,
    plan_brief_of,
    plan_event,
)
from tests.conftest import ADMIN_ID, TRADER_ID
from tests.data_fakes import BYBIT, CME_BTC, INSTRUMENTS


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
    assert (urgent.draft.user_id, urgent.deliver_after, urgent.reason) == (ADMIN_ID, NOW, None)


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


def test_an_unreadable_event_does_not_stop_the_others(store: MemoryAlertStore) -> None:
    bad = gap_event(1)
    store.events = [
        type(bad)(1, NOW, bad.type, "3", None, {"action": "filled", "instrument": None}),
        gap_event(2),
    ]
    engine(store).run(NOW)
    assert len(store.rows) == 2
