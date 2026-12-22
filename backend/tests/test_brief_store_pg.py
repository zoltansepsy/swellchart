"""Integration tests for the daily brief's tables. They need a database with the migrations
applied: set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped.

The pool holds one connection, so a method that opened a second inside a transaction would hang.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import psycopg
import pytest
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.alerts.model import AlertDraft
from swellchart.alerts.store import PostgresAlertStore
from swellchart.copilot.brief.facts import CountFacts, Lead, Section
from swellchart.copilot.brief.store import PostgresSectionStore
from swellchart.domain import AlertType, BriefLeadStatus, Timeframe
from tests.test_alert_store_pg import (
    NOW,
    URL,
    World,
    draft,
    one,
    pool,
    run,
    statuses,
    world,
)

__all__ = ["pool", "world"]  # fixtures
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")


def brief(user: Any, key: str = "brief:1", **kw: Any) -> AlertDraft:
    return draft(user, key=key, window=0, type=AlertType.DAILY_BRIEF, **kw)


def last_due(w: World) -> Any:
    return one(w.pool, "select last_due_at from daily_brief where user_id = %s", [w.trader])


def test_brief_members_are_those_who_can_receive(world: World) -> None:
    world.link(world.trader, 3001)
    world.link(world.admin, 3002)
    world.link(world.pending, 3003)
    run(world.pool, "update telegram_link set blocked_at = now() where user_id = %s", [world.admin])
    run(
        world.pool,
        "insert into user_settings (user_id, data) values (%s, %s)",
        [world.trader, Jsonb({"alerts": {"daily_brief": True, "timezone": "Europe/Budapest"}})],
    )
    [member] = [
        m
        for m in world.store.brief_members()
        if m.user_id in (world.trader, world.admin, world.pending)
    ]
    assert member.user_id == world.trader
    assert member.settings.daily_brief
    assert member.settings.timezone == "Europe/Budapest"
    assert member.last_due_at is None
    assert world.store.commit_brief(world.trader, None, NOW, brief(world.trader), NOW)
    [again] = [m for m in world.store.brief_members() if m.user_id == world.trader]
    assert again.last_due_at == NOW


def test_commit_brief_compares_and_sets(world: World) -> None:
    store = world.store
    assert store.commit_brief(world.trader, None, NOW, brief(world.trader), NOW)
    assert not store.commit_brief(world.trader, None, NOW, brief(world.trader), NOW)
    stale = NOW - timedelta(days=1)
    assert not store.commit_brief(world.trader, stale, NOW, brief(world.trader), NOW)
    assert statuses(world, world.trader) == [("pending", None)]
    tomorrow = NOW + timedelta(days=1)
    assert store.commit_brief(world.trader, NOW, tomorrow, brief(world.trader, "brief:2"), NOW)
    assert last_due(world) == tomorrow
    assert len(statuses(world, world.trader)) == 2


def test_a_failing_alert_leaves_the_brief_due(world: World) -> None:
    broken = replace(brief(world.trader), summary=None)  # type: ignore[arg-type]
    with pytest.raises(psycopg.Error):
        world.store.commit_brief(world.trader, None, NOW, broken, NOW)
    assert last_due(world) is None
    assert statuses(world, world.trader) == []


def test_two_workers_at_once_have_one_winner(world: World) -> None:
    assert URL is not None
    with ConnectionPool(URL, min_size=2, max_size=2, open=True, timeout=10) as two:
        store = PostgresAlertStore(two)
        with ThreadPoolExecutor(2) as threads:
            won = list(
                threads.map(
                    lambda _: store.commit_brief(world.trader, None, NOW, brief(world.trader), NOW),
                    range(2),
                )
            )
    assert sorted(won) == [False, True]
    assert len(statuses(world, world.trader)) == 1


def stored(w: World, bar_close: datetime, **kw: Any) -> Section:
    facts = CountFacts(
        instrument_id=w.instrument,
        instrument="T@test-spot",
        name="T · Test spot",
        tick_size=0.01,
        bar_close=bar_close,
        compared_with=bar_close - timedelta(days=1),
        price=1.5,
        counts=(),
        without_count=(Timeframe.D1,),
        compared=False,
        changes=(),
        conflicts=(),
    )
    return Section(facts, Lead(**{"status": BriefLeadStatus.WRITTEN, "text": "a", **kw}))


def test_sections_round_trip_first_writer_wins_and_prune(world: World) -> None:
    store = PostgresSectionStore(world.pool)
    assert store.get(world.instrument, NOW) is None
    mine = stored(world, NOW, model="m", input_tokens=5, output_tokens=6)
    assert store.save(mine) == mine
    assert store.save(stored(world, NOW, text="b")) == mine
    assert store.get(world.instrument, NOW) == mine
    old = stored(world, NOW - timedelta(days=40), status=BriefLeadStatus.FAILED, text=None)
    store.save(old)
    assert store.prune(NOW - timedelta(days=30)) >= 1
    assert store.get(world.instrument, old.facts.bar_close) is None
    assert store.get(world.instrument, NOW) == mine


def test_unreadable_facts_read_as_missing(world: World) -> None:
    run(
        world.pool,
        "insert into brief_section (instrument_id, bar_close, facts, lead_status) "
        "values (%s, %s, '{\"nope\": 1}', 'skipped')",
        [world.instrument, NOW],
    )
    assert PostgresSectionStore(world.pool).get(world.instrument, NOW) is None


def test_the_lead_status_check_mirrors_the_enum(pool: ConnectionPool) -> None:
    definition = one(
        pool,
        "select pg_get_constraintdef(oid) from pg_constraint where conname = %s",
        ["brief_section_lead_status_known"],
    )
    assert set(re.findall(r"'([a-z_]+)'", definition)) == {m.value for m in BriefLeadStatus}
