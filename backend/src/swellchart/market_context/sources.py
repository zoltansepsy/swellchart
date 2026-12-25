"""The public endpoints the market readings come from (#113). No key, one plain request a page, no
retry: the next run asks again. Each function returns the hourly points from `start` to `end`,
oldest first, one a time.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

import httpx

from swellchart.domain import ContextSourceError
from swellchart.market_context.model import Point, SourceError

BINANCE_URL = "https://fapi.binance.com/futures/data/globalLongShortAccountRatio"
BYBIT_URL = "https://api.bybit.com/v5/market/account-ratio"
DERIBIT_URL = "https://www.deribit.com/api/v2/public/get_volatility_index_data"

USER_AGENT = "market-context/1.0"
TIMEOUT_SECONDS = 30.0
MAX_BYTES = 2_000_000
PAGE_LIMIT = 500
MAX_PAGES = 10
# How far the two shares of a ratio may be from adding up to 1.
SHARE_TOLERANCE = 0.02

HOUR = timedelta(hours=1)
_MILLI = timedelta(milliseconds=1)
_REFUSED = frozenset({401, 403, 451})
_BUSY = frozenset({418, 429})

Fetch = Callable[[httpx.Client, datetime, datetime, datetime], list[Point]]


def make_client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=False)


def fetch_binance_ratio(
    client: httpx.Client, start: datetime, end: datetime, now: datetime
) -> list[Point]:
    """All accounts of the BTCUSDT perpetual. Binance keeps 30 days: an older `start` is refused.
    Asked a window of one page at a time."""
    points: list[Point] = []
    since = start
    for _ in range(MAX_PAGES):
        until = min(end, since + HOUR * (PAGE_LIMIT - 1))
        body = _get(
            client,
            BINANCE_URL,
            {
                "symbol": "BTCUSDT",
                "period": "1h",
                "limit": PAGE_LIMIT,
                "startTime": _millis(since),
                "endTime": _millis(until),
            },
        )
        points += _read(partial(_binance, body))
        if until >= end:
            break
        since = until + _MILLI
    return _tidy(points)


def fetch_bybit_ratio(
    client: httpx.Client, start: datetime, end: datetime, now: datetime
) -> list[Point]:
    """Bybit's account ratio of the BTCUSDT perpetual: newest first, older pages by a cursor."""
    points: list[Point] = []
    params: dict[str, str | int] = {
        "category": "linear",
        "symbol": "BTCUSDT",
        "period": "1h",
        "limit": PAGE_LIMIT,
        "startTime": _millis(start),
        "endTime": _millis(end),
    }
    for _ in range(MAX_PAGES):
        body = _get(client, BYBIT_URL, params)
        page, cursor = _read(partial(_bybit, body))
        points += page
        if not page or not cursor or cursor == params.get("cursor"):
            break
        params = {**params, "cursor": cursor}
    return _tidy(points)


def fetch_volatility(
    client: httpx.Client, start: datetime, end: datetime, now: datetime
) -> list[Point]:
    """Deribit's BTC volatility index: the close of each finished hour, at the hour's end."""
    points: list[Point] = []
    until = _millis(end)
    since = _millis(start)
    for _ in range(MAX_PAGES):
        body = _get(
            client,
            DERIBIT_URL,
            {
                "currency": "BTC",
                "resolution": "3600",
                "start_timestamp": since,
                "end_timestamp": until,
            },
        )
        page, older = _read(partial(_deribit, body, now))
        points += page
        if older is None or older >= until or older < since:
            break
        until = older
    return _tidy(points)


def _get(client: httpx.Client, url: str, params: dict[str, str | int]) -> Any:
    try:
        with client.stream(
            "GET", url, params=params, headers={"User-Agent": USER_AGENT}, follow_redirects=False
        ) as response:
            _check(response.status_code)
            body = bytearray()
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise SourceError(ContextSourceError.CHANGED, "the answer is too large")
    except httpx.HTTPError as exc:
        raise SourceError(ContextSourceError.UNREACHABLE, type(exc).__name__) from exc
    try:
        return json.loads(bytes(body))
    except ValueError as exc:
        raise SourceError(ContextSourceError.CHANGED, "the answer is not JSON") from exc


def _check(status: int) -> None:
    if status == 200:
        return
    if status in _REFUSED:
        kind = ContextSourceError.REFUSED
    elif status in _BUSY or status >= 500:
        kind = ContextSourceError.UNREACHABLE
    else:
        kind = ContextSourceError.CHANGED
    raise SourceError(kind, f"HTTP {status}")


def _read[T](parse: Callable[[], T]) -> T:
    """An answer of another shape than expected is a changed one."""
    try:
        return parse()
    except (ArithmeticError, AttributeError, LookupError, OSError, TypeError, ValueError) as exc:
        raise SourceError(ContextSourceError.CHANGED, f"unexpected answer: {exc!r}"[:200]) from exc


def _binance(body: Any) -> list[Point]:
    if not isinstance(body, list):
        raise SourceError(ContextSourceError.CHANGED, "the answer is not a list")
    out = []
    for row in body:
        ratio = _ratio(row.get("longAccount"), row.get("shortAccount"))
        if ratio is not None:
            out.append(Point(_time(row["timestamp"]), ratio))
    return out


def _bybit(body: Any) -> tuple[list[Point], str]:
    if body["retCode"] != 0:
        raise SourceError(ContextSourceError.UNREACHABLE, f"retCode {body['retCode']}")
    result = body["result"]
    out = []
    for row in result["list"]:
        ratio = _ratio(row.get("buyRatio"), row.get("sellRatio"))
        if ratio is not None:
            out.append(Point(_time(row["timestamp"]), ratio))
    return out, result.get("nextPageCursor") or ""


def _deribit(body: Any, now: datetime) -> tuple[list[Point], int | None]:
    result = body["result"]
    out = []
    for opened, _open, _high, _low, close in result["data"]:
        end = _time(opened) + HOUR
        value = _number(close)
        if end <= now and value is not None:  # the last bar is still forming
            out.append(Point(end, value))
    older = result.get("continuation")
    return out, None if older is None else int(older)


def _number(raw: Any) -> float | None:
    """A positive number; None for a missing, empty or zero one."""
    if raw is None or raw == "":
        return None
    value = float(raw)
    if value == 0:
        return None
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"not a positive number: {raw!r}")
    return value


def _ratio(long_share: Any, short_share: Any) -> float | None:
    """Long accounts for each short one, from the two shares; None for an hour without them."""
    longs, shorts = _number(long_share), _number(short_share)
    if longs is None or shorts is None:
        return None
    if abs(longs + shorts - 1) > SHARE_TOLERANCE:
        raise SourceError(ContextSourceError.CHANGED, "the two shares do not add up to 1")
    return longs / shorts


def _time(millis: Any) -> datetime:
    return datetime.fromtimestamp(int(millis) / 1000, UTC)


def _millis(at: datetime) -> int:
    return int(at.timestamp() * 1000)


def _tidy(points: Iterable[Point]) -> list[Point]:
    by_time = {p.ts: p for p in points}
    return [by_time[ts] for ts in sorted(by_time)]
