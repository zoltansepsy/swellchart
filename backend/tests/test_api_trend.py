"""/trend-filter and /trend-filter/history."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.api.gaps import get_now
from swellchart.data.store import get_market_reader
from swellchart.trend.store import MemoryTrendStore, get_trend_store
from tests.conftest import Headers
from tests.data_fakes import BINANCE, BITSTAMP, MemoryCandleStore
from tests.trend_fakes import day

DAYS = [day(1, 0.0), day(2, 0.62, volatility=0.48), day(3, 0.62, volatility=0.5)]
KNOWN_AT = DAYS[-1].known_at


@pytest.fixture
def now() -> list[datetime]:
    return [KNOWN_AT + timedelta(hours=1)]


@pytest.fixture
def store(client: TestClient, now: list[datetime]) -> MemoryTrendStore:
    trend = MemoryTrendStore()
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_trend_store] = lambda: trend
    app.dependency_overrides[get_market_reader] = lambda: MemoryCandleStore()
    app.dependency_overrides[get_now] = lambda: now[0]
    return trend


def test_both_routes_need_sign_in(client: TestClient, store: MemoryTrendStore) -> None:
    for path in ("/trend-filter", "/trend-filter/history"):
        assert client.get(path).status_code == 401


def test_the_current_state(client: TestClient, trader: Headers, store: MemoryTrendStore) -> None:
    store.days[BITSTAMP.id] = list(DAYS)
    assert client.get("/trend-filter", headers=trader).json() == {
        "instrument": "BTCUSD@bitstamp-spot",
        "look_back_days": [20, 40, 80, 160],
        "volatility_days": 30,
        "target_volatility": 0.3,
        "change_band": 0.05,
        "needed_candles": 161,
        "state": {
            "day": "2024-01-04",
            "known_at": "2024-01-05T00:00:00Z",
            "close": 100.0,
            "score": 1.0,
            "votes_up": 4,
            "volatility": 0.5,
            "size_limit": 0.62,
        },
        "stale": False,
    }


def test_without_a_history_there_is_no_state(
    client: TestClient, trader: Headers, store: MemoryTrendStore
) -> None:
    body = client.get("/trend-filter", headers=trader).json()
    assert (body["state"], body["stale"]) == (None, False)
    history = client.get("/trend-filter/history", headers=trader).json()
    assert history == {"instrument": "BTCUSD@bitstamp-spot", "through": None, "runs": []}


def test_an_unknown_instrument_is_an_empty_answer_not_404(
    client: TestClient, trader: Headers, store: MemoryTrendStore
) -> None:
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_market_reader] = lambda: MemoryCandleStore([BINANCE])
    assert client.get("/trend-filter", headers=trader).json()["state"] is None
    assert client.get("/trend-filter/history", headers=trader).json()["runs"] == []


@pytest.mark.parametrize(("after", "stale"), [(-1, False), (0, True)])
def test_it_is_stale_two_hours_after_the_next_day_was_due(
    client: TestClient,
    trader: Headers,
    store: MemoryTrendStore,
    now: list[datetime],
    after: int,
    stale: bool,
) -> None:
    store.days[BITSTAMP.id] = list(DAYS)
    now[0] = KNOWN_AT + timedelta(days=1, hours=2, seconds=after)
    assert client.get("/trend-filter", headers=trader).json()["stale"] is stale


def test_history_is_oldest_first(
    client: TestClient, trader: Headers, store: MemoryTrendStore
) -> None:
    store.days[BITSTAMP.id] = list(DAYS)
    assert client.get("/trend-filter/history", headers=trader).json() == {
        "instrument": "BTCUSD@bitstamp-spot",
        "through": "2024-01-05T00:00:00Z",
        "runs": [
            {"known_from": "2024-01-03T00:00:00Z", "score": 0.0, "size_limit": 0.0},
            {"known_from": "2024-01-04T00:00:00Z", "score": 1.0, "size_limit": 0.62},
        ],
    }
