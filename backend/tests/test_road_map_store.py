"""The road map stores, the same cases on the memory one and (test_road_map_store_pg.py) on
Postgres."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from swellchart.domain import RoadMapStatus
from swellchart.roadmap.model import MAX_ROAD_MAPS, RoadMap
from swellchart.roadmap.store import (
    KeyReusedError,
    MemoryRoadMapStore,
    RevisionConflictError,
    RoadMapStore,
    TooManyRoadMapsError,
)
from tests.road_map_fakes import OWNER_STAGES, T0, bar, draft

LATER = T0 + timedelta(hours=1)


@dataclass
class Rig:
    store: RoadMapStore
    alice: UUID
    bob: UUID
    instrument: int
    # The payloads of a member's events, oldest first.
    events: Callable[[UUID], list[dict[str, object]]]

    def make(self, user: UUID | None = None, *, key: UUID | None = None) -> RoadMap:
        return self.store.create(user or self.alice, self.instrument, draft(), T0, key or uuid4())

    def kinds(self, user: UUID) -> list[object]:
        return [e["kind"] for e in self.events(user)]


@pytest.fixture
def rig() -> Rig:
    store = MemoryRoadMapStore({1: ("BTCUSDT@binance-spot", 0.01)})
    return Rig(
        store,
        uuid4(),
        uuid4(),
        1,
        lambda user: [e.payload for e in store.events if e.user_id == user],
    )


def check_create_and_read(rig: Rig) -> None:
    made = rig.make()
    assert made.stages == OWNER_STAGES
    assert (made.revision, made.state.status, made.state.active) == (1, RoadMapStatus.ACTIVE, 0)
    assert rig.store.get(rig.alice, made.id) == made
    second = rig.make()
    assert [m.id for m in rig.store.list_maps(rig.alice)] == [second.id, made.id]
    assert [m.id for m in rig.store.list_maps(rig.alice, rig.instrument)] == [second.id, made.id]
    assert rig.store.list_maps(rig.alice, rig.instrument + 1000) == []
    assert rig.kinds(rig.alice) == ["changed", "changed"]
    found = [f for f in rig.store.following() if f.user_id == rig.alice]
    assert {f.road_map_id for f in found} == {made.id, second.id}


def check_the_same_key_stores_once(rig: Rig) -> None:
    key = uuid4()
    assert rig.make(key=key).id == rig.make(key=key).id
    assert len(rig.store.list_maps(rig.alice)) == 1
    assert rig.kinds(rig.alice) == ["changed"]


def check_the_same_key_with_other_content_is_refused(rig: Rig) -> None:
    key = uuid4()
    made = rig.make(key=key)
    for other in (
        replace(draft(), name="Corrected"),
        replace(draft(), reversal=0.2),
        replace(draft(), stages=OWNER_STAGES[:2], was=(None, None)),
    ):
        with pytest.raises(KeyReusedError) as refused:
            rig.store.create(rig.alice, rig.instrument, other, T0, key)
        assert refused.value.road_map_id == made.id
    assert rig.store.list_maps(rig.alice) == [made]


def check_the_limit(rig: Rig) -> None:
    key = uuid4()
    rig.make(key=key)
    for _ in range(MAX_ROAD_MAPS - 1):
        rig.make()
    with pytest.raises(TooManyRoadMapsError):
        rig.make()
    rig.make(key=key)  # a repeat of a create already stored is not a 21st
    rig.make(rig.bob)


def check_advancing_writes_once(rig: Rig) -> None:
    made = rig.make()
    bars = [bar(1, 32_000), bar(2, 31_420), bar(3, 34_600)]
    found = rig.store.advance(rig.alice, made.id, bars, bars[-1].close_at)
    assert [t.kind for t in found] == ["entered", "stage_done"]
    assert rig.store.advance(rig.alice, made.id, bars, bars[-1].close_at) == ()
    assert rig.kinds(rig.alice) == ["changed", "entered", "stage_done"]
    stored = rig.store.get(rig.alice, made.id)
    assert stored is not None
    assert (stored.state.active, stored.state.visit, stored.revision) == (1, 2, 1)
    assert stored.state.progress[0].extreme == 31_420
    assert stored.state.evaluated_through == bars[-1].close_at
    event = rig.events(rig.alice)[1]
    assert event["summary"] == "Crash and recovery: stage 1 reached, 31,000–33,000"
    assert rig.events(rig.alice)[2]["summary"] == (
        "Crash and recovery: stage 1 done, now stage 2, up to 90,000–100,000"
    )


def check_quiet_minutes_move_only_the_mark(rig: Rig) -> None:
    made = rig.make()
    assert rig.store.advance(rig.alice, made.id, [bar(1, 49_000)], LATER) == ()
    stored = rig.store.get(rig.alice, made.id)
    assert stored is not None
    assert stored.state.evaluated_through == LATER
    assert stored.updated_at == made.updated_at
    assert rig.kinds(rig.alice) == ["changed"]


def check_a_cancel_is_stored(rig: Rig) -> None:
    made = rig.make()
    rig.store.advance(rig.alice, made.id, [bar(1, 65_000)], bar(1, 65_000).close_at)
    stored = rig.store.get(rig.alice, made.id)
    assert stored is not None
    assert stored.state.cancelled is not None
    assert (stored.state.status, stored.state.cancelled.price) == ("cancelled", 64_603.12)
    assert rig.events(rig.alice)[-1]["summary"] == (
        "Crash and recovery: cancelled, price went above 64,603.12"
    )
    assert all(f.road_map_id != made.id for f in rig.store.following())
    again = rig.store.set_stage(rig.alice, made.id, 0, LATER)
    assert again is not None
    assert again.state.cancelled is None


def check_editing(rig: Rig) -> None:
    made = rig.make()
    changed = replace(draft(was=[1, 2, 3, 4]), name="Again")
    with pytest.raises(RevisionConflictError):
        rig.store.update(rig.alice, made.id, changed, 7, LATER)
    updated = rig.store.update(rig.alice, made.id, changed, 1, LATER)
    assert updated is not None
    assert (updated.name, updated.revision, updated.updated_at) == ("Again", 2, LATER)
    shorter = draft(OWNER_STAGES[:2], was=[1, 2])
    updated = rig.store.update(rig.alice, made.id, shorter, 2, LATER)
    assert updated is not None
    assert len(updated.stages) == 2
    assert rig.store.get(rig.alice, made.id) == updated
    assert rig.kinds(rig.alice) == ["changed"] * 3


def check_marking_by_hand(rig: Rig) -> None:
    made = rig.make()
    moved = rig.store.set_stage(rig.alice, made.id, 1, LATER)
    assert moved is not None
    assert moved.state.active == 1
    assert moved.revision == 1
    assert rig.store.set_stage(rig.alice, made.id, 1, LATER) == moved
    assert rig.kinds(rig.alice) == ["changed", "changed"]
    with pytest.raises(ValueError, match="no stage"):
        rig.store.set_stage(rig.alice, made.id, 5, LATER)
    done = rig.store.set_stage(rig.alice, made.id, 4, LATER)
    assert done is not None
    assert done.state.status == RoadMapStatus.DONE


def check_another_member_has_nothing(rig: Rig) -> None:
    made = rig.make()
    assert rig.store.get(rig.bob, made.id) is None
    assert rig.store.list_maps(rig.bob) == []
    assert rig.store.update(rig.bob, made.id, draft(was=[1, 2, 3, 4]), 1, LATER) is None
    assert rig.store.set_stage(rig.bob, made.id, 1, LATER) is None
    assert rig.store.advance(rig.bob, made.id, [bar(1, 32_000)], LATER) == ()
    assert rig.store.delete(rig.bob, made.id) is False
    assert rig.store.get(rig.alice, made.id) == made
    assert rig.kinds(rig.bob) == []


def check_deleting(rig: Rig) -> None:
    made = rig.make()
    assert rig.store.delete(rig.alice, made.id) is True
    assert rig.store.delete(rig.alice, made.id) is False
    assert rig.store.get(rig.alice, made.id) is None
    assert rig.kinds(rig.alice) == ["changed", "changed"]


CHECKS = (
    check_create_and_read,
    check_the_same_key_stores_once,
    check_the_same_key_with_other_content_is_refused,
    check_the_limit,
    check_advancing_writes_once,
    check_quiet_minutes_move_only_the_mark,
    check_a_cancel_is_stored,
    check_editing,
    check_marking_by_hand,
    check_another_member_has_nothing,
    check_deleting,
)


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_memory_store(rig: Rig, check: Callable[[Rig], None]) -> None:
    check(rig)
