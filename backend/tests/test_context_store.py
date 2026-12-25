"""The market readings' store. The same cases run on Postgres in `test_context_store_pg.py`."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from swellchart.domain import ContextSourceError
from swellchart.market_context.model import (
    VOLATILITY,
    Point,
    SeriesState,
    ratio_series,
)
from swellchart.market_context.store import MarketStore, MemoryMarketStore

# Far from any real date, so that a Postgres database with readings in it is not in the way.
NOW = datetime(2131, 12, 21, 15, 0, tzinfo=UTC)
EVER = datetime(2130, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)
BINANCE, BYBIT = ratio_series("binance"), ratio_series("bybit")


def points_are_kept_and_replaced(store: MarketStore) -> None:
    assert store.latest(BINANCE, NOW) is None
    assert store.state(BINANCE) is None
    store.save(BINANCE, [Point(NOW, 1.5), Point(NOW - HOUR, 1.0000000000000002)], NOW)
    store.save(BINANCE, [Point(NOW, 1.6), Point(NOW + HOUR, 1.7), Point(NOW + HOUR, 1.8)], NOW)
    assert store.points(BINANCE, EVER) == [
        Point(NOW - HOUR, 1.0000000000000002),
        Point(NOW, 1.6),
        Point(NOW + HOUR, 1.8),
    ]
    assert store.points(BINANCE, NOW) == [Point(NOW, 1.6), Point(NOW + HOUR, 1.8)]
    assert store.latest(BINANCE, NOW + HOUR) == Point(NOW + HOUR, 1.8)
    assert store.latest(BINANCE, NOW) == Point(NOW, 1.6)
    assert store.latest(BINANCE, EVER) is None
    assert store.state(BINANCE) == SeriesState(NOW, NOW, None)


def two_sources_stay_apart(store: MarketStore) -> None:
    store.save(BINANCE, [Point(NOW, 1.4)], NOW)
    store.save(BYBIT, [Point(NOW, 1.8)], NOW)
    store.save(VOLATILITY, [Point(NOW, 46.0)], NOW)
    assert store.points(BINANCE, EVER) == [Point(NOW, 1.4)]
    assert store.points(BYBIT, EVER) == [Point(NOW, 1.8)]
    assert store.points(VOLATILITY, EVER) == [Point(NOW, 46.0)]


def a_failure_keeps_the_values_and_a_read_clears_it(store: MarketStore) -> None:
    store.save_failure(BINANCE, ContextSourceError.REFUSED, NOW)
    assert store.state(BINANCE) == SeriesState(NOW, None, ContextSourceError.REFUSED)
    store.save(BINANCE, [Point(NOW, 1.4)], NOW + HOUR)
    store.save_failure(BINANCE, ContextSourceError.UNREACHABLE, NOW + 2 * HOUR)
    assert store.state(BINANCE) == SeriesState(
        NOW + 2 * HOUR, NOW + HOUR, ContextSourceError.UNREACHABLE
    )
    assert store.points(BINANCE, EVER) == [Point(NOW, 1.4)]
    store.save(BINANCE, [], NOW + 3 * HOUR)
    assert store.state(BINANCE) == SeriesState(NOW + 3 * HOUR, NOW + 3 * HOUR, None)


def a_value_read_again_keeps_when_it_was_first_stored(store: MarketStore) -> None:
    store.save(BINANCE, [Point(NOW - HOUR, 1.0000000000000002), Point(NOW, 1.5)], NOW)
    again = [Point(NOW - HOUR, 1.0000000000000002), Point(NOW, 1.6), Point(NOW + HOUR, 1.7)]
    store.save(BINANCE, again, NOW + HOUR)
    assert store.fetched_at(BINANCE, NOW - HOUR) == NOW
    assert store.fetched_at(BINANCE, NOW) == NOW + HOUR  # a changed value
    assert store.fetched_at(BINANCE, NOW + HOUR) == NOW + HOUR
    assert store.fetched_at(BINANCE, NOW + 2 * HOUR) is None
    assert store.fetched_at(BYBIT, NOW) is None
    assert store.points(BINANCE, EVER) == again
    assert store.state(BINANCE) == SeriesState(NOW + HOUR, NOW + HOUR, None)


CHECKS = [
    points_are_kept_and_replaced,
    two_sources_stay_apart,
    a_failure_keeps_the_values_and_a_read_clears_it,
    a_value_read_again_keeps_when_it_was_first_stored,
]


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_memory_store(check: Callable[[MarketStore], None]) -> None:
    check(MemoryMarketStore())
