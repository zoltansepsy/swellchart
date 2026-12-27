"""CoinLore's public totals (#142): one plain request, no key, no retry. The next run asks again.

The time limit is on the whole request, as in `news.fetch`: a read timeout alone restarts with
every byte, so a source that trickles its answer would hold the job.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import datetime

import httpx

from swellchart.domain import MarketCapError
from swellchart.market_cap.model import Sample, SourceError

URL = "https://api.coinlore.net/api/global/"
# Says nothing about who runs this.
USER_AGENT = "market-data/1.0"
DEADLINE = 10.0  # seconds for one answer, from the first byte sent to the last received
TIMEOUT = httpx.Timeout(8.0, connect=5.0)
MAX_BYTES = 100_000

# None: the network. Tests pass their own.
Transport = httpx.AsyncBaseTransport | None


def fetch_sample(transport: Transport, clock: Callable[[], datetime]) -> Sample:
    """What the source says now, stamped with the time the answer arrived."""
    try:
        body = asyncio.run(_request(transport))
    except TimeoutError as exc:
        raise SourceError(MarketCapError.UNREACHABLE, "answer too slow") from exc
    except httpx.HTTPError as exc:
        raise SourceError(MarketCapError.UNREACHABLE, type(exc).__name__) from exc
    at = clock()
    try:
        [row] = json.loads(body)
        return Sample(at, float(row["total_mcap"]), float(row["btc_d"]), float(row["eth_d"]))
    except (ArithmeticError, LookupError, TypeError, ValueError) as exc:
        raise SourceError(MarketCapError.CHANGED, f"unexpected answer: {exc!r}"[:200]) from exc


async def _request(transport: Transport) -> bytes:
    client = httpx.AsyncClient(
        transport=transport,
        timeout=TIMEOUT,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    )
    # Leaving the blocks on a timeout closes the connection.
    async with client, asyncio.timeout(DEADLINE), client.stream("GET", URL) as got:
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
    if status in (401, 403, 451):
        kind = MarketCapError.REFUSED
    elif status == 429 or status >= 500:
        kind = MarketCapError.UNREACHABLE
    else:
        kind = MarketCapError.CHANGED
    raise SourceError(kind, f"HTTP {status}")
