"""PostgresAsOfReader equals MemoryAsOfReader over the same writes (run with
SWELLCHART_TEST_DATABASE_URL, see the README; skipped without it)."""

from __future__ import annotations

import pytest

from swellchart.data.frame import Instrument
from swellchart.waves.as_of import MemoryAsOfReader, PostgresAsOfReader
from swellchart.waves.store import MemoryScenarioStore, PostgresScenarioStore, ScenarioStore
from tests.scenario_fakes import T0
from tests.test_scenario_store_pg import URL, env  # noqa: F401
from tests.test_waves_lifecycle import H4, IMPULSE, STEP, Harness

pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")


@pytest.fixture
def pg(
    env: tuple[ScenarioStore, Instrument],  # noqa: F811
) -> tuple[PostgresScenarioStore, Instrument]:
    store, instrument = env
    if not isinstance(store, PostgresScenarioStore):
        pytest.skip("the memory variant of the store fixture")
    return store, instrument


def test_the_postgres_reader_matches_the_memory_reader(
    pg: tuple[PostgresScenarioStore, Instrument],
) -> None:
    store, instrument = pg
    mem = MemoryScenarioStore()
    runs: list[list[float]] = [
        IMPULSE,
        [*IMPULSE, 125],
        [*IMPULSE, 125, 150],
        [100, 110, 104, 130, 120, 140, 125, 150, 135],
    ]
    for prices in runs:
        Harness(store=store, instrument=instrument).run(prices)
        Harness(store=mem, instrument=instrument).run(prices)
    pool = store.pool
    reader = PostgresAsOfReader(pool)
    memory = MemoryAsOfReader(mem)
    ticks = [T0 + STEP * n for n in range(0, 30)]
    seen = 0
    for t in ticks:
        got = reader.list_as_of(instrument.id, instrument.key, [H4], t)
        want = memory.list_as_of(instrument.id, instrument.key, [H4], t)
        assert [(s.id, s.rank, s.as_of) for s in got] == [(s.id, s.rank, s.as_of) for s in want]
        seen += len(got)
    assert seen > 0
