"""The waves step with other timeframes and gaps around it (#22)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from swellchart.domain import Direction, Guideline, Timeframe
from swellchart.waves.nest_store import MemoryNestReader, NestReader, nest_reader_for
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.step import SearchWaves, WaveResult
from swellchart.waves.synthetic import ImpulseShape, SyntheticSpec, generate
from tests.nest_fakes import parents_for, raw_gap, seed_set
from tests.scenario_fakes import H1, INSTRUMENT, WaveRig, impulse_rows, wave_settings
from tests.swing_fakes import close

H4 = Timeframe.H4
N = 330


def make_rows() -> list[tuple[float, ...]]:
    sw = generate(
        SyntheticSpec(
            shape=ImpulseShape(),
            direction=Direction.UP,
            depth=3,
            bars=360,
            timeframe=Timeframe.H1,
            ratio_noise=0.05,
            path_noise=0.1,
            seed=0,
        )
    )
    return impulse_rows(sw)


@pytest.fixture(scope="module")
def rows() -> list[tuple[float, ...]]:
    return make_rows()


def rig_with(rows: list[tuple[float, ...]], reader: NestReader | None = None) -> WaveRig:
    rig = WaveRig(rows)
    if reader is not None:
        rig.steps[2] = SearchWaves(rig.scenarios, nest=reader)
    return rig


def parents_from(rig: WaveRig, rank: int = 1) -> list[Snapshot]:
    top = next(
        s
        for s in rig.scenarios.list_current(INSTRUMENT.id, INSTRUMENT.key, [H1])
        if s.in_progress and s.pattern.value == "impulse"
    )
    return parents_for(top, close(N), rank=rank)


def nested(result: WaveResult) -> list[Snapshot]:
    return [s for s in result.scenarios if s.parent_id is not None]


def test_children_get_a_parent_and_the_fit_guideline(rows: list[tuple[float, ...]]) -> None:
    rig = rig_with(rows)
    first = rig.run(N - 1)
    assert not nested(first)
    assert all(Guideline.FIT_WITH_PARENT.value not in s.breakdown for s in first.scenarios)
    seed_set(rig.scenarios, H4, parents_from(rig), close(N - 2))
    again = rig.run(N - 1)
    assert (again.ran, again.reason, again.restarted) == ("searched", "nesting changed", False)
    kids = nested(again)
    assert kids
    assert {s.parent_id for s in kids} <= {"btcusdt-4h-000001", "btcusdt-4h-000002"}
    fits = {s.breakdown[Guideline.FIT_WITH_PARENT.value] for s in kids}
    assert 1.0 in fits
    for s in again.scenarios:
        assert Guideline.FIT_WITH_PARENT.value in s.breakdown  # a parent exists at each degree


def test_a_repeated_as_of_is_tracked_and_keeps_the_fingerprint(
    rows: list[tuple[float, ...]],
) -> None:
    rig = rig_with(rows)
    rig.run(N - 1)
    seed_set(rig.scenarios, H4, parents_from(rig), close(N - 2))
    rig.run(N - 1)
    state = rig.scenarios.states[(INSTRUMENT.id, H1)]
    assert state.nest_fingerprint is not None
    before = dict(rig.scenarios.snapshots)
    again = rig.run(N - 1)
    assert again.ran == "tracked"
    assert rig.scenarios.snapshots == before
    assert rig.scenarios.states[(INSTRUMENT.id, H1)].nest_fingerprint == state.nest_fingerprint


def test_a_changed_parent_set_reruns_at_the_next_close(rows: list[tuple[float, ...]]) -> None:
    # Counts by size (#96), all of them aligned with the parents: with recent start points some
    # children are not, and fit at 0.5 before anything is demoted.
    rig = WaveRig(
        rows, config=wave_settings(recent_anchors_per_level=0, oversized_wave_penalty=0.0)
    )
    rig.run(N - 1)
    parents = parents_from(rig)
    seed_set(rig.scenarios, H4, parents, close(N - 2))
    rig.run(N - 1)
    for n in range(N, 336):  # bar 336 has no new pivot and nothing else to search for
        rig.run(n)
    fit = Guideline.FIT_WITH_PARENT.value
    before = {s.breakdown[fit] for s in rig.run(335).scenarios if s.parent_id is not None}
    assert before == {1.0}
    seed_set(rig.scenarios, H4, [replace(p, rank=9) for p in parents], close(N - 2))
    # The parents were demoted: the next close re-runs for that reason alone (no new pivot) and
    # the children's fit with them drops.
    r = rig.run(336)
    assert (r.ran, r.reason, r.restarted) == ("searched", "nesting changed", False)
    kids = [s for s in r.scenarios if s.parent_id is not None]
    assert {s.parent_id for s in kids} == {"btcusdt-4h-000001", "btcusdt-4h-000002"}
    assert {s.breakdown[fit] for s in kids} == {0.5}
    assert rig.run(336).ran == "tracked"
    assert rig.run(337).reason != "daily restart"


def test_a_timeframe_newer_than_as_of_is_not_used(rows: list[tuple[float, ...]]) -> None:
    rig = rig_with(rows)
    rig.run(N - 1)
    seed_set(rig.scenarios, H4, parents_from(rig), close(N + 5))  # as of the future
    r = rig.run(N - 1)
    assert not nested(r)
    assert all(Guideline.FIT_WITH_PARENT.value not in s.breakdown for s in r.scenarios)


def test_gaps_formed_or_filled_after_as_of_change_nothing(rows: list[tuple[float, ...]]) -> None:
    as_of = close(N - 1)
    open_gap = raw_gap(1, 150.0, formed_at=as_of - timedelta(days=2))
    later = raw_gap(2, 150.0, formed_at=as_of + timedelta(hours=3))
    results = []
    for gaps in (
        [open_gap],
        [open_gap, later],
        [replace(open_gap, filled_at=as_of + timedelta(hours=5)), later],
    ):
        rig = WaveRig(rows)
        rig.steps[2] = SearchWaves(rig.scenarios, nest=MemoryNestReader(rig.scenarios, gaps, (4,)))
        rig.run(N - 1)
        results.append(dict(rig.scenarios.snapshots))
    assert results[0] == results[1] == results[2]


def test_a_gap_in_a_target_zone_reaches_the_snapshots(rows: list[tuple[float, ...]]) -> None:
    rig = rig_with(rows)
    first = rig.run(N - 1)
    top = next(s for s in first.scenarios if s.targets)
    level = top.targets[0].low
    gap = raw_gap(9, level, formed_at=close(N - 1) - timedelta(days=3))
    rig2 = WaveRig(rows)
    rig2.steps[2] = SearchWaves(rig2.scenarios, nest=MemoryNestReader(rig2.scenarios, [gap], (4,)))
    r = rig2.run(N - 1)
    refs = [c for s in r.scenarios for z in s.targets for c in z.confluence]
    assert any(c.kind == "cme_gap" and c.ref == "9" for c in refs)
    assert any(Guideline.GAP_CONFLUENCE.value in s.breakdown for s in r.scenarios)


def test_the_memory_reader_is_the_default_for_a_memory_store(rows: list[tuple[float, ...]]) -> None:
    rig = WaveRig(rows)
    assert isinstance(nest_reader_for(rig.scenarios), MemoryNestReader)
    assert rig.waves._nest is None  # the step picks it from the store
