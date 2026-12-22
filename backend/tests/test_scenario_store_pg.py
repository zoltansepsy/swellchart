"""ScenarioStore tests, run on MemoryScenarioStore and (with SWELLCHART_TEST_DATABASE_URL, see
the README) on PostgresScenarioStore. The lifecycle runs through the store as the step does."""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Iterator
from datetime import timedelta
from uuid import uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.frame import Instrument
from swellchart.domain import ScenarioEventType, ScenarioStatus, Sensitivity
from swellchart.waves.lifecycle import HeadRow, WaveWrite
from swellchart.waves.store import (
    MemoryScenarioStore,
    PostgresScenarioStore,
    ScenarioStore,
    WaveState,
)
from tests.data_fakes import BINANCE
from tests.scenario_fakes import T0
from tests.test_waves_lifecycle import H4, IMPULSE, Harness
from tests.test_waves_search import search

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")


@pytest.fixture(params=["memory", "postgres"])
def env(request: pytest.FixtureRequest) -> Iterator[tuple[ScenarioStore, Instrument]]:
    if request.param == "memory":
        yield MemoryScenarioStore(), BINANCE
        return
    if not URL:
        pytest.skip("SWELLCHART_TEST_DATABASE_URL is not set")
    symbol = f"T{uuid4().hex[:10]}"
    with ConnectionPool(URL, min_size=1, max_size=1, open=True) as pool:
        with pool.connection() as conn:
            row = conn.execute(
                "insert into instrument (symbol, venue, kind, tick_size) "
                "values (%s, 'test', 'spot', 0.01) returning id",
                [symbol],
            ).fetchone()
        assert row is not None
        instrument = dataclasses.replace(BINANCE, id=row[0], key=f"{symbol}@test-spot")
        yield PostgresScenarioStore(pool), instrument
        with pool.connection() as conn:
            conn.execute(
                "delete from event where type = 'scenario' and ref_id in "
                "(select id from scenario_head where instrument_id = %s)",
                [instrument.id],
            )
            conn.execute(
                "delete from scenario_event where scenario_id in "
                "(select id from scenario_head where instrument_id = %s)",
                [instrument.id],
            )
            for table in ("scenario_head", "scenario", "wave_state"):
                conn.execute(f"delete from {table} where instrument_id = %s", [instrument.id])  # noqa: S608
            conn.execute("delete from instrument where id = %s", [instrument.id])


def test_the_first_run_writes_ranked_scenarios_and_created_events(
    env: tuple[ScenarioStore, Instrument],
) -> None:
    store, instrument = env
    h = Harness(store=store, instrument=instrument)
    h.run(IMPULSE)
    current = h.current()
    assert [s.rank for s in current] == list(range(1, len(current) + 1))
    top = current[0]
    assert "-4h-" in top.id
    assert store.get(top.id) == top
    assert h.events(top.id)[0].type is ScenarioEventType.CREATED
    assert store.list_current(instrument.id, instrument.key, [H4]) == current


def test_a_rerun_with_nothing_new_writes_nothing(env: tuple[ScenarioStore, Instrument]) -> None:
    store, instrument = env
    h = Harness(store=store, instrument=instrument)
    h.run(IMPULSE)
    top = h.current()[0]
    before = store.history(top.id, 100)[0]
    h.run(IMPULSE)
    assert store.history(top.id, 100)[0] == before


def test_history_is_oldest_first_and_the_status_listing_is_newest_first(
    env: tuple[ScenarioStore, Instrument],
) -> None:
    store, instrument = env
    h = Harness(store=store, instrument=instrument)
    h.run(IMPULSE)
    h.run([100, 110, 104, 130, 120, 140, 125])
    top = h.current()[0]
    history, more = store.history(top.id, 100)
    assert not more
    assert [s.as_of for s in history] == sorted(s.as_of for s in history)
    assert store.history(top.id, 1)[1] is (len(history) > 1)
    statuses = list(ScenarioStatus)
    listed = store.list_by_status(instrument.id, instrument.key, [H4], statuses, 50)
    assert [s.as_of for s in listed] == sorted((s.as_of for s in listed), reverse=True)


def test_the_wave_state_round_trips(env: tuple[ScenarioStore, Instrument]) -> None:
    store, instrument = env
    state = WaveState(
        as_of=T0,
        engine_version="t",
        settings_hash="h",
        restarted_on=T0.date(),
        timed_out=False,
        last_pivot={},
        levels={},
    )
    with store.session(instrument.id, H4) as s:
        assert s.load_state(instrument.id, H4) is None
        s.save_state(instrument.id, H4, state)
    with store.session(instrument.id, H4) as s:
        assert s.load_state(instrument.id, H4) == state


def test_a_snapshot_at_the_same_as_of_is_replaced_not_duplicated(
    env: tuple[ScenarioStore, Instrument],
) -> None:
    store, instrument = env
    h = Harness(store=store, instrument=instrument)
    h.run(IMPULSE)
    top = h.current()[0]
    changed = dataclasses.replace(top, score=top.score / 2)
    head = HeadRow(top.id, top.status, top.rank, True, top.as_of, top.as_of, changed.fingerprint())
    with store.session(instrument.id, H4) as s:
        s.write(instrument.id, H4, WaveWrite((changed,), (head,), (), ()))
    history, _ = store.history(top.id, 100)
    assert [x.as_of for x in history].count(top.as_of) == 1
    assert store.get(top.id) == changed


def test_the_state_round_trips_with_a_beam(env: tuple[ScenarioStore, Instrument]) -> None:
    store, instrument = env
    out = search([100.0, 110.0, 104.0, 130.0, 120.0, 140.0, 126.1234567891])
    assert out.levels[Sensitivity.COARSE].beam  # a real beam, with floats that must survive
    state = WaveState(
        as_of=T0 + timedelta(hours=8),
        engine_version="t",
        settings_hash="h",
        restarted_on=T0.date(),
        timed_out=True,
        last_pivot={Sensitivity.COARSE: T0, Sensitivity.MEDIUM: None},
        levels=out.levels,
    )
    with store.session(instrument.id, H4) as s:
        s.save_state(instrument.id, H4, state)
    with store.session(instrument.id, H4) as s:
        assert s.load_state(instrument.id, H4) == state
        s.touch_state(instrument.id, H4, T0 + timedelta(hours=12))
    with store.session(instrument.id, H4) as s:
        loaded = s.load_state(instrument.id, H4)
    assert loaded == dataclasses.replace(state, as_of=T0 + timedelta(hours=12))


def test_there_is_one_row_per_id_and_as_of(env: tuple[ScenarioStore, Instrument]) -> None:
    store, instrument = env
    h = Harness(store=store, instrument=instrument)
    h.run(IMPULSE)
    h.run([*IMPULSE, 126.0])
    h.run([*IMPULSE, 126.0])
    for snap in h.current():
        history, _ = store.history(snap.id, 100)
        assert len({x.as_of for x in history}) == len(history)
    if not isinstance(store, PostgresScenarioStore):
        return  # the table's primary key is checked below, on Postgres
    with store._pool().connection() as conn:
        total, distinct = conn.execute(
            "select count(*), count(distinct (id, as_of)) from scenario where instrument_id = %s",
            [instrument.id],
        ).fetchone() or (0, 0)
    assert total > 0
    assert total == distinct
