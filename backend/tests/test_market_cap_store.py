"""The market cap store: cases that run on the memory store here and on Postgres in
`test_market_cap_store_pg.py`."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from swellchart.domain import MarketCapError, Timeframe
from swellchart.market_cap.model import SOURCE, Memory, Sample
from swellchart.market_cap.store import MarketCapStore, MemoryMarketCapStore

# A Sunday, so that the samples straddle the start of a week.
SUNDAY = datetime(2027, 1, 17, 23, 50, tzinfo=UTC)
MONDAY = datetime(2027, 1, 18, tzinfo=UTC)
MINUTE = timedelta(minutes=1)


def sample(ts: datetime, total: float, btc: float = 55.6) -> Sample:
    return Sample(ts, total, btc, 10.9)


def save(store: MarketCapStore, *samples: Sample) -> None:
    store.save(SOURCE, samples[-1].ts, samples, Memory())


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
        before, after = store.periods(SOURCE, tf, start=None, end=None, limit=10)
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
        found = store.periods(SOURCE, Timeframe.D1, start=start, end=end, limit=limit)
        return [p.ts for p in found]

    assert starts(None, None) == [MONDAY, MONDAY + 3 * day]
    assert starts(None, None, limit=1) == [MONDAY + 3 * day]
    assert starts(MONDAY, MONDAY + 3 * day) == [MONDAY]
    assert starts(MONDAY + MINUTE, None) == [MONDAY + 3 * day]
    assert starts(None, MONDAY + 3 * day + MINUTE) == [MONDAY, MONDAY + 3 * day]


def the_state_and_what_is_held_are_kept(store: MarketCapStore) -> None:
    assert store.state(SOURCE) is None
    assert store.last(SOURCE) is None
    assert store.first_ts(SOURCE) is None
    held = sample(MONDAY + MINUTE, 2.2000000000000016e12, 55.60000000000001)
    memory = Memory((held,), held.total_usd, held.ts)
    store.save(SOURCE, MONDAY, [sample(MONDAY, 1.8000000000000002e12)], memory)
    store.save_failure(SOURCE, MONDAY + 5 * MINUTE, MarketCapError.UNREACHABLE)
    state = store.state(SOURCE)
    assert state is not None
    assert (state.tried_at, state.read_at) == (MONDAY + 5 * MINUTE, MONDAY)
    assert state.error is MarketCapError.UNREACHABLE
    assert state.memory == memory
    stored = store.last(SOURCE)
    assert stored == sample(MONDAY, 1.8000000000000002e12)
    assert store.first_ts(SOURCE) == MONDAY


def a_source_never_read_says_why(store: MarketCapStore) -> None:
    store.save_failure(SOURCE, MONDAY, MarketCapError.REFUSED)
    state = store.state(SOURCE)
    assert state is not None
    assert (state.read_at, state.error) == (None, MarketCapError.REFUSED)


CHECKS: tuple[Callable[[MarketCapStore], None], ...] = (
    every_period_holds_its_last_value_and_range,
    empty_periods_are_left_out_and_the_range_is_of_period_starts,
    the_state_and_what_is_held_are_kept,
    a_source_never_read_says_why,
)


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_memory_store(check: Callable[[MarketCapStore], None]) -> None:
    check(MemoryMarketCapStore())
