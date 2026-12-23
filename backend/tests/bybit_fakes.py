"""A Bybit that exists only in the test process: an `httpx.MockTransport` handler that checks each
signature, answers in the shape of the documented examples (figures changed), pages, fails when
told to and keeps every request. The key and secret are obviously fake."""

from __future__ import annotations

import hashlib
import hmac
import socket
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx

from swellchart.account.client import BybitReader, CallGate
from swellchart.account.route import Route
from swellchart.account.seal import ApiKey

KEY = "TESTKEY0000000001"
SECRET = "TESTSECRET000000000000000000000001"
NOW = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)

QUERY_API: dict[str, Any] = {
    "id": "13770000",
    "readOnly": 1,
    "type": 1,
    "userID": 24617700,
    "permissions": {"ContractTrade": ["Order", "Position"], "Wallet": []},
    "ips": ["203.0.113.7", "203.0.113.8"],
    "expiredAt": "1970-01-01T00:00:00Z",
}
ACCOUNT_INFO: dict[str, Any] = {
    "marginMode": "ISOLATED_MARGIN",
    "updatedTime": "1697078946000",
    "unifiedMarginStatus": 5,
    "dcpStatus": "OFF",
    "timeWindow": 10,
    "smpGroup": 0,
    "isMasterTrader": False,
    "spotHedgingStatus": "OFF",
}
WALLET: dict[str, Any] = {
    "list": [
        {
            "accountType": "UNIFIED",
            "totalEquity": "3.31216591",
            "coin": [
                {
                    "coin": "USDT",
                    "equity": "2.5",
                    "usdValue": "2.49",
                    "walletBalance": "2.5",
                    "totalPositionIM": "0",
                    "totalOrderIM": "",
                }
            ],
        }
    ]
}
POSITION: dict[str, Any] = {
    "symbol": "BTCUSDT",
    "positionIdx": 0,
    "side": "Buy",
    "size": "0.01",
    "avgPrice": "43000.5",
    "markPrice": "43100",
    "liqPrice": "",
    "leverage": "5",
    "positionIM": "86",
    "autoAddMargin": 0,
    "unrealisedPnl": "-1.2",
    "stopLoss": "41000",
    "takeProfit": "0.00",
    "trailingStop": "0.00",
    "openTime": 1703000000000,
}
ORDER: dict[str, Any] = {
    "symbol": "BTCUSDT",
    "positionIdx": 0,
    "side": "Sell",
    "orderStatus": "Untriggered",
    "stopOrderType": "StopLoss",
    "qty": "0.01",
    "price": "0",
    "triggerPrice": "41000",
    "triggerDirection": 2,
    "reduceOnly": True,
    "closeOnTrigger": True,
}
# A plain order as the documented example of open orders answers it (figures changed).
LIMIT_ORDER: dict[str, Any] = {
    "symbol": "BTCUSDT",
    "positionIdx": 0,
    "side": "Sell",
    "orderStatus": "New",
    "stopOrderType": "UNKNOWN",
    "orderType": "Limit",
    "qty": "0.01",
    "price": "45000.00",
    "triggerPrice": "0.00",
    "triggerDirection": 0,
    "triggerBy": "UNKNOWN",
    "takeProfit": "",
    "stopLoss": "",
    "reduceOnly": True,
    "closeOnTrigger": False,
}
EXECUTION: dict[str, Any] = {
    "execId": "7e2ae69c-4edf-5800-a352-893d52b446aa",
    "orderId": "8c065341-7b52-4ca9-ac2c-37e31ac55c94",
    "symbol": "BTCUSDT",
    "side": "Buy",
    "orderType": "Market",
    "stopOrderType": "UNKNOWN",
    "leavesQty": "0",
    "seq": 4688002127,
    "execType": "Trade",
    "execQty": "0.01",
    "execPrice": "43000.5",
    "execTime": "1703000000000",
    "closedSize": "",
    "execFee": "0.2365",
    "feeCurrency": "",
    "isMaker": False,
}
FEE_RATE: dict[str, Any] = {
    "category": "linear",
    "list": [
        {
            "symbol": "BTCUSDT",
            "takerFeeRate": "0.00055",
            "makerFeeRate": "0.0002",
            "rpiMakerFeeRate": "0.0001",
        }
    ],
}


def ok(result: Mapping[str, Any]) -> httpx.Response:
    return httpx.Response(200, json={"retCode": 0, "retMsg": "OK", "result": result})


def error(code: int, message: str = "a text of Bybit's") -> httpx.Response:
    return httpx.Response(200, json={"retCode": code, "retMsg": message, "result": {}})


class FakeBybit:
    def __init__(self, server_time: datetime = NOW) -> None:
        self.requests: list[httpx.Request] = []
        # path -> what to answer next, before anything else. An exception is raised.
        self.script: dict[str, list[httpx.Response | Exception]] = {}
        self.server_time = server_time
        self.results: dict[str, Mapping[str, Any]] = {
            "/v5/user/query-api": QUERY_API,
            "/v5/account/info": ACCOUNT_INFO,
            "/v5/account/wallet-balance": WALLET,
            "/v5/account/fee-rate": FEE_RATE,
        }
        # path -> (settle coin or "") -> pages of rows, each but the last with a cursor
        self.pages: dict[str, dict[str, list[list[Mapping[str, Any]]]]] = {
            "/v5/position/list": {"USDT": [[POSITION]]},
            "/v5/order/realtime": {"USDT": [[ORDER]]},
            "/v5/execution/list": {"": [[EXECUTION]]},
        }

    @property
    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path != "/v5/market/time":
            self._check_signature(request)
        if scripted := self.script.get(path):
            answer = scripted.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        if path == "/v5/market/time":
            nanos = int(self.server_time.timestamp() * 1000) * 1_000_000
            return ok({"timeSecond": str(nanos // 10**9), "timeNano": str(nanos)})
        if path in self.pages:
            coin = request.url.params.get("settleCoin", "")
            pages = self.pages[path].get(coin, [[]])
            cursor = request.url.params.get("cursor")
            number = 0 if cursor is None else int(cursor.rsplit(":", 1)[1])
            following = f"page:{number + 1}" if number + 1 < len(pages) else ""
            return ok({"list": pages[number], "nextPageCursor": following.replace(":", "%3A")})
        return ok(self.results[path])

    def _check_signature(self, request: httpx.Request) -> None:
        headers = request.headers
        signed = (
            headers["X-BAPI-TIMESTAMP"]
            + KEY
            + headers["X-BAPI-RECV-WINDOW"]
            + request.url.query.decode()
        )
        expected = hmac.new(SECRET.encode(), signed.encode(), hashlib.sha256).hexdigest()
        assert headers["X-BAPI-API-KEY"] == KEY
        assert headers["X-BAPI-SIGN"] == expected


class Sleeps(list[float]):
    def __call__(self, seconds: float) -> None:
        self.append(seconds)


class FakeRoute:
    """The fake Bybit, reached without a socket. `up` as a tunnel would say it."""

    def __init__(self, fake: FakeBybit) -> None:
        self.fake = fake
        self.up = True

    def ready(self) -> bool:
        return self.up

    def transport(self) -> httpx.BaseTransport:
        return httpx.MockTransport(self.fake)

    def stream_socket(self, timeout: float) -> socket.socket:
        raise ConnectionError("the fake Bybit has no stream")


def reader(
    fake: FakeBybit,
    *,
    gate: CallGate | None = None,
    now: datetime = NOW,
    route: Route | None = None,
) -> BybitReader:
    gate = gate or CallGate(spacing=0, sleep=Sleeps())
    return BybitReader(ApiKey(KEY, SECRET), gate, clock=lambda: now, route=route or FakeRoute(fake))
