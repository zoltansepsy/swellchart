"""Turns new `event` rows into each user's `alert` rows (spec: Alerts; Users and access ›
Engine, alerts and copilot).

Each event is handled exactly once: its done marker and its alerts commit together, the marker's
primary key stops a second worker, and a crash before the commit leaves the event unmarked, so it
is read again. Everything is read first, one connection at a time; then one transaction writes.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import UUID

from psycopg import InterfaceError, OperationalError

from swellchart.alerts.model import MAX_EVENT_AGE, MAX_GAP_AGE, FeedEvent
from swellchart.alerts.rules import RouteContext, audience, drafts_for_events
from swellchart.alerts.sources import (
    PlanBrief,
    PlanLookup,
    ScenarioBrief,
    ScenarioReads,
    scenario_brief,
)
from swellchart.alerts.store import AlertStore
from swellchart.data.frame import Instrument
from swellchart.domain import EventType
from swellchart.settings import AnalysisSettings
from swellchart.waves.lifecycle import EventRow

log = logging.getLogger(__name__)

MAX_BATCHES = 10
SCENARIO_EVENTS = 20
SETTLE_EVERY = timedelta(minutes=1)
# The database being away: the batch is retried. Anything else a lookup raises is that record's.
_RETRY = (OperationalError, InterfaceError, ConnectionError, TimeoutError)


@dataclass(frozen=True, slots=True)
class EngineReport:
    events: int = 0
    alerts: int = 0
    suppressed: int = 0
    held: int = 0
    skipped_old: int = 0


class AlertEngine:
    def __init__(
        self,
        store: AlertStore,
        *,
        plans: PlanLookup,
        scenarios: ScenarioReads,
        instruments: Callable[[], list[Instrument]],
        settings: Callable[[], AnalysisSettings],
        web_url: str | None,
        batch: int = 200,
    ) -> None:
        self._store = store
        self._plans = plans
        self._scenarios = scenarios
        self._instruments = instruments
        self._settings = settings
        self._web_url = web_url
        self._batch = batch
        self._settled_at: datetime | None = None

    def run(self, now: datetime) -> EngineReport:
        totals = [0, 0, 0, 0, 0]
        for _ in range(MAX_BATCHES):
            events = self._store.pending_events(self._batch)
            if not events:
                if self._settled_at is None or now - self._settled_at >= SETTLE_EVERY:
                    self._store.settle(now)
                    self._settled_at = now
                break
            fresh, old = self._split(events, now)
            drafts = drafts_for_events(*self._context(fresh, now)) if fresh else []
            result = self._store.commit_events([e.id for e in events], drafts, now)
            for i, n in enumerate(
                (len(events), result.alerts, result.suppressed, result.held, old)
            ):
                totals[i] += n
            if len(events) < self._batch:
                break
        report = EngineReport(*totals)
        if report.skipped_old:
            log.warning("alerts: %s events were too old to alert", report.skipped_old)
        if report.alerts:
            log.info("alerts: %s", report)
        return report

    def _split(self, events: Sequence[FeedEvent], now: datetime) -> tuple[list[FeedEvent], int]:
        """The events to alert, and how many were too old to."""
        fresh: list[FeedEvent] = []
        old = 0
        for e in events:
            if e.type is EventType.ALERT:
                continue
            if _too_old(e, now):
                old += 1
            else:
                fresh.append(e)
        return fresh, old

    def _context(
        self, events: Sequence[FeedEvent], now: datetime
    ) -> tuple[list[FeedEvent], RouteContext]:
        """The events that could be looked up, and what routing them needs."""
        instruments = self._instruments()
        by_key = {i.key: i for i in instruments}
        analysis = self._settings()
        wanted: set[int] = set()
        for e in events:
            if e.type in (EventType.GAP, EventType.SCENARIO):
                key = str(e.payload.get("instrument"))
                keys = [key]
                if key == analysis.data.wave_series_btc:
                    keys.append(analysis.data.plan_instrument)
                wanted |= {by_key[k].id for k in keys if k in by_key}
        followers = self._store.followers(wanted) if wanted else {}
        admins = self._store.admin_ids()

        plans: dict[tuple[UUID, int], PlanBrief] = {}
        scenarios: dict[str, ScenarioBrief] = {}
        scenario_events: dict[str, list[EventRow]] = {}
        readable: list[FeedEvent] = []
        for e in events:
            try:
                if e.type is EventType.PLAN:
                    self._look_up_plan(e, plans)
                elif e.type is EventType.SCENARIO:
                    self._look_up_scenario(e, scenarios, scenario_events)
            except _RETRY:
                raise
            except Exception:
                # Marked handled with the batch: one bad record must not stop every alert.
                log.exception("alerts: event %s could not be looked up", e.id)
            else:
                readable.append(e)

        context = RouteContext(
            now=now,
            analysis=analysis,
            by_key=by_key,
            by_id={i.id: i for i in instruments},
            followers=followers,
            admins=admins,
            recipients={},
            plans=plans,
            scenarios=scenarios,
            scenario_events=scenario_events,
            web_url=self._web_url,
        )
        candidates: set[UUID] = {user for user, _ in plans}
        for e in events:
            if e.type is EventType.GAP or e.type is EventType.SCENARIO:
                candidates |= audience(str(e.payload.get("instrument")), context)
            elif e.type is EventType.HEALTH:
                candidates |= admins
        return readable, replace(context, recipients=self._store.recipients(candidates))

    def _look_up_plan(self, e: FeedEvent, plans: dict[tuple[UUID, int], PlanBrief]) -> None:
        plan_id = e.payload.get("plan_id")
        if (
            e.user_id is not None
            and isinstance(plan_id, int)
            and e.payload.get("kind") in ("proposed", "armed")
            and (e.user_id, plan_id) not in plans
        ):
            plan = self._plans(e.user_id, plan_id)
            if plan is not None:
                plans[(e.user_id, plan_id)] = plan

    def _look_up_scenario(
        self,
        e: FeedEvent,
        scenarios: dict[str, ScenarioBrief],
        scenario_events: dict[str, list[EventRow]],
    ) -> None:
        if e.payload.get("kind") not in ("invalidated", "target_hit"):
            return
        for sid in (e.payload.get("scenario_id"), e.payload.get("top_id")):
            if isinstance(sid, str) and sid not in scenarios:
                brief = scenario_brief(self._scenarios, sid)
                if brief is not None:
                    scenarios[sid] = brief
        subject = e.payload.get("scenario_id")
        if isinstance(subject, str) and subject not in scenario_events:
            scenario_events[subject] = self._scenarios.events(subject, SCENARIO_EVENTS)


def _too_old(e: FeedEvent, now: datetime) -> bool:
    """The row is old, or the gap it reports formed or filled long ago (its row is as new as the
    run that found it)."""
    if e.ts < now - MAX_EVENT_AGE:
        return True
    if e.type is not EventType.GAP:
        return False
    key = {"formed": "formed_at", "filled": "filled_at"}.get(str(e.payload.get("action")))
    if key is None:
        return False
    try:
        return datetime.fromisoformat(str(e.payload[key])) < now - MAX_GAP_AGE
    except (KeyError, TypeError, ValueError):
        return False  # no such time: the row's own age has been checked
