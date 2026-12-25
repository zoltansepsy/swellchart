"""The same cases on Postgres, and what only a database can show. Set
SWELLCHART_TEST_DATABASE_URL (see the README) or these are skipped. The pool holds one
connection, so a method that took a second one while holding the first would time out here."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.domain import RoadMapDoneBy, RoadMapStatus
from swellchart.roadmap import store as road_map_store
from swellchart.roadmap.store import PostgresRoadMapStore
from tests.road_map_fakes import OWNER_STAGES, T0, bar, draft
from tests.test_road_map_store import CHECKS, Rig

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=5, open=True) as pool:
        yield pool


@pytest.fixture
def rig(pool: ConnectionPool) -> Iterator[Rig]:
    users = (uuid4(), uuid4())
    with pool.connection() as conn:
        for user_id in users:
            conn.execute(
                "insert into auth.users (id, instance_id, aud, role, email) "
                "values (%s, '00000000-0000-0000-0000-000000000000', 'authenticated', "
                "'authenticated', %s)",
                [user_id, f"{user_id}@example.test"],
            )
            conn.execute(
                "insert into private.app_user (user_id, role, must_change_password) "
                "values (%s, 'trader', false)",
                [user_id],
            )
        row = conn.execute(
            "insert into instrument (symbol, venue, kind, tick_size, watched) "
            "values (%s, 'test', 'spot', 0.01, true) returning id",
            [f"RM{uuid4().hex[:8]}"],
        ).fetchone()
    assert row is not None
    instrument = row[0]

    def events(user: UUID) -> list[dict[str, Any]]:
        with pool.connection() as conn:
            rows = conn.execute(
                "select payload from event where user_id = %s and type = 'road_map' order by id",
                [user],
            ).fetchall()
        return [r[0] for r in rows]

    yield Rig(PostgresRoadMapStore(pool), *users, instrument, events)
    with pool.connection() as conn:
        for user_id in users:
            conn.execute("delete from event where user_id = %s", [user_id])
            conn.execute("delete from auth.users where id = %s", [user_id])
        conn.execute("delete from instrument where id = %s", [instrument])


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_postgres_store(rig: Rig, check: Callable[[Rig], None]) -> None:
    check(rig)


def test_two_workers_at_once_write_one_event(rig: Rig) -> None:
    assert URL is not None
    made = rig.make()
    bars = [bar(1, 32_000)]
    together = Barrier(2)
    with ConnectionPool(URL, min_size=2, max_size=2, timeout=5, open=True) as two:
        store = PostgresRoadMapStore(two)

        def advance() -> int:
            together.wait()
            return len(store.advance(rig.alice, made.id, bars, bars[-1].close_at))

        with ThreadPoolExecutor(2) as threads:
            found = [f.result() for f in [threads.submit(advance) for _ in range(2)]]
    assert sorted(found) == [0, 1]
    assert rig.kinds(rig.alice) == ["changed", "entered"]


def test_reading_while_stages_come_and_go(rig: Rig) -> None:
    """Maps and stages are read in one statement: two would see two states."""
    assert URL is not None
    made = rig.make()
    short = replace(draft(), stages=OWNER_STAGES[:1], was=(1,))
    long = replace(draft(), was=(1, None, None, None))
    rig.store.set_stage(rig.alice, made.id, 0, T0)
    with ConnectionPool(URL, min_size=2, max_size=2, timeout=5, open=True) as two:
        store = PostgresRoadMapStore(two)

        def edit() -> None:
            for i in range(100):
                stored = store.get(rig.alice, made.id)
                assert stored is not None
                changed = short if i % 2 else long
                store.update(rig.alice, made.id, changed, stored.revision, T0)
                if not i % 2:
                    store.set_stage(rig.alice, made.id, 3, T0)

        with ThreadPoolExecutor(1) as threads:
            editing = threads.submit(edit)
            while not editing.done():
                for m in store.list_maps(rig.alice):
                    assert m.state.active < len(m.stages)
            editing.result()


def test_a_failed_event_leaves_the_state_unchanged(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = rig.make()
    monkeypatch.setattr(
        road_map_store,
        "_EVENT",
        "insert into event (type, ref_id, user_id, payload) values ('nothing', %s, %s, %s)",
    )
    with pytest.raises(Exception, match="event_type_check"):
        rig.store.advance(rig.alice, made.id, [bar(1, 32_000)], bar(1, 32_000).close_at)
    assert rig.store.get(rig.alice, made.id) == made


def test_the_database_checks_name_the_same_values(rig: Rig, pool: ConnectionPool) -> None:
    with pool.connection() as conn:
        checks: dict[str, str] = dict(
            conn.execute(
                "select conname, pg_get_constraintdef(oid) from pg_constraint "
                "where conrelid in ('road_map'::regclass, 'road_map_stage'::regclass) "
                "and contype = 'c'"
            ).fetchall()
        )
    for name, enum in (
        ("road_map_status_known", RoadMapStatus),
        ("road_map_stage_done_by_check", RoadMapDoneBy),
    ):
        for value in enum:
            assert f"'{value.value}'" in checks[name]
