"""The market cap store: cases that run on the memory store here and on Postgres in
`test_market_cap_store_pg.py`."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from swellchart.domain import MarketCapError, Timeframe
from swellchart.market_cap.checks import faulty
from swellchart.market_cap.model import MAIN, SPARE, Memory, Sample
from swellchart.market_cap.store import MarketCapStore, MemoryMarketCapStore

# A Sunday, so that the samples straddle the start of a week.
SUNDAY = datetime(2027, 1, 17, 23, 50, tzinfo=UTC)
MONDAY = datetime(2027, 1, 18, tzinfo=UTC)
MINUTE = timedelta(minutes=1)


def sample(ts: datetime, total: float, btc: float = 55.6) -> Sample:
    return Sample(ts, total, btc, 10.9)


def save(store: MarketCapStore, *samples: Sample) -> None:
    store.save(MAIN, samples[-1].ts, samples, Memory())


def every_period_holds_its_last_value_and_range(store: MarketCapStore) -> None:
    save(
        store,
        sample(SUNDAY, 1.80e12),
        sample(SUNDAY + 5 * MINUTE, 1.90e12, 56),
        sample(MONDAY, 1.70e12, 57),
        sample(MONDAY + 5 * MINUTE, 1.75e12, 58),
    )
    for tf, first in (
        (Timeframe.M15, MONDAY - 15 * MINUTE),
        (Timeframe.H1, MONDAY - 60 * MINUTE),
        (Timeframe.H4, MONDAY - timedelta(hours=4)),
        (Timeframe.D1, MONDAY - timedelta(days=1)),
        (Timeframe.W1, MONDAY - timedelta(days=7)),
    ):
        before, after = store.periods(MAIN, tf, start=None, end=None, limit=10)
        assert (before.ts, after.ts) == (first, MONDAY), tf
        assert (before.total_usd, before.low_usd, before.high_usd, before.samples) == (
            1.90e12,
            1.80e12,
            1.90e12,
            2,
        )
        assert before.btc_percent == 56
        assert (after.total_usd, after.low_usd, after.high_usd) == (1.75e12, 1.70e12, 1.75e12)


def empty_periods_are_left_out_and_the_range_is_of_period_starts(store: MarketCapStore) -> None:
    day = timedelta(days=1)
    save(store, sample(MONDAY, 1.0e12), sample(MONDAY + 3 * day, 1.2e12))

    def starts(start: datetime | None, end: datetime | None, limit: int = 10) -> list[datetime]:
        found = store.periods(MAIN, Timeframe.D1, start=start, end=end, limit=limit)
        return [p.ts for p in found]

    assert starts(None, None) == [MONDAY, MONDAY + 3 * day]
    assert starts(None, None, limit=1) == [MONDAY + 3 * day]
    assert starts(MONDAY, MONDAY + 3 * day) == [MONDAY]
    assert starts(MONDAY + MINUTE, None) == [MONDAY + 3 * day]
    assert starts(None, MONDAY + 3 * day + MINUTE) == [MONDAY, MONDAY + 3 * day]


def the_state_and_what_is_held_are_kept(store: MarketCapStore) -> None:
    assert store.state(MAIN) is None
    assert store.last(MAIN) is None
    assert store.first_ts(MAIN) is None
    held = sample(MONDAY + MINUTE, 2.2000000000000016e12, 55.60000000000001)
    memory = Memory((held,), held.total_usd, held.ts)
    store.save(MAIN, MONDAY, [sample(MONDAY, 1.8000000000000002e12)], memory)
    store.save_failure(MAIN, MONDAY + 5 * MINUTE, MarketCapError.UNREACHABLE)
    state = store.state(MAIN)
    assert state is not None
    assert (state.tried_at, state.read_at) == (MONDAY + 5 * MINUTE, MONDAY)
    assert state.error is MarketCapError.UNREACHABLE
    assert state.memory == memory
    stored = store.last(MAIN)
    assert stored == sample(MONDAY, 1.8000000000000002e12)
    assert store.first_ts(MAIN) == MONDAY


def a_window_widens_over_holes_in_the_line(store: MarketCapStore) -> None:
    year = timedelta(days=365)
    save(store, sample(MONDAY - year, 1.0e12), sample(MONDAY - 30 * timedelta(days=1), 1.1e12))
    save(store, sample(MONDAY, 1.2e12))
    found = store.periods(MAIN, Timeframe.M15, start=None, end=None, limit=3)
    assert [p.total_usd for p in found] == [1.0e12, 1.1e12, 1.2e12]
    found = store.periods(MAIN, Timeframe.M15, start=None, end=MONDAY, limit=1)
    assert [p.total_usd for p in found] == [1.1e12]


def adding_keeps_what_is_there_and_counts_the_new(store: MarketCapStore) -> None:
    old = Sample(datetime(2017, 8, 17, tzinfo=UTC), 1.4e11, 50.6794, None)
    assert store.add(MAIN, [old, sample(MONDAY, 1.8e12)]) == 2
    assert store.add(MAIN, [sample(MONDAY, 9.9e12), sample(MONDAY + 5 * MINUTE, 1.9e12)]) == 1
    assert store.add(MAIN, []) == 0
    assert store.state(MAIN) is None
    assert store.samples(MAIN, old.ts, MONDAY) == [old, sample(MONDAY, 1.8e12)]
    assert store.before(MAIN, MONDAY) == old
    assert store.before(MAIN, old.ts) is None
    assert store.count(MAIN, old.ts, MONDAY) == 1
    assert store.per_year(MAIN) == [(2017, 1), (2027, 2)]
    [first, _] = store.periods(MAIN, Timeframe.W1, start=None, end=None, limit=5)
    assert first.eth_percent is None
    assert store.periods(SPARE, Timeframe.W1, start=None, end=None, limit=5) == []


def a_saved_sample_replaces_and_an_added_one_does_not(store: MarketCapStore) -> None:
    store.save(MAIN, MONDAY, [sample(MONDAY, 1.8e12)], Memory())
    assert store.add(MAIN, [sample(MONDAY, 1.9e12)]) == 0
    assert store.last(MAIN) == sample(MONDAY, 1.8e12)
    revised = Sample(MONDAY, 1.9e12, None, None)
    store.save(MAIN, MONDAY, [revised], Memory())
    assert store.last(MAIN) == revised
    [period] = store.periods(MAIN, Timeframe.H1, start=None, end=None, limit=5)
    assert (period.btc_percent, period.eth_percent) == (None, None)


def a_source_never_read_says_why(store: MarketCapStore) -> None:
    store.save_failure(MAIN, MONDAY, MarketCapError.REFUSED)
    state = store.state(MAIN)
    assert state is not None
    assert (state.read_at, state.error) == (None, MarketCapError.REFUSED)


def samples_left_out_are_as_if_not_stored(store: MarketCapStore) -> None:
    save(store, sample(MONDAY, 1.8e12), sample(MONDAY + 5 * MINUTE, 1.0e12))
    store.add(MAIN, [sample(MONDAY + timedelta(days=1), 2.0e12)])
    [first, _] = store.periods(MAIN, Timeframe.D1, start=None, end=None, limit=5)
    assert (first.low_usd, first.samples) == (1.0e12, 2)
    assert first.last_ts == MONDAY + 5 * MINUTE
    bad = {MONDAY + 5 * MINUTE, MONDAY + timedelta(days=1)}
    [only] = store.periods(MAIN, Timeframe.D1, start=None, end=None, limit=5, without=bad)
    assert (only.total_usd, only.low_usd, only.samples) == (1.8e12, 1.8e12, 1)


def what_judging_reads_is_enough_to_judge(store: MarketCapStore) -> None:
    """Three days of invented samples with a fault of the source in the second."""
    five = 5 * MINUTE
    bad = range(400, 412)
    every = [
        # The faulty ones: a smaller total with Bitcoin's and ether's own parts unmoved.
        Sample(MONDAY + n * five, 1.6e12, 68.75, 13.625)
        if n in bad
        else Sample(MONDAY + n * five, 2.0e12, 55.0, 10.9)
        for n in range(3 * 288)
    ]
    save(store, *every)
    expected = [every[n].ts for n in bad]
    near = timedelta(hours=2)
    for low in (None, every[380].ts):
        read = store.around_moves(MAIN, low, spread=0.05, near=near)
        assert [s.ts for s in read] == sorted({s.ts for s in read})
        assert [ts for ts in faulty(read) if low is None or ts >= low] == expected


CHECKS: tuple[Callable[[MarketCapStore], None], ...] = (
    samples_left_out_are_as_if_not_stored,
    what_judging_reads_is_enough_to_judge,
    every_period_holds_its_last_value_and_range,
    empty_periods_are_left_out_and_the_range_is_of_period_starts,
    the_state_and_what_is_held_are_kept,
    a_window_widens_over_holes_in_the_line,
    adding_keeps_what_is_there_and_counts_the_new,
    a_saved_sample_replaces_and_an_added_one_does_not,
    a_source_never_read_says_why,
)


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_memory_store(check: Callable[[MarketCapStore], None]) -> None:
    check(MemoryMarketCapStore())
