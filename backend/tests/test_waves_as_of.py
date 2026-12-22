"""Replay reads: the stored counts as they stood at a past time."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

import pytest

from swellchart.domain import Degree, ScenarioStatus, Timeframe
from swellchart.waves import store as store_module
from swellchart.waves.as_of import _AS_OF_SQL, MemoryAsOfReader, set_as_of
from swellchart.waves.lifecycle import HeadRow, WaveWrite
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.store import MemoryScenarioStore
from tests.data_fakes import BINANCE
from tests.nest_fakes import snap
from tests.scenario_fakes import INSTRUMENT, WaveRig
from tests.swing_fakes import close
from tests.test_waves_step import make_rows
from tests.wave_fakes import T0

H1, H4 = Timeframe.H1, Timeframe.H4
LEGS = [(0, 100), (240, 120), (480, 110), (720, 140)]


def at(hours: int) -> datetime:
    return T0 + timedelta(hours=hours)


def s(sid: str, rank: int | None, hours: int, tf: Timeframe = H1, **kw: Any) -> Snapshot:
    return snap(sid, tf, Degree.MINOR, LEGS, rank=rank, as_of=at(hours), **kw)


def write(
    store: MemoryScenarioStore,
    snaps: list[Snapshot],
    *,
    first: int,
    left: int | None = None,
    current: bool = True,
) -> None:
    """Snapshots of one count (oldest first) and its head, written as the step would."""
    last = snaps[-1]
    head = HeadRow(
        last.id,
        last.status,
        last.rank,
        current,
        at(first),
        last.as_of,
        last.fingerprint(),
        at(left) if left is not None else None,
    )
    with store.session(BINANCE.id, snaps[0].timeframe) as session:
        session.write(BINANCE.id, snaps[0].timeframe, WaveWrite(tuple(snaps), (head,), (), ()))


def read(
    store: MemoryScenarioStore, hours: int, tfs: tuple[Timeframe, ...] = (H1, H4)
) -> list[Snapshot]:
    return MemoryAsOfReader(store).list_as_of(BINANCE.id, BINANCE.key, tfs, at(hours))


def ids(snaps: Sequence[Snapshot]) -> list[str]:
    return [x.id for x in snaps]


def test_the_newer_snapshot_wins_each_rank_and_ties_go_by_id() -> None:
    old, new = s("a", 1, 1), s("b", 1, 2)
    other_tf = s("c", 1, 1, H4)
    tie1, tie2 = s("d", 2, 3), s("e", 2, 3)
    out = set_as_of([old, new, other_tf, tie1, tie2])
    assert ids(out) == ["b", "e", "c"]  # ORDER (1h before 4h, as list_current), then rank


def test_rank_none_is_dropped_and_copies_are_current() -> None:
    gone = dataclasses.replace(s("a", 1, 1), status=ScenarioStatus.INVALIDATED)
    ended = dataclasses.replace(gone, rank=None)
    kept = dataclasses.replace(s("b", 2, 1), current=False, left_as_of=at(5))
    out = set_as_of([ended, kept])
    assert ids(out) == ["b"]
    assert out[0].current is True
    assert out[0].left_as_of is None


def test_a_count_that_ended_is_in_before_and_out_from_its_terminal_snapshot() -> None:
    store = MemoryScenarioStore()
    live = s("x", 1, 1)
    terminal = dataclasses.replace(s("x", None, 4), status=ScenarioStatus.INVALIDATED)
    write(store, [live, terminal], first=1, current=False)
    assert ids(read(store, 3)) == ["x"]
    assert ids(read(store, 4)) == []
    assert ids(read(store, 9)) == []


def test_a_count_that_had_not_started_is_excluded() -> None:
    store = MemoryScenarioStore()
    write(store, [s("x", 1, 5)], first=5)
    assert read(store, 4) == []
    assert ids(read(store, 5)) == ["x"]


def test_a_count_that_left_the_top_ranks_is_excluded_after_it_left() -> None:
    store = MemoryScenarioStore()
    write(store, [s("x", 3, 1)], first=1, left=6, current=False)
    assert ids(read(store, 5)) == ["x"]
    assert ids(read(store, 6)) == []


def test_a_departure_that_came_back_is_dropped_when_its_rank_was_reused() -> None:
    store = MemoryScenarioStore()
    # x held rank 2, left at 4 (y took rank 2), and came back at 8, which cleared left_as_of.
    write(store, [s("x", 2, 1), s("x", 2, 8)], first=1)
    write(store, [s("y", 2, 4)], first=4)
    assert ids(read(store, 6)) == ["y"]


def test_departure_whose_rank_was_never_reused_is_kept() -> None:
    """The documented gap (docs/decisions.md, UI·6): a count that left without its rank being
    taken and returned after T shows at T with its last snapshot before T."""
    store = MemoryScenarioStore()
    write(store, [s("x", 2, 1), s("x", 2, 8)], first=1)
    assert ids(read(store, 6)) == ["x"]


def test_other_instruments_and_timeframes_are_not_read() -> None:
    store = MemoryScenarioStore()
    write(store, [s("x", 1, 1, H4)], first=1)
    assert read(store, 3, (H1,)) == []
    assert MemoryAsOfReader(store).list_as_of(BINANCE.id + 1, "x", (H4,), at(3)) == []


def test_the_sql_selects_the_stores_columns() -> None:
    def columns(sql: str) -> list[str]:
        head = sql.split(" from ")[0].removeprefix("select ")
        return [c.strip() for c in head.split(", ") if c.strip()]

    mine = columns(_AS_OF_SQL)
    theirs = columns(store_module._SELECT_SNAPSHOT)
    assert mine[:-2] == theirs[:-2]
    assert [c.split(" as ")[-1] for c in mine[-2:]] == ["head_current", "head_left_as_of"]
    assert re.search(r"\bh\.tf = any", _AS_OF_SQL)


@pytest.fixture(scope="module")
def run() -> tuple[WaveRig, dict[int, list[tuple[str, int | None, object]]]]:
    rows = make_rows()
    rig = WaveRig(rows)
    live: dict[int, list[tuple[str, int | None, object]]] = {}
    for i in range(215, 300):
        rig.run(i)
        live[i] = [
            (x.id, x.rank, x.as_of)
            for x in rig.scenarios.list_current(INSTRUMENT.id, INSTRUMENT.key, [H1])
        ]
    return rig, live


def triples(snaps: Sequence[Snapshot]) -> list[tuple[str, int | None, object]]:
    return [(x.id, x.rank, x.as_of) for x in snaps]


def test_replay_equals_what_was_live_at_every_bar(
    run: tuple[WaveRig, dict[int, list[tuple[str, int | None, object]]]],
) -> None:
    rig, live = run
    reader = MemoryAsOfReader(rig.scenarios)
    assert any(live.values())
    for i, expected in live.items():
        got = reader.list_as_of(INSTRUMENT.id, INSTRUMENT.key, [H1], close(i))
        assert triples(got) == expected, f"bar {i}"


def test_more_data_after_t_changes_nothing() -> None:
    rig = WaveRig(make_rows())
    for i in range(215, 250):
        rig.run(i)
    reader = MemoryAsOfReader(rig.scenarios)
    before = triples(reader.list_as_of(INSTRUMENT.id, INSTRUMENT.key, [H1], close(235)))
    for i in range(250, 290):
        rig.run(i)
    after = triples(reader.list_as_of(INSTRUMENT.id, INSTRUMENT.key, [H1], close(235)))
    assert before
    assert before == after
