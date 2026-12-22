from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import cast
from urllib.parse import quote
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.data.store import get_market_reader
from swellchart.db import get_watchlist_store
from tests.conftest import ADMIN_ID, TRADER_ID, Headers, MemoryMemberStore
from tests.data_fakes import BINANCE, BITSTAMP, BYBIT, CME_BTC, CME_ES, MemoryCandleStore


class MemoryWatchlistStore:
    """Like PostgresWatchlistStore: the same watched filter, on the shared instrument list."""

    def __init__(self, market: MemoryCandleStore) -> None:
        self.market = market
        self.rows: set[tuple[UUID, int]] = set()
        self.user_ids: list[UUID] = []

    def _watched(self) -> set[int]:
        return {i.id for i in self.market.instruments() if i.watched}

    def followed(self, user_id: UUID) -> list[int]:
        self.user_ids.append(user_id)
        watched = self._watched()
        return sorted(i for u, i in self.rows if u == user_id and i in watched)

    def set_followed(self, user_id: UUID, instrument_ids: Sequence[int]) -> None:
        self.user_ids.append(user_id)
        watched = self._watched()
        wanted = {i for i in instrument_ids if i in watched}
        self.rows = {
            (u, i) for u, i in self.rows if u != user_id or i not in watched or i in wanted
        } | {(user_id, i) for i in wanted}

    def set_watched(self, instrument_id: int, watched: bool) -> None:
        self.market._instruments = [
            replace(i, watched=watched) if i.id == instrument_id else i
            for i in self.market._instruments
        ]


@pytest.fixture
def market(client: TestClient) -> MemoryCandleStore:
    memory = MemoryCandleStore()
    cast(FastAPI, client.app).dependency_overrides[get_market_reader] = lambda: memory
    return memory


@pytest.fixture
def watchlist(client: TestClient, market: MemoryCandleStore) -> MemoryWatchlistStore:
    memory = MemoryWatchlistStore(market)
    cast(FastAPI, client.app).dependency_overrides[get_watchlist_store] = lambda: memory
    return memory


def follow(client: TestClient, headers: Headers, *keys: str) -> dict[str, list[str]]:
    response = client.put("/watchlist", headers=headers, json={"instruments": list(keys)})
    assert response.status_code == 200, response.text
    return cast(dict[str, list[str]], response.json())


def toggle(client: TestClient, headers: Headers, key: str, watched: bool) -> int:
    return client.put(
        f"/admin/instruments/{quote(key, safe='')}", headers=headers, json={"watched": watched}
    ).status_code


# Sign-in ----------------------------------------------------------------------------------------

ROUTES = [
    ("GET", "/watchlist"),
    ("PUT", "/watchlist"),
    ("GET", "/admin/instruments"),
    ("PUT", "/admin/instruments/x"),
]


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_every_route_needs_sign_in(
    client: TestClient, watchlist: MemoryWatchlistStore, method: str, path: str
) -> None:
    assert client.request(method, path).status_code == 401


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_a_member_who_must_change_their_password_is_refused(
    client: TestClient,
    watchlist: MemoryWatchlistStore,
    members: MemoryMemberStore,
    headers_for: Callable[[UUID], Headers],
    method: str,
    path: str,
) -> None:
    members.members[ADMIN_ID] = replace(members.members[ADMIN_ID], must_change_password=True)
    assert client.request(method, path, headers=headers_for(ADMIN_ID)).status_code == 403


# Followed instruments ---------------------------------------------------------------------------


def test_a_new_member_follows_nothing(
    client: TestClient, trader: Headers, watchlist: MemoryWatchlistStore
) -> None:
    assert client.get("/watchlist", headers=trader).json() == {"instruments": []}


def test_put_replaces_the_set_in_id_order(
    client: TestClient, trader: Headers, watchlist: MemoryWatchlistStore
) -> None:
    assert follow(client, trader, CME_ES.key, BINANCE.key, BINANCE.key) == {
        "instruments": [BINANCE.key, CME_ES.key]
    }
    assert follow(client, trader, CME_BTC.key) == {"instruments": [CME_BTC.key]}
    assert client.get("/watchlist", headers=trader).json() == {"instruments": [CME_BTC.key]}
    assert follow(client, trader) == {"instruments": []}


def test_only_watched_instruments_can_be_followed(
    client: TestClient, trader: Headers, watchlist: MemoryWatchlistStore
) -> None:
    follow(client, trader, BINANCE.key)
    for key in ("NOPE@nowhere", BITSTAMP.key):
        response = client.put("/watchlist", headers=trader, json={"instruments": [BYBIT.key, key]})
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "not_watched"
        assert key in response.json()["detail"]["message"]
    assert client.get("/watchlist", headers=trader).json() == {"instruments": [BINANCE.key]}


@pytest.mark.parametrize("body", [{"instruments": "x"}, {"instruments": [], "more": 1}, {}])
def test_a_malformed_watchlist_body_is_refused(
    client: TestClient, trader: Headers, watchlist: MemoryWatchlistStore, body: object
) -> None:
    assert client.put("/watchlist", headers=trader, json=body).status_code == 422


def test_each_member_follows_their_own_set(
    client: TestClient, admin: Headers, trader: Headers, watchlist: MemoryWatchlistStore
) -> None:
    follow(client, admin, CME_BTC.key)
    assert client.get("/watchlist", headers=trader).json() == {"instruments": []}
    watchlist.user_ids.clear()
    follow(client, trader, CME_ES.key)
    assert set(watchlist.user_ids) == {TRADER_ID}
    assert client.get("/watchlist", headers=admin).json() == {"instruments": [CME_BTC.key]}


def test_unwatching_hides_and_watching_again_restores(
    client: TestClient,
    admin: Headers,
    trader: Headers,
    watchlist: MemoryWatchlistStore,
) -> None:
    follow(client, trader, CME_ES.key, CME_BTC.key)
    assert toggle(client, admin, CME_ES.key, False) == 200
    assert client.get("/watchlist", headers=trader).json() == {"instruments": [CME_BTC.key]}
    assert CME_ES.key not in [i["key"] for i in client.get("/instruments", headers=trader).json()]
    # The hidden row survives a save of the visible set.
    follow(client, trader, BINANCE.key)
    assert toggle(client, admin, CME_ES.key, True) == 200
    assert client.get("/watchlist", headers=trader).json() == {
        "instruments": [BINANCE.key, CME_ES.key]
    }
    assert CME_ES.key in [i["key"] for i in client.get("/instruments", headers=trader).json()]


# Watched instruments (admin) --------------------------------------------------------------------


def test_the_admin_lists_every_instrument_with_what_requires_it(
    client: TestClient, admin: Headers, trader: Headers, watchlist: MemoryWatchlistStore
) -> None:
    rows = client.get("/admin/instruments", headers=admin).json()
    assert [r["key"] for r in rows] == [
        BINANCE.key,
        BYBIT.key,
        BITSTAMP.key,
        CME_BTC.key,
        CME_ES.key,
    ]
    by_key = {r["key"]: r for r in rows}
    assert by_key[BITSTAMP.key]["watched"] is False
    assert by_key[BINANCE.key]["required_by"] == ["data.wave_series_btc"]
    assert by_key[BYBIT.key]["required_by"] == ["data.plan_instrument"]
    assert by_key[CME_ES.key]["required_by"] == []
    assert client.get("/admin/instruments", headers=trader).status_code == 403


def test_the_admin_toggles_an_instrument(
    client: TestClient, admin: Headers, trader: Headers, watchlist: MemoryWatchlistStore
) -> None:
    response = client.put(
        f"/admin/instruments/{quote(CME_ES.key, safe='')}",
        headers=admin,
        json={"watched": False},
    )
    assert response.status_code == 200
    assert response.json()["watched"] is False
    assert toggle(client, admin, CME_ES.key, False) == 200  # idempotent
    assert toggle(client, admin, BITSTAMP.key, True) == 200
    assert toggle(client, admin, "NOPE@nowhere", True) == 404
    assert toggle(client, trader, CME_ES.key, True) == 403
    assert {i["key"] for i in client.get("/instruments", headers=trader).json()} == {
        BINANCE.key,
        BYBIT.key,
        CME_BTC.key,
        BITSTAMP.key,
    }


def test_an_instrument_the_analysis_settings_name_stays_watched(
    client: TestClient, admin: Headers, watchlist: MemoryWatchlistStore
) -> None:
    for key in (BINANCE.key, BYBIT.key):
        assert toggle(client, admin, key, False) == 409
        assert toggle(client, admin, key, True) == 200
    response = client.put(
        f"/admin/instruments/{quote(BYBIT.key, safe='')}", headers=admin, json={"watched": False}
    )
    assert "data.plan_instrument" in response.json()["detail"]
    client.put("/analysis-settings", headers=admin, json={"data": {"plan_instrument": CME_BTC.key}})
    assert toggle(client, admin, BYBIT.key, False) == 200
    assert toggle(client, admin, CME_BTC.key, False) == 409


def test_the_plan_instrument_and_wave_series_must_be_watched(
    client: TestClient, admin: Headers, watchlist: MemoryWatchlistStore
) -> None:
    for name in ("plan_instrument", "wave_series_btc"):
        response = client.put(
            "/analysis-settings", headers=admin, json={"data": {name: BITSTAMP.key}}
        )
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["data", name]
        response = client.put("/analysis-settings", headers=admin, json={"data": {name: "NOPE"}})
        assert response.status_code == 422
    # The history series may be any instrument, and a watched one is accepted.
    ok = client.put(
        "/analysis-settings",
        headers=admin,
        json={"data": {"wave_series_btc_history": BITSTAMP.key, "plan_instrument": CME_BTC.key}},
    )
    assert ok.status_code == 200
    # Unrelated changes are not blocked.
    assert toggle(client, admin, CME_BTC.key, False) == 409  # it is the plan instrument now
    assert (
        client.put(
            "/analysis-settings", headers=admin, json={"waves": {"beam_width": 150}}
        ).status_code
        == 200
    )
