"""The two public addresses the market cap is read from (#142): one plain request, no key. The
client says what it is and nothing about who runs it, and a refusal is never worked around.

- CoinLore gives the total of now, without a time.
- CoinMarketCap's web site has an address that gives past totals, five minutes apart, with their
  times. It is not a documented API and may change or stop any day.

The time limit is on the whole request, as in `news.fetch`: a read timeout alone restarts with
every byte, so a source that trickles its answer would hold the job.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx

from swellchart.domain import MarketCapError
from swellchart.market_cap.model import Sample, SourceError

COINLORE_URL = "https://api.coinlore.net/api/global/"
CMC_URL = "https://api.coinmarketcap.com/data-api/v3/global-metrics/quotes/historical"
# The most samples one request gives.
CMC_LIMIT = 2200
# Says nothing about who runs this.
USER_AGENT = "market-data/1.0"
DEADLINE = 10.0  # seconds for one answer, from the first byte sent to the last received
CMC_DEADLINE = 30.0  # a week of samples is about 1 MB
TIMEOUT = httpx.Timeout(8.0, connect=5.0)
MAX_BYTES = 3_000_000

# None: the network. Tests pass their own.
Transport = httpx.AsyncBaseTransport | None


def fetch_coinlore(transport: Transport, clock: Callable[[], datetime]) -> Sample:
    """What CoinLore says now, stamped with the time the answer arrived."""
    body = _get(transport, COINLORE_URL, {}, DEADLINE)
    at = clock()
    try:
        [row] = json.loads(body)
        return Sample(at, float(row["total_mcap"]), float(row["btc_d"]), float(row["eth_d"]))
    except (ArithmeticError, LookupError, TypeError, ValueError) as exc:
        raise SourceError(MarketCapError.CHANGED, f"unexpected answer: {exc!r}"[:200]) from exc


@dataclass(frozen=True, slots=True)
class Answer:
    samples: list[Sample]
    unreadable: int  # rows left out


def fetch_coinmarketcap(transport: Transport, start: datetime, end: datetime) -> Answer:
    """The five-minute samples from `start` to `end`, oldest first, one a time, and none from
    outside that range, whatever the answer holds. At most `CMC_LIMIT` of them. A row without a
    time or a total is skipped and counted; a share that is missing alone is unknown."""
    params: dict[str, str | int] = {
        "format": "chart",
        "interval": "5m",
        "timeStart": int(start.timestamp()),
        "timeEnd": int(end.timestamp()),
    }
    body = _get(transport, CMC_URL, params, CMC_DEADLINE)
    if body.lstrip().startswith(b"<"):  # a challenge or block page
        raise SourceError(MarketCapError.REFUSED, "a web page came instead of data")
    try:
        answer = json.loads(body)
        status = answer["status"]
        # Errors come with HTTP 200 and no data.
        if str(status["error_code"]) != "0":
            raise SourceError(MarketCapError.CHANGED, str(status.get("error_message"))[:200])
        rows = answer["data"]["quotes"]
        if not isinstance(rows, list):
            raise TypeError("quotes is not a list")
    except (AttributeError, LookupError, TypeError, ValueError) as exc:
        raise SourceError(MarketCapError.CHANGED, f"unexpected answer: {exc!r}"[:200]) from exc
    out: dict[datetime, Sample] = {}
    unreadable = 0
    for row in rows:
        try:
            sample = _row(row)
        except (ArithmeticError, AttributeError, LookupError, TypeError, ValueError):
            unreadable += 1
            continue
        if start <= sample.ts <= end:
            out[sample.ts] = sample
    if rows and unreadable == len(rows):
        raise SourceError(MarketCapError.CHANGED, "no row of the answer can be read")
    return Answer([out[at] for at in sorted(out)], unreadable)


def _row(row: Any) -> Sample:
    at = datetime.fromisoformat(row["timestamp"])
    if at.tzinfo is None:
        raise ValueError("a time without a zone")
    return Sample(
        at,
        float(row["quote"][0]["totalMarketCap"]),
        _share(row.get("btcDominance")),
        _share(row.get("ethDominance")),
    )


def _share(raw: Any) -> float | None:
    """None for a missing or unreadable share, and for the 0 of the early years."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value or None


def _get(transport: Transport, url: str, params: dict[str, str | int], deadline: float) -> bytes:
    try:
        return asyncio.run(_request(transport, url, params, deadline))
    except TimeoutError as exc:
        raise SourceError(MarketCapError.UNREACHABLE, "answer too slow") from exc
    except httpx.HTTPError as exc:
        raise SourceError(MarketCapError.UNREACHABLE, type(exc).__name__) from exc


async def _request(
    transport: Transport, url: str, params: dict[str, str | int], deadline: float
) -> bytes:
    client = httpx.AsyncClient(
        transport=transport,
        timeout=TIMEOUT,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    )
    # Leaving the blocks on a timeout closes the connection.
    async with (
        client,
        asyncio.timeout(deadline),
        client.stream("GET", url, params=params or None) as got,
    ):
        _check(got.status_code)
        body = bytearray()
        async for chunk in got.aiter_bytes():
            body += chunk
            if len(body) > MAX_BYTES:
                raise SourceError(MarketCapError.CHANGED, "the answer is too large")
        return bytes(body)


def _check(status: int) -> None:
    if status == 200:
        return
    if status in (401, 403, 429, 451):
        kind = MarketCapError.REFUSED
    elif status >= 500:
        kind = MarketCapError.UNREACHABLE
    else:
        kind = MarketCapError.CHANGED
    raise SourceError(kind, f"HTTP {status}")
