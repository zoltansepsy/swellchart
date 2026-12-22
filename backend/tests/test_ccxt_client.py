from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import ccxt
import polars as pl
import pytest

from swellchart.data.ccxt_client import CcxtClient, make_ccxt_client
from swellchart.data.exchanges import FeedError, FeedUnavailable
from swellchart.domain import Timeframe
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP
from tests.crypto_fakes import StubCcxt

T = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
MS = int(T.timestamp() * 1000)


def test_fetch_ohlcv() -> None:
    stub = StubCcxt("binance")
    stub.ohlcv = [[MS, 1, 2, 0.5, 1.5, 10], [MS + 60_000, 1.5, 2, 1, 1.8, None]]
    out = CcxtClient(stub).fetch_ohlcv("BTC/USDT", Timeframe.M1, T, 1000)
    assert stub.calls == [("fetch_ohlcv", ("BTC/USDT", "1m", MS, 1000))]
    assert out.schema["ts_open"] == pl.Datetime("us", "UTC")
    assert out["ts_open"].to_list() == [T, T.replace(minute=1)]
    assert out["c"].to_list() == [1.5, 1.8]
    assert out["v"].to_list() == [10.0, None]


def test_fetch_funding_history() -> None:
    stub = StubCcxt()
    stub.funding_history = [
        {"timestamp": MS + 8 * 3_600_000, "fundingRate": "0.0002"},
        {"timestamp": MS, "fundingRate": 0.0001},
    ]
    out = CcxtClient(stub).fetch_funding_history("BTC/USDT:USDT", T, 200)
    assert stub.calls == [
        ("fetch_funding_rate_history", ("BTC/USDT:USDT", None, 200, {"until": MS}))
    ]
    assert [(r.ts, r.rate) for r in out] == [(T, 0.0001), (T.replace(hour=18), 0.0002)]


def test_fetch_perp_quote() -> None:
    stub = StubCcxt()
    stub.funding_rate = {
        "markPrice": "100000.5",
        "indexPrice": 99990,
        "fundingRate": "0.0001",
        "fundingTimestamp": MS,
        "timestamp": MS - 1000,
        "interval": "8h",
    }
    q = CcxtClient(stub).fetch_perp_quote("BTC/USDT:USDT")
    assert (q.mark_price, q.index_price, q.funding_rate, q.funding_interval_hours) == (
        100000.5,
        99990.0,
        0.0001,
        8.0,
    )
    assert q.next_funding_at == T
    stub.funding_rate = {"markPrice": 1.0, "fundingRate": 0.0, "interval": None}
    assert CcxtClient(stub).fetch_perp_quote("x").funding_interval_hours is None
    stub.funding_rate = {"fundingRate": 0.0}
    with pytest.raises(FeedError):
        CcxtClient(stub).fetch_perp_quote("x")


def test_fetch_risk_tiers() -> None:
    stub = StubCcxt()
    tiers = BYBIT_BTCUSDT_PERP.risk_tiers[:2]
    stub.leverage_tiers = [
        {
            "info": {
                "id": str(t.tier_id),
                "riskLimitValue": str(t.risk_limit_value),
                "maintenanceMargin": str(t.maintenance_margin_rate),
                "initialMargin": str(t.initial_margin_rate),
                "maxLeverage": str(t.max_leverage),
                "mmDeduction": "" if t.mm_deduction == 0 else str(t.mm_deduction),
            }
        }
        for t in reversed(tiers)
    ]
    assert CcxtClient(stub).fetch_risk_tiers("BTC/USDT:USDT") == list(tiers)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (ccxt.RequestTimeout("t"), FeedUnavailable),
        (ccxt.ExchangeNotAvailable("451"), FeedUnavailable),
        (ccxt.RateLimitExceeded("429"), FeedUnavailable),
        (ccxt.BadSymbol("x"), FeedError),
    ],
)
def test_error_mapping(error: Exception, expected: type[Exception]) -> None:
    stub = StubCcxt()
    stub.error = error
    with pytest.raises(expected) as info:
        CcxtClient(stub).fetch_ohlcv("x", Timeframe.M1, T, 1)
    assert type(info.value) is expected


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (10000, FeedUnavailable),
        (10016, FeedUnavailable),
        (10429, FeedUnavailable),
        (10001, FeedError),  # bad parameters: never retried
    ],
)
def test_bybits_transient_errors(code: int, expected: type[Exception]) -> None:
    client: Any = make_ccxt_client("bybit")
    exchange = client._exchange
    body = {"retCode": code, "retMsg": "svc error: Get kline failed", "result": {}}

    def fail(*args: Any) -> None:
        exchange.handle_errors(200, "OK", "url", "GET", {}, json.dumps(body), body, {}, None)

    exchange.fetch_ohlcv = fail
    with pytest.raises(expected, match="Get kline failed") as info:
        client.fetch_ohlcv("BTC/USDT:USDT", Timeframe.M1, T, 1)
    assert type(info.value) is expected


def test_make_ccxt_client() -> None:
    binance: Any = make_ccxt_client("binance", binance_api_url="https://data-api.binance.vision/")
    assert binance._exchange.options["fetchMarkets"]["types"] == ["spot"]
    assert binance._exchange.options["fetchCurrencies"] is False
    assert binance._exchange.urls["api"]["public"] == "https://data-api.binance.vision/api/v3"
    plain: Any = make_ccxt_client("binance", binance_api_url="")
    assert plain._exchange.urls["api"]["public"] == "https://api.binance.com/api/v3"
    bybit: Any = make_ccxt_client("bybit")
    assert bybit._exchange.options["fetchMarkets"]["types"] == ["linear"]
