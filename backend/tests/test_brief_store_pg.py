"""Integration tests for the daily brief's tables. They need a database with the migrations
applied: set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped.

The pool holds one connection, so a method that opened a second inside a transaction would hang.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from typing import Any

import psycopg
import pytest
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.alerts.model import AlertDraft
from swellchart.alerts.store import PostgresAlertStore
from swellchart.domain import AlertType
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
