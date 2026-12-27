"""A stand-in for CoinMarketCap's address, with invented numbers in the shape of its answers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

STEP = timedelta(minutes=5)


def quote(at: datetime, total: float, eth: float = 10.9) -> dict[str, Any]:
    stamp = at.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return {
        "timestamp": stamp,
        "btcDominance": 55.6,
        "ethDominance": eth,
        "quote": [{"name": "USD", "timestamp": stamp, "totalMarketCap": total}],
    }


def answer(quotes: list[dict[str, Any]]) -> dict[str, Any]:
    return {"data": {"quotes": quotes}, "status": {"error_code": "0", "error_message": "SUCCESS"}}


class Cmc:
    """A sample every five minutes of the asked range, unless told otherwise."""

    def __init__(self) -> None:
        self.asked: list[httpx.Request] = []
        self.totals: dict[datetime, float] = {}
        self.missing: set[datetime] = set()
        self.statuses: list[int] = []  # one for each coming request; none left: 200
        self.body: bytes | None = None
        self.newest: datetime | None = None  # the source has nothing after this
        self.transport = httpx.MockTransport(self.handle)

    def total(self, at: datetime) -> float:
        # Never the same twice in a row, as a live source.
        return self.totals.get(at, 1.8e12 + at.minute * 1e6 + at.hour)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        status = self.statuses.pop(0) if self.statuses else 200
        if status != 200:
            return httpx.Response(status, text="no")
        if self.body is not None:
            return httpx.Response(200, content=self.body)
        start, end = (
            datetime.fromtimestamp(int(request.url.params[name]), UTC)
            for name in ("timeStart", "timeEnd")
        )
        at = start.replace(second=0, microsecond=0, minute=start.minute // 5 * 5)
        quotes = []
        # Like the real one, the answer may run one sample past the asked end.
        while at <= end + STEP:
            if at not in self.missing and (self.newest is None or at <= self.newest):
                quotes.append(quote(at, self.total(at)))
            at += STEP
        return httpx.Response(200, json=answer(quotes))
