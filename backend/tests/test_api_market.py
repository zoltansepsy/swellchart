from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from typing import cast
from urllib.parse import quote
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.data.health import FeedRow
from swellchart.data.store import get_market_reader
from swellchart.domain import FeedState, Timeframe
from tests.conftest import TRADER_ID, Headers, MemoryMemberStore
from tests.data_fakes import (
    BINANCE,
    BITSTAMP,
    BYBIT,
    CME_BTC,
    CME_ES,
    MemoryCandleStore,
    minute_bars,
)

MIN = timedelta(minutes=1)
T0 = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)


@pytest.fixture
def store(client: TestClient) -> MemoryCandleStore:
    memory = MemoryCandleStore()
    cast(FastAPI, client.app).dependency_overrides[get_market_reader] = lambda: memory
    return memory


def fill(store: MemoryCandleStore, n: int, tf: Timeframe = Timeframe.M1) -> list[datetime]:
    rows = [(100 + i, 101 + i, 99 + i, 100.5 + i, 1.0 + i) for i in range(n)]
    with store.session() as s:
        s.upsert(BINANCE.id, tf, minute_bars(T0, rows, contract="ESH7", tf=tf))
    return [T0 + i * MIN for i in range(n)]


def get(client: TestClient, headers: Headers, **params: object) -> tuple[int, dict[str, object]]:
    params.setdefault("instrument", BINANCE.key)
    params.setdefault("tf", "1m")
    response = client.get("/candles", params=cast(dict[str, str], params), headers=headers)
    return response.status_code, response.json()


def iso(ts: datetime) -> str:
    return ts.isoformat()


# Sign-in ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/instruments", "/candles?instrument=x&tf=1m"])
def test_both_endpoints_need_sign_in(
    client: TestClient, store: MemoryCandleStore, path: str
) -> None:
    assert client.get(path).status_code == 401


def test_a_member_who_must_change_their_password_is_refused(
    client: TestClient,
    store: MemoryCandleStore,
    members: MemoryMemberStore,
    headers_for: Callable[[UUID], Headers],
) -> None:
    members.members[TRADER_ID] = replace(members.members[TRADER_ID], must_change_password=True)
    headers = headers_for(TRADER_ID)
    assert client.get("/instruments", headers=headers).status_code == 403
    assert client.get("/candles?instrument=x&tf=1m", headers=headers).status_code == 403


# /instruments -----------------------------------------------------------------------------------


def test_instruments_lists_only_watched_ones_in_order(
    client: TestClient, store: MemoryCandleStore, trader: Headers
) -> None:
    response = client.get("/instruments", headers=trader)
    assert response.status_code == 200
    assert response.json() == [
        {
            "key": "BTCUSDT@binance-spot",
            "symbol": "BTCUSDT",
            "venue": "binance",
            "kind": "spot",
            "tick_size": 0.01,
            "multiplier": 1.0,
            "feed_status": None,
            "last_bar_close": None,
            "delay_seconds": None,
        },
        {
            "key": "BTCUSDT@bybit-perp",
            "symbol": "BTCUSDT",
            "venue": "bybit",
            "kind": "perp",
            "tick_size": 0.1,
            "multiplier": 1.0,
            "feed_status": None,
            "last_bar_close": None,
            "delay_seconds": None,
        },
        {
            "key": "BTC@cme-continuous",
            "symbol": "BTC",
            "venue": "cme",
            "kind": "continuous",
            "tick_size": 5.0,
            "multiplier": 5.0,
            "feed_status": None,
            "last_bar_close": None,
            "delay_seconds": None,
        },
        {
            "key": "ES@cme-continuous",
            "symbol": "ES",
            "venue": "cme",
            "kind": "continuous",
            "tick_size": 0.25,
            "multiplier": 50.0,
            "feed_status": None,
            "last_bar_close": None,
            "delay_seconds": None,
        },
    ]
    assert BITSTAMP.key not in {i["key"] for i in response.json()}


def test_instruments_carry_the_recorded_feed_state(
    client: TestClient, store: MemoryCandleStore, trader: Headers
) -> None:
    close = T0 + MIN
    store.feeds[BYBIT.id] = FeedRow(BYBIT.id, MIN, close, close, FeedState.STALE, close)
    store.feeds[CME_BTC.id] = FeedRow(
        CME_BTC.id, MIN, close, close, FeedState.LIVE, close, timedelta(hours=8)
    )
    by_key = {i["key"]: i for i in client.get("/instruments", headers=trader).json()}
    assert by_key[BYBIT.key]["feed_status"] == "stale"
    assert datetime.fromisoformat(by_key[BYBIT.key]["last_bar_close"]) == close
    assert by_key[BINANCE.key]["feed_status"] is None
    assert by_key[CME_BTC.key]["delay_seconds"] == 28_800
    assert by_key[BYBIT.key]["delay_seconds"] is None
    assert CME_BTC.key in by_key
    assert CME_ES.key in by_key


# /candles ---------------------------------------------------------------------------------------


def test_candles_come_oldest_first_with_every_field(
    client: TestClient, store: MemoryCandleStore, trader: Headers
) -> None:
    stamps = fill(store, 3)
    status, body = get(client, trader)
    assert status == 200
    assert body["instrument"] == BINANCE.key
    assert body["tf"] == "1m"
    assert body["has_more"] is False
    candles = cast(list[dict[str, object]], body["candles"])
    assert [datetime.fromisoformat(str(c["ts_open"])) for c in candles] == stamps
    assert candles[1] == {
        "ts_open": candles[1]["ts_open"],
        "o": 101.0,
        "h": 102.0,
        "l": 100.0,
        "c": 101.5,
        "v": 2.0,
        "contract_symbol": "ESH7",
        "is_spike": False,
    }


def test_large_candle_pages_are_gzipped(
    client: TestClient, store: MemoryCandleStore, trader: Headers
) -> None:
    fill(store, 300)
    response = client.get(
        "/candles",
        params={"instrument": BINANCE.key, "tf": "1m", "limit": "300"},
        headers={**trader, "Accept-Encoding": "gzip"},
    )
    assert response.status_code == 200
    assert response.headers["content-encoding"] == "gzip"
    # httpx has already decoded the body.
    assert len(response.json()["candles"]) == 300


def test_small_responses_are_not_compressed(client: TestClient, trader: Headers) -> None:
    response = client.get("/health", headers={**trader, "Accept-Encoding": "gzip"})
    assert "content-encoding" not in response.headers


def test_the_latest_bars_are_returned_and_has_more_says_there_are_older_ones(
    client: TestClient, store: MemoryCandleStore, trader: Headers
) -> None:
    stamps = fill(store, 10)
    status, body = get(client, trader, limit=4)
    assert status == 200
    got = [
        datetime.fromisoformat(str(c["ts_open"]))
        for c in cast(list[dict[str, str]], body["candles"])
    ]
    assert got == stamps[6:]
    assert body["has_more"] is True

    _, exact = get(client, trader, limit=10)
    assert exact["has_more"] is False


def test_end_is_exclusive_start_is_inclusive_and_pages_do_not_overlap(
    client: TestClient, store: MemoryCandleStore, trader: Headers
) -> None:
    stamps = fill(store, 10)

    def times(body: dict[str, object]) -> list[datetime]:
        return [
            datetime.fromisoformat(c["ts_open"])
            for c in cast(list[dict[str, str]], body["candles"])
        ]

    _, page1 = get(client, trader, limit=4)
    _, page2 = get(client, trader, limit=4, end=iso(times(page1)[0]))
    _, page3 = get(client, trader, limit=4, end=iso(times(page2)[0]))
    assert times(page2) == stamps[2:6]
    assert times(page3) == stamps[0:2]
    assert page2["has_more"] is True
    assert page3["has_more"] is False

    _, window = get(client, trader, start=iso(stamps[2]), end=iso(stamps[5]))
    assert times(window) == stamps[2:5]


def test_a_timezone_offset_in_the_query_is_understood(
    client: TestClient, store: MemoryCandleStore, trader: Headers
) -> None:
    stamps = fill(store, 5)
    local = stamps[2].astimezone(timezone(timedelta(hours=2)))
    _, body = get(client, trader, start=quote(local.isoformat(), safe=":+-T"))
    assert len(cast(list[object], body["candles"])) == 3


def test_an_unwatched_instrument_can_still_be_read(
    client: TestClient, store: MemoryCandleStore, trader: Headers
) -> None:
    with store.session() as s:
        s.upsert(BITSTAMP.id, Timeframe.D1, minute_bars(T0, [(1, 2, 1, 2)], tf=Timeframe.D1))
    status, body = get(client, trader, instrument=BITSTAMP.key, tf="1d")
    assert status == 200
    assert len(cast(list[object], body["candles"])) == 1


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"instrument": "NOPE@x-spot"}, 404),
        ({"tf": "5m"}, 422),
        ({"start": "2026-12-21T10:00:00"}, 422),
        ({"end": "2026-12-21T10:00:00"}, 422),
        ({"start": "2026-12-21T10:00:00Z", "end": "2026-12-21T10:00:00Z"}, 422),
        ({"start": "2026-12-21T11:00:00Z", "end": "2026-12-21T10:00:00Z"}, 422),
        ({"limit": 0}, 422),
        ({"limit": 5001}, 422),
    ],
)
def test_bad_requests(
    client: TestClient,
    store: MemoryCandleStore,
    trader: Headers,
    params: dict[str, object],
    code: int,
) -> None:
    fill(store, 3)
    status, _ = get(client, trader, **params)
    assert status == code
