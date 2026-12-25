"""The worker's road map job."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest

from swellchart.domain import RoadMapStatus, Timeframe
from swellchart.roadmap.job import RoadMapJob
from swellchart.roadmap.model import MinuteBar, Transition
from swellchart.roadmap.store import MemoryRoadMapStore
from tests.data_fakes import MemoryCandleStore
from tests.road_map_fakes import T0, bar, draft, frame

USER = uuid4()


class Store(MemoryRoadMapStore):
    def __init__(self) -> None:
        super().__init__({1: ("BTCUSDT@binance-spot", 0.01)})
        self.calls: list[tuple[int, int, datetime]] = []  # map, bars, through
        self.broken: set[int] = set()

    def advance(
        self, user_id: UUID, road_map_id: int, bars: Sequence[MinuteBar], through: datetime
    ) -> tuple[Transition, ...]:
        if road_map_id in self.broken:
            raise RuntimeError("row contains Crash and recovery")
        self.calls.append((road_map_id, len(bars), through))
        assert list(bars) == sorted(bars, key=lambda b: b.close_at)
        return super().advance(user_id, road_map_id, bars, through)

    def make(self) -> int:
        return self.create(USER, 1, draft(), T0, uuid4()).id


def candles(*bars: MinuteBar, spikes: Sequence[int] = ()) -> MemoryCandleStore:
    store = MemoryCandleStore()
    store.bars[1, Timeframe.M1] = frame(bars, spikes=spikes)
    return store


def test_bars_are_followed_and_a_restart_adds_no_event() -> None:
    store = Store()
    made = store.make()
    market = candles(bar(1, 32_000), bar(2, 31_420), bar(3, 34_600))
    report = RoadMapJob(store, market).run()
    assert (report.followed, report.advanced, report.transitions, report.failed) == (1, 1, 2, 0)
    events = len(store.events)
    store.calls.clear()
    again = RoadMapJob(store, market).run()
    assert (again.transitions, store.calls, len(store.events)) == (0, [], events)
    stored = store.get(USER, made)
    assert stored is not None
    assert stored.state.active == 1


def test_spikes_are_left_out() -> None:
    store = Store()
    made = store.make()
    report = RoadMapJob(store, candles(bar(1, 70_000), bar(2, 49_000), spikes=[0])).run()
    assert report.transitions == 0
    stored = store.get(USER, made)
    assert stored is not None
    assert stored.state.status is RoadMapStatus.ACTIVE


def test_a_long_outage_is_read_in_windows_and_late_bars_are_still_read() -> None:
    store = Store()
    made = store.make()
    far = 5 * 24 * 60
    market = candles(bar(1, 49_000), bar(far, 32_000))
    assert RoadMapJob(store, market).run().transitions == 1
    assert [c[2] for c in store.calls] == [
        T0 + timedelta(days=2),
        T0 + timedelta(days=4),
        bar(far, 1).close_at,
    ]
    # Bars that arrive later than these, though dated long before now, are read next time.
    market.bars[1, Timeframe.M1] = frame([bar(1, 49_000), bar(far, 32_000), bar(far + 1, 65_000)])
    assert RoadMapJob(store, market).run().transitions == 1
    stored = store.get(USER, made)
    assert stored is not None
    assert stored.state.status is RoadMapStatus.CANCELLED


def test_no_bars_and_no_maps() -> None:
    assert RoadMapJob(Store(), candles()).run().followed == 0
    store = Store()
    store.make()
    assert RoadMapJob(store, candles()).run().advanced == 0
    assert store.calls == []


def test_one_failing_map_does_not_stop_the_others(caplog: pytest.LogCaptureFixture) -> None:
    store = Store()
    broken, fine = store.make(), store.make()
    store.broken.add(broken)
    market = candles(bar(1, 32_000), bar(5 * 24 * 60, 49_000))
    report = RoadMapJob(store, market).run()
    assert (report.advanced, report.failed, report.transitions) == (1, 1, 2)
    assert {c[0] for c in store.calls} == {fine}
    assert "Crash and recovery" not in caplog.text
    assert f"road map {broken}" in caplog.text


def test_a_map_far_behind_that_keeps_failing_does_not_hold_back_the_others() -> None:
    store = Store()
    broken, fine = store.make(), store.make()
    store.broken.add(broken)
    day = 24 * 60
    # The healthy map's price reaches the first zone on day 70: more than one run's 60 days on.
    market = candles(bar(1, 49_000), bar(70 * day, 32_000))
    job = RoadMapJob(store, market)
    job.run()
    report = job.run()
    assert (report.failed, report.transitions) == (1, 1)
    stored = store.get(USER, fine)
    assert stored is not None
    assert stored.state.evaluated_through == bar(70 * day, 1).close_at
