"""The trend filter stores, the same cases on the memory one and (test_trend_store_pg.py) on
Postgres."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

import pytest

from swellchart.trend.model import TrendRun
from swellchart.trend.store import MemoryTrendStore, Saved, TrendStore
from tests.trend_fakes import day

BAND = 0.05


@dataclass
class Rig:
    store: TrendStore
    instrument: int
    # The payloads of the trend filter events, oldest first.
    events: Callable[[], list[dict[str, object]]]


@pytest.fixture
def rig() -> Rig:
    store = MemoryTrendStore()
    return Rig(store, 1, lambda: list(store.events))


FIRST = [day(1, 0.0), day(2, 0.5, score=0.5), day(3, 0.5, score=0.5), day(4, 0.5, score=1.0)]


def check_the_first_fill_announces_nothing(rig: Rig) -> None:
    assert rig.store.latest(rig.instrument) is None
    assert rig.store.save(rig.instrument, FIRST, BAND) == Saved(4, 0, False)
    assert rig.store.latest(rig.instrument) == FIRST[-1]
    assert rig.events() == []


def check_saving_again_writes_nothing(rig: Rig) -> None:
    rig.store.save(rig.instrument, FIRST, BAND)
    assert rig.store.save(rig.instrument, FIRST, BAND) == Saved(0, 0, False)


def check_a_new_day_with_a_changed_limit_is_announced_once(rig: Rig) -> None:
    rig.store.save(rig.instrument, FIRST, BAND)
    more = [*FIRST, day(5, 0.0)]
    assert rig.store.save(rig.instrument, more, BAND) == Saved(1, 0, True)
    assert rig.store.save(rig.instrument, more, BAND) == Saved(0, 0, False)
    [event] = rig.events()
    assert (event["kind"], event["previous_limit"], event["size_limit"]) == ("flat", 0.5, 0.0)


def check_a_new_day_without_a_change_announces_nothing(rig: Rig) -> None:
    rig.store.save(rig.instrument, FIRST, BAND)
    assert rig.store.save(rig.instrument, [*FIRST, day(5, 0.5)], BAND) == Saved(1, 0, False)
    assert rig.events() == []


def check_computing_the_same_days_differently_announces_nothing(rig: Rig) -> None:
    rig.store.save(rig.instrument, FIRST, BAND)
    other = [replace(d, size_limit=d.size_limit / 5, wanted=d.wanted / 5) for d in FIRST]
    assert rig.store.save(rig.instrument, other, BAND) == Saved(3, 0, False)
    assert rig.events() == []


def check_rows_no_longer_in_the_history_are_removed(rig: Rig) -> None:
    rig.store.save(rig.instrument, FIRST, BAND)
    assert rig.store.save(rig.instrument, FIRST[2:], BAND) == Saved(0, 2, False)
    assert [r.known_from for r in rig.store.history(rig.instrument).runs] == [
        FIRST[2].known_at,
        FIRST[3].known_at,
    ]


def check_a_late_save_of_an_older_history_is_ignored(rig: Rig) -> None:
    rig.store.save(rig.instrument, FIRST, BAND)
    more = [*FIRST, day(5, 0.0)]
    rig.store.save(rig.instrument, more, BAND)
    assert rig.store.save(rig.instrument, FIRST, BAND) == Saved(0, 0, False)
    assert rig.store.latest(rig.instrument) == more[-1]
    assert rig.store.save(rig.instrument, more, BAND) == Saved(0, 0, False)
    assert len(rig.events()) == 1


def check_floats_come_back_exactly(rig: Rig) -> None:
    exact = day(1, 0.1 + 0.2, close=100.00000000000001, volatility=1 / 3)
    rig.store.save(rig.instrument, [exact], BAND)
    assert rig.store.latest(rig.instrument) == exact


def check_history_merges_equal_days(rig: Rig) -> None:
    empty = rig.store.history(rig.instrument)
    assert (empty.through, empty.runs) == (None, ())
    rig.store.save(rig.instrument, FIRST, BAND)
    history = rig.store.history(rig.instrument)
    assert history.through == FIRST[-1].known_at
    assert history.runs == (
        TrendRun(FIRST[0].known_at, 0.0, 0.0),
        TrendRun(FIRST[1].known_at, 0.5, 0.5),
        TrendRun(FIRST[3].known_at, 1.0, 0.5),
    )


CHECKS = [
    check_the_first_fill_announces_nothing,
    check_saving_again_writes_nothing,
    check_a_new_day_with_a_changed_limit_is_announced_once,
    check_a_new_day_without_a_change_announces_nothing,
    check_computing_the_same_days_differently_announces_nothing,
    check_rows_no_longer_in_the_history_are_removed,
    check_a_late_save_of_an_older_history_is_ignored,
    check_floats_come_back_exactly,
    check_history_merges_equal_days,
]


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_memory_store(rig: Rig, check: Callable[[Rig], None]) -> None:
    check(rig)
