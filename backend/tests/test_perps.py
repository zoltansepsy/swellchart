from __future__ import annotations

import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.api.sizing import get_perp_facts
from swellchart.data.exchanges import FeedError, FundingRate, PerpQuote, source_for
from swellchart.data.perps import (
    FUNDING_PAGE,
    PerpFacts,
    PerpSync,
    StoredQuote,
    live_funding_rate,
    live_perp_spec,
)
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP, RiskTier
from tests.conftest import Headers
from tests.crypto_fakes import FakeExchange, MemoryPerpStore, bybit_tiers, funding_series, quote
from tests.data_fakes import BYBIT, flat_bars

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
SOURCE = source_for(BYBIT.key)


def sync(ex: FakeExchange, store: MemoryPerpStore) -> PerpSync:
    return PerpSync(ex, store, SOURCE, BYBIT, BYBIT_BTCUSDT_PERP)


def empty_exchange(**kwargs: Any) -> FakeExchange:
    return FakeExchange(flat_bars(NOW, 1), **kwargs)


def test_quote_is_stored_with_fetched_at() -> None:
    store = MemoryPerpStore()
    q = quote()
    sync(empty_exchange(quote=q), store).quote(NOW)
    assert store.quotes[BYBIT.id] == StoredQuote(q, NOW)


def test_live_funding_is_one_request() -> None:
    rates = funding_series(NOW - timedelta(days=100), 300)
    ex = empty_exchange(funding=rates)
    store = MemoryPerpStore()
    assert sync(ex, store).funding(NOW) == FUNDING_PAGE
    assert ex.funding_requests == [(NOW, FUNDING_PAGE)]
    assert len(store.funding[BYBIT.id]) == FUNDING_PAGE


def test_funding_backfill_walks_back_and_is_idempotent() -> None:
    since = NOW - timedelta(days=233)
    rates = funding_series(since - timedelta(days=5), 700 + 15)  # a few before `since`
    ex = empty_exchange(funding=rates)
    store = MemoryPerpStore()
    wanted = [r for r in rates if r.ts >= since]
    assert sync(ex, store).funding(NOW, since=since) == len(wanted)
    untils = [u for u, _ in ex.funding_requests]
    assert untils == sorted(untils, reverse=True)
    assert len(set(untils)) == len(untils)
    assert sorted(store.funding[BYBIT.id]) == [r.ts for r in wanted]
    sync(ex, store).funding(NOW, since=since)
    assert len(store.funding[BYBIT.id]) == len(wanted)


def test_funding_without_progress_raises() -> None:
    class Stuck(FakeExchange):
        def fetch_funding_history(self, symbol: str, until: datetime, limit: int):  # type: ignore[no-untyped-def]
            return [FundingRate(until + timedelta(hours=1), 0.0001)]

    with pytest.raises(FeedError, match="no progress"):
        sync(Stuck(flat_bars(NOW, 1)), MemoryPerpStore()).funding(
            NOW, since=NOW - timedelta(days=9)
        )


def test_tiers_store_then_unchanged_then_invalid(caplog: pytest.LogCaptureFixture) -> None:
    store = MemoryPerpStore()
    ex = empty_exchange(tiers=bybit_tiers())
    s = sync(ex, store)
    assert s.tiers(NOW) is True
    assert store.tiers[BYBIT.id] == tuple(bybit_tiers())
    later = NOW + timedelta(days=1)
    assert s.tiers(later) is False
    assert store.tiers_fetched[BYBIT.id] == later
    bad = bybit_tiers()
    bad[2] = replace(bad[2], maintenance_margin_rate=0.0001)
    ex.tiers = bad
    with caplog.at_level(logging.ERROR):
        assert s.tiers(later) is False
    assert store.tiers[BYBIT.id] == tuple(bybit_tiers())
    assert "Not storing" in caplog.text


def test_live_perp_spec() -> None:
    assert live_perp_spec(BYBIT_BTCUSDT_PERP, PerpFacts((), None)) is BYBIT_BTCUSDT_PERP
    tiers = (RiskTier(1, 100_000, 0.01, 0.02, 50, 0), RiskTier(2, 2_000_000, 0.02, 0.04, 25, 0))
    stored = StoredQuote(quote(funding_interval_hours=4.0), NOW)
    spec = live_perp_spec(BYBIT_BTCUSDT_PERP, PerpFacts(tiers, stored))
    assert spec.risk_tiers == tiers
    assert spec.funding_interval_hours == 4.0
    falling = (tiers[0], replace(tiers[1], maintenance_margin_rate=0.001))
    assert live_perp_spec(BYBIT_BTCUSDT_PERP, PerpFacts(falling, None)) is BYBIT_BTCUSDT_PERP


def test_live_funding_rate_age() -> None:
    def facts(age: int) -> PerpFacts:
        return PerpFacts(
            (),
            StoredQuote(
                PerpQuote(1.0, None, 0.0003, None, 8.0, None), NOW - timedelta(minutes=age)
            ),
        )

    assert live_funding_rate(facts(14), now=NOW) == 0.0003
    assert live_funding_rate(facts(16), now=NOW) is None
    assert live_funding_rate(PerpFacts((), None), now=NOW) is None


# /sizing reads the stored facts ------------------------------------------------------------

LONG: dict[str, Any] = {"side": "long", "entry": 100_000, "stop": 98_000, "equity_usd": 10_000}
TIERS = (RiskTier(1, 100_000, 0.01, 0.02, 50, 0), RiskTier(2, 2_000_000, 0.02, 0.04, 25, 0))


def _facts(client: TestClient, facts: PerpFacts) -> None:
    cast(FastAPI, client.app).dependency_overrides[get_perp_facts] = lambda: facts


def _fresh(rate: float, age: timedelta = timedelta(minutes=1)) -> StoredQuote:
    return StoredQuote(PerpQuote(1.0, None, rate, None, 8.0, None), datetime.now(UTC) - age)


def test_sizing_uses_stored_tiers(client: TestClient, trader: Headers) -> None:
    _facts(client, PerpFacts(TIERS, None))
    body = client.post("/sizing", headers=trader, json={**LONG, "funding_rate": 0.0001}).json()
    assert body["maintenance_margin_rate"] == 0.01
    assert body["risk_tier"] == 1


def test_sizing_uses_fresh_stored_funding(client: TestClient, trader: Headers) -> None:
    _facts(client, PerpFacts((), _fresh(0.0002)))
    body = client.post("/sizing", headers=trader, json=LONG).json()
    assert body["funding_rate"] == 0.0002
    assert "funding_rate_assumed" not in [w["code"] for w in body["warnings"]]


def test_sizing_body_funding_wins(client: TestClient, trader: Headers) -> None:
    _facts(client, PerpFacts((), _fresh(0.0002)))
    body = client.post("/sizing", headers=trader, json={**LONG, "funding_rate": 0.0003}).json()
    assert body["funding_rate"] == 0.0003


def test_sizing_stale_quote_assumes_the_baseline(client: TestClient, trader: Headers) -> None:
    _facts(client, PerpFacts((), _fresh(0.0002, timedelta(minutes=30))))
    body = client.post("/sizing", headers=trader, json=LONG).json()
    assert body["funding_rate"] == 0.0001
    assert [w["code"] for w in body["warnings"]] == ["funding_rate_assumed"]
