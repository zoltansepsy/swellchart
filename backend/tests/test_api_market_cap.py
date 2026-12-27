"""GET /market-cap."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.errors import UndefinedTable

from swellchart.api.gaps import get_now
from swellchart.api.market_cap import get_left_out
from swellchart.domain import MarketCapSource
from swellchart.market_cap.left_out import LeftOut
from swellchart.market_cap.model import MAIN, SPARE, Memory, Sample, SourceState
from swellchart.market_cap.store import MemoryMarketCapStore, get_market_cap_store
from tests.conftest import Headers, MemoryAnalysisSettingsStore

NOW = datetime(2027, 1, 13, 12, 2, tzinfo=UTC)
AT = datetime(2027, 1, 13, 12, 0, tzinfo=UTC)


@pytest.fixture
def app(client: TestClient) -> FastAPI:
    assert isinstance(client.app, FastAPI)
    return client.app


@pytest.fixture
def store(app: FastAPI) -> MemoryMarketCapStore:
    store = MemoryMarketCapStore()
    app.dependency_overrides[get_market_cap_store] = lambda: store
    app.dependency_overrides[get_now] = lambda: NOW
    # A memory of its own for each test, judging at once instead of on a thread.
    left_out = LeftOut(run=lambda work: work())
    app.dependency_overrides[get_left_out] = lambda: left_out
    return store


def fill(store: MemoryMarketCapStore) -> None:
    samples = [
        Sample(AT - timedelta(hours=3) + timedelta(minutes=5 * n), 1.8e12 + n, 55.6, 10.9)
        for n in range(37)
    ]
    store.save(MAIN, AT, samples, Memory(seen_total=samples[-1].total_usd, changed_at=AT))


def test_members_only(client: TestClient, store: MemoryMarketCapStore) -> None:
    assert client.get("/market-cap?tf=1h").status_code == 401


def test_the_line_with_its_source_and_state(
    client: TestClient, trader: Headers, store: MemoryMarketCapStore
) -> None:
    fill(store)
    body = client.get("/market-cap?tf=1h&limit=2", headers=trader).json()
    assert (body["source"], body["source_name"]) == ("coinmarketcap", "CoinMarketCap")
    assert body["source_url"] == "https://coinmarketcap.com"
    assert (body["state"], body["reason"], body["not_updating_since"]) == ("ok", None, None)
    assert body["collected_since"] == "2027-01-13T09:00:00Z"
    assert body["read_at"] == "2027-01-13T12:00:00Z"
    assert body["has_more"] is True
    assert [p["ts"] for p in body["periods"]] == ["2027-01-13T11:00:00Z", "2027-01-13T12:00:00Z"]
    assert body["periods"][0] == {
        "ts": "2027-01-13T11:00:00Z",
        "total_usd": 1.8e12 + 35,
        "low_usd": 1.8e12 + 24,
        "high_usd": 1.8e12 + 35,
        "samples": 12,
        "btc_percent": 55.6,
        "eth_percent": 10.9,
        "last_ts": "2027-01-13T11:55:00Z",
    }
    older = client.get("/market-cap?tf=1h&end=2027-01-13T11:00:00Z", headers=trader).json()
    assert [p["samples"] for p in older["periods"]] == [12, 12]
    assert older["has_more"] is False


def test_the_spare_source_is_a_series_of_its_own(
    client: TestClient, trader: Headers, store: MemoryMarketCapStore
) -> None:
    fill(store)
    store.add(SPARE, [Sample(AT, 1.7e12, 55.0, None)])
    body = client.get("/market-cap?tf=1d&source=coinlore", headers=trader).json()
    assert (body["source"], body["source_name"]) == ("coinlore", "CoinLore")
    [period] = body["periods"]
    assert (period["total_usd"], period["samples"], period["eth_percent"]) == (1.7e12, 1, None)
    [main] = client.get("/market-cap?tf=1d", headers=trader).json()["periods"]
    assert main["samples"] == 37


def test_before_the_first_sample(
    client: TestClient, trader: Headers, store: MemoryMarketCapStore
) -> None:
    body = client.get("/market-cap?tf=1d", headers=trader).json()
    assert (body["state"], body["periods"], body["collected_since"]) == ("waiting", [], None)


def test_switched_off_the_samples_stay(
    client: TestClient,
    trader: Headers,
    store: MemoryMarketCapStore,
    analysis_store: MemoryAnalysisSettingsStore,
) -> None:
    fill(store)
    analysis_store.overrides = {"context": {"market_cap_enabled": False}}
    body = client.get("/market-cap?tf=4h", headers=trader).json()
    assert (body["state"], body["not_updating_since"]) == ("off", "2027-01-13T12:00:00Z")
    assert body["periods"]


def test_before_the_migration(app: FastAPI, client: TestClient, trader: Headers) -> None:
    class NoTables(MemoryMarketCapStore):
        def state(self, source: MarketCapSource) -> SourceState | None:
            raise UndefinedTable("relation does not exist")

    app.dependency_overrides[get_market_cap_store] = NoTables
    body = client.get("/market-cap?tf=1h", headers=trader).json()
    assert (body["state"], body["periods"]) == ("unavailable", [])


def test_faulty_samples_are_left_out_of_old_and_new(
    app: FastAPI, client: TestClient, trader: Headers, store: MemoryMarketCapStore
) -> None:
    def at(n: int, bad: bool = False) -> Sample:
        total, btc, eth = (1.6e12, 68.75, 13.625) if bad else (2.0e12, 55.0, 10.9)
        return Sample(AT - timedelta(hours=12) + timedelta(minutes=5 * n), total, btc, eth)

    def lows() -> list[float]:
        body = client.get("/market-cap?tf=1h", headers=trader).json()
        return [p["low_usd"] for p in body["periods"]]

    store.save(MAIN, AT, [at(n, bad=20 <= n < 26) for n in range(100)], Memory())
    assert set(lows()) == {2.0e12}
    # Judged once: the next answer adds what has come since, and keeps what was found before.
    store.add(MAIN, [at(n, bad=110 <= n < 114) for n in range(100, 145)])
    assert set(lows()) == {2.0e12}
    body = client.get("/market-cap?tf=1h", headers=trader).json()
    assert body["shown_until"] is None
    # The samples stay stored.
    assert min(s.total_usd for s in store.samples(MAIN, at(0).ts, AT)) == 1.6e12


def test_the_newest_left_out_is_said(
    client: TestClient, trader: Headers, store: MemoryMarketCapStore
) -> None:
    good = [Sample(AT - timedelta(minutes=5 * n), 2.0e12, 55.0, 10.9) for n in range(3, 40)]
    bad = [Sample(AT - timedelta(minutes=5 * n), 1.6e12, 68.75, 13.625) for n in range(3)]
    store.save(MAIN, AT, sorted(good + bad), Memory(seen_total=1.6e12, changed_at=AT))
    body = client.get("/market-cap?tf=1d", headers=trader).json()
    assert (body["state"], body["shown_until"]) == ("newest_left_out", "2027-01-13T11:45:00Z")
    assert body["periods"][-1]["last_ts"] == "2027-01-13T11:45:00Z"


def test_a_judging_that_fails_keeps_the_last_result() -> None:
    store = MemoryMarketCapStore()
    store.add(
        MAIN,
        [
            Sample(AT + timedelta(minutes=5 * n), *values, 13.625 if values[0] < 2e12 else 10.9)
            for n in range(100)
            for values in [(1.6e12, 68.75) if 20 <= n < 26 else (2.0e12, 55.0)]
        ],
    )
    left_out = LeftOut(run=lambda work: work())
    now = AT + timedelta(days=1)
    before = left_out.times(store, MAIN, now)
    assert len(before) == 6
    works = store.around_moves

    def fails(source, low, **kw):  # type: ignore[no-untyped-def]
        if low is None:
            raise RuntimeError("timeout")
        return works(source, low, **kw)

    store.around_moves = fails  # type: ignore[method-assign]
    assert left_out.times(store, MAIN, now + timedelta(days=2)) == before


def test_nothing_is_left_out_before_the_first_judging_is_done() -> None:
    store = MemoryMarketCapStore()
    store.add(MAIN, [Sample(AT, 2.0e12, 55.0, 10.9)])
    waiting: list[object] = []
    left_out = LeftOut(run=waiting.append)
    assert left_out.times(store, MAIN, NOW) == frozenset()
    assert left_out.times(store, MAIN, NOW) == frozenset()
    assert len(waiting) == 1  # one judging at a time


@pytest.mark.parametrize(
    "query",
    [
        "",
        "?tf=1m",
        "?tf=1h&source=both",
        "?tf=1h&limit=0",
        "?tf=1h&limit=5001",
        "?tf=1h&start=2027-01-13T12:00:00",
        "?tf=1h&start=2027-01-13T12:00:00Z&end=2027-01-13T12:00:00Z",
    ],
)
def test_bad_queries(
    client: TestClient, trader: Headers, store: MemoryMarketCapStore, query: str
) -> None:
    assert client.get(f"/market-cap{query}", headers=trader).status_code == 422
