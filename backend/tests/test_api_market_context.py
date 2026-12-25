"""GET /market-context."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.api.gaps import get_now
from swellchart.domain import ContextSourceError
from swellchart.market_context.model import VOLATILITY, Point, ratio_series
from swellchart.market_context.store import MemoryMarketStore, get_market_store
from tests.conftest import Headers, MemoryAnalysisSettingsStore

NOW = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
BINANCE, BYBIT = ratio_series("binance"), ratio_series("bybit")


@pytest.fixture
def market(client: TestClient) -> MemoryMarketStore:
    store = MemoryMarketStore()
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_market_store] = lambda: store
    app.dependency_overrides[get_now] = lambda: NOW
    return store


def hourly(value: float, last: float, hours: int = 720) -> list[Point]:
    points = [Point(NOW - i * HOUR, value) for i in range(1, hours)]
    return [*points, Point(NOW, last)]


def test_it_needs_sign_in(client: TestClient, market: MemoryMarketStore) -> None:
    assert client.get("/market-context").status_code == 401


def test_nothing_stored(client: TestClient, market: MemoryMarketStore, trader: Headers) -> None:
    body = client.get("/market-context", headers=trader).json()
    nothing: dict[str, object] = {
        "value": None,
        "at": None,
        "reading": None,
        "missing": "never_read",
        "error": None,
        "mean": None,
        "history": [],
    }
    assert body == {
        "as_of": "2026-12-21T15:00:00Z",
        "crowd": {"source": "binance", "long_share": None, **nothing},
        "volatility": nothing,
    }


def test_the_readings(client: TestClient, market: MemoryMarketStore, trader: Headers) -> None:
    market.save(BINANCE, hourly(1.0, 1.5), NOW)
    market.save(BYBIT, hourly(9.0, 9.0), NOW)
    market.save(VOLATILITY, hourly(50.0, 40.0), NOW)
    body = client.get("/market-context", headers=trader).json()
    crowd, volatility = body["crowd"], body["volatility"]
    assert (crowd["value"], crowd["long_share"], crowd["reading"]) == (1.5, 0.6, "crowded_long")
    assert crowd["at"] == "2026-12-21T15:00:00Z"
    assert crowd["history"][-1] == {"ts": "2026-12-21T15:00:00Z", "value": 1.5}
    assert len(crowd["history"]) <= 181
    assert max(p["value"] for p in crowd["history"]) == 1.5  # none of Bybit's
    assert (volatility["value"], volatility["reading"]) == (40.0, "calm")


def test_the_chosen_source_and_a_refusal(
    client: TestClient,
    market: MemoryMarketStore,
    analysis_store: MemoryAnalysisSettingsStore,
    trader: Headers,
) -> None:
    market.save(BINANCE, hourly(1.0, 1.0), NOW)
    market.save_failure(BYBIT, ContextSourceError.REFUSED, NOW)
    analysis_store.overrides = {"context": {"ratio_source": "bybit"}}
    crowd = client.get("/market-context", headers=trader).json()["crowd"]
    assert (crowd["source"], crowd["value"], crowd["error"]) == ("bybit", None, "refused")


def test_a_value_long_old_is_shown_with_its_history(
    client: TestClient, market: MemoryMarketStore, trader: Headers
) -> None:
    then = NOW - timedelta(days=40)
    market.save(VOLATILITY, [Point(then - HOUR, 45.0), Point(then, 46.0)], then)
    volatility = client.get("/market-context", headers=trader).json()["volatility"]
    assert (volatility["value"], volatility["missing"], volatility["reading"]) == (
        46.0,
        "old",
        None,
    )
    assert len(volatility["history"]) >= 1


def test_a_row_stamped_ahead_is_not_read(
    client: TestClient, market: MemoryMarketStore, trader: Headers
) -> None:
    market.save(BINANCE, [*hourly(1.0, 1.0), Point(NOW + timedelta(days=3), 9.0)], NOW)
    crowd = client.get("/market-context", headers=trader).json()["crowd"]
    assert (crowd["value"], crowd["at"]) == (1.0, "2026-12-21T15:00:00Z")
    assert max(p["value"] for p in crowd["history"]) == 1.0
