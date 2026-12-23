"""The read-only Bybit client for members' accounts (spec: Key and permissions).

Not `ccxt`: its Bybit object can sign orders and transfers and puts response bodies in its errors.
This one has no method that writes and signs only GET requests to the paths below. The check is on
the built request, before the key is touched, and again as the request leaves.

Nothing here logs or raises a header, signature, key, URL or anything Bybit wrote: an error holds a
kind, a path or field name from this code, and Bybit's numeric code.
"""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, Final
from urllib.parse import urlencode

import httpx

from swellchart.account import hosts, parse
from swellchart.account.errors import BybitError, ErrorKind
from swellchart.account.model import (
    AccountInfo,
    FeeRates,
    Fill,
    KeyFacts,
    OrderRead,
    PositionRead,
    Wallet,
)
from swellchart.account.route import Route
from swellchart.account.seal import ApiKey
from swellchart.alerts.telegram import protect_token_in_logs

log = logging.getLogger(__name__)

HOST = hosts.BYBIT  # looked up at call time, so that tests can point it nowhere

SIGNED_PATHS: Final = frozenset(
    {
        b"/v5/user/query-api",
        b"/v5/account/info",
        b"/v5/account/wallet-balance",
        b"/v5/account/fee-rate",
        b"/v5/position/list",
        b"/v5/order/realtime",
        b"/v5/execution/list",
    }
)
PUBLIC_PATHS: Final = frozenset({b"/v5/market/time"})  # never signed

RECV_WINDOW_MS: Final = 10_000
TIMEOUT_S: Final = 10.0
SETTLE_COINS: Final = ("USDT", "USDC")  # all that `category=linear` has
MAX_PAGES: Final = 50
BAN_PAUSE_S: Final = 600.0
RETRY_DELAY_S: Final = (2.0, 4.0)
_CURSOR = re.compile(r"[A-Za-z0-9%._~:,=+/-]{1,1024}")
_SIGNING_HEADERS = ("x-bapi-api-key", "x-bapi-sign", "x-bapi-timestamp", "x-bapi-recv-window")

_CODES: Final[Mapping[int, ErrorKind]] = {
    10002: "clock",
    -1: "clock",
    10003: "rejected",
    10004: "rejected",
    10007: "rejected",
    33004: "expired",
    -2015: "expired",
    10010: "ip",
    10005: "permission",
    10028: "not_unified",
    10008: "restricted",
    10009: "restricted",
    10024: "restricted",
    10027: "restricted",
    10006: "busy",
    10429: "busy",
    429: "busy",
    10018: "banned",
    10000: "unavailable",
    10016: "unavailable",
}


class ForbiddenCall(Exception):  # noqa: N818
    """A request outside the allowlist: a programming error, and nothing was signed or sent."""


def check_allowed(request: httpx.Request, paths: frozenset[bytes]) -> None:
    """GET, https, HOST.rest, no port, no user info, no body, and the exact raw path."""
    url = request.url
    refused = (
        request.method != "GET"
        or url.scheme != "https"
        or url.host != HOST.rest
        or url.port is not None
        or url.userinfo != b""
        or request.headers.get("host") != HOST.rest
        or "transfer-encoding" in request.headers
        or request.headers.get("content-length", "0") != "0"
        or request.read() != b""
        or url.raw_path.split(b"?", 1)[0] not in paths
    )
    if refused:
        raise ForbiddenCall("this call is not on the account client's allowlist")


class ReadOnlyTransport(httpx.BaseTransport):
    """Checks every request again as it leaves, whoever built it."""

    def __init__(self, inner: httpx.BaseTransport) -> None:
        self._inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        check_allowed(request, SIGNED_PATHS | PUBLIC_PATHS)
        if request.url.raw_path.split(b"?", 1)[0] in PUBLIC_PATHS and any(
            name in request.headers for name in _SIGNING_HEADERS
        ):
            raise ForbiddenCall("a public call is never signed")
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


class CallGate:
    """Spaces every account's calls, which share one address, and pauses them all after a ban."""

    def __init__(
        self,
        *,
        spacing: float = 0.1,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._spacing = spacing
        self._clock = clock
        self.sleep = sleep
        self._lock = threading.Lock()
        self._next = 0.0
        self._paused_until = 0.0

    def wait(self) -> None:
        with self._lock:
            now = self._clock()
            self._refuse_while_paused(now)
            slot = max(now, self._next)
            self._next = slot + self._spacing
        if slot > now:
            self.sleep(slot - now)
            with self._lock:  # a ban may have come while waiting
                self._refuse_while_paused(self._clock())

    def pause(self, seconds: float) -> None:
        with self._lock:
            self._paused_until = max(self._paused_until, self._clock() + seconds)

    def _refuse_while_paused(self, now: float) -> None:
        if now < self._paused_until:
            raise BybitError("banned", "paused after a ban")


def _open_http(route: Route) -> httpx.Client:
    """The one place a client is built: the allowlist, no redirects, nothing from the
    environment."""
    protect_token_in_logs()  # httpx and httpcore log URLs and headers below warnings
    return httpx.Client(
        transport=ReadOnlyTransport(route.transport()),
        timeout=TIMEOUT_S,
        follow_redirects=False,
        trust_env=False,
    )


class PublicCallError(BybitError):
    """`status` is the HTTP status of Bybit's answer; None when no answer came."""

    def __init__(self, path: str, status: int | None) -> None:
        super().__init__("unavailable", path)
        self.status = status


def _millis(nanos: object) -> int | None:
    """Bybit's `timeNano` in milliseconds; None when it is not one."""
    if isinstance(nanos, str) and re.fullmatch(r"[0-9]{16,22}", nanos):
        return int(nanos) // 1_000_000
    return None


def server_time(route: Route) -> datetime:
    """Bybit's public time through `route`, unsigned: whether the way there works."""
    path = "/v5/market/time"
    millis: int | None = None
    status: int | None = None
    with _open_http(route) as http:
        request = http.build_request("GET", f"https://{HOST.rest}{path}")
        check_allowed(request, PUBLIC_PATHS)
        try:
            response = http.send(request)
            status = response.status_code
            code, result = _envelope(response)
            if status == 200 and code == 0 and result is not None:
                millis = _millis(result.get("timeNano"))
        except ForbiddenCall:
            raise
        except Exception as error:
            log.warning("Bybit %s: %s", path, type(error).__name__)
    if millis is None:
        raise PublicCallError(path, status)
    return datetime.fromtimestamp(millis / 1000, UTC)


class BybitReader:
    """One account's reads. Its own HTTP client, so members never share cookies or connections."""

    def __init__(
        self,
        key: ApiKey,
        gate: CallGate,
        *,
        clock: Callable[[], datetime],
        route: Route,
    ) -> None:
        self._route = route
        self._key = key
        self._gate = gate
        self._clock = clock
        self._offset_ms = 0
        self.pages_read = 0  # of the paged lists: what a round's budget counts
        self._http = _open_http(route)

    def close(self) -> None:
        self._http.close()

    def now_ms(self) -> int:
        """Our clock, corrected by what Bybit's has been read to be."""
        return int(self._clock().timestamp() * 1000) + self._offset_ms

    # The reads ------------------------------------------------------------------------------------

    def key_facts(self) -> KeyFacts:
        path = "/v5/user/query-api"
        result = self._get(path)
        with _naming(path):
            return parse.key_facts(result)

    def account_info(self) -> AccountInfo:
        path = "/v5/account/info"
        result = self._get(path)
        with _naming(path):
            return parse.account_info(result)

    def wallet(self) -> Wallet:
        path = "/v5/account/wallet-balance"
        result = self._get(path, (("accountType", "UNIFIED"),))
        with _naming(path):
            return parse.wallet(result)

    def positions(self) -> list[PositionRead]:
        path = "/v5/position/list"
        found: list[PositionRead] = []
        for coin in SETTLE_COINS:
            rows = self._all_rows(
                path, (("category", "linear"), ("settleCoin", coin), ("limit", "200"))
            )
            with _naming(path):
                found += [p for row in rows if (p := parse.position(row, coin)) is not None]
        return found

    def orders(self) -> list[OrderRead]:
        path = "/v5/order/realtime"
        found: list[OrderRead] = []
        for coin in SETTLE_COINS:
            rows = self._all_rows(
                path,
                (("category", "linear"), ("settleCoin", coin), ("openOnly", "0"), ("limit", "50")),
            )
            with _naming(path):
                found += [parse.order(row) for row in rows]
        return found

    def fills(self, start: datetime, end: datetime, max_pages: int) -> list[Fill] | None:
        """Fills of a window of at most 7 days, newest first; None when `max_pages` did not hold
        them all, and then none of them counts."""
        rows = self._rows(
            "/v5/execution/list",
            (
                ("category", "linear"),
                ("startTime", str(int(start.timestamp() * 1000))),
                ("endTime", str(int(end.timestamp() * 1000))),
                ("limit", "100"),
            ),
            max_pages,
        )
        if rows is None:
            return None
        with _naming("/v5/execution/list"):
            return [f for f in map(parse.fill, rows) if f is not None]

    def fee_rates(self) -> FeeRates:
        path = "/v5/account/fee-rate"
        result = self._get(path, (("category", "linear"), ("symbol", parse.FEE_SYMBOL)))
        with _naming(path):
            return parse.fee_rates(result)

    # One call -------------------------------------------------------------------------------------

    def _get(
        self, path: str, params: Sequence[tuple[str, str]] = (), cursor: str | None = None
    ) -> Mapping[str, Any]:
        """The `result` of one signed GET. Retries once for a clock that is off (after reading
        Bybit's) and once for a busy or unreachable server."""
        query = urlencode(params)
        if cursor is not None:  # it arrives percent-encoded: never encode it again
            query += f"&cursor={cursor}" if query else f"cursor={cursor}"
        clock_corrected = retried = False
        while True:
            try:
                return self._attempt(path, query, signed=True)
            except BybitError as error:
                if error.kind == "clock" and not clock_corrected:
                    clock_corrected, again = True, "clock"
                elif error.kind in ("busy", "unavailable") and not retried:
                    retried, again = True, "wait"
                else:
                    raise
            # Outside the `except`, so that the next error does not carry this one.
            if again == "clock":
                self._correct_clock()
            else:
                self._gate.sleep(random.uniform(*RETRY_DELAY_S))  # noqa: S311

    def _attempt(self, path: str, query: str, *, signed: bool) -> Mapping[str, Any]:
        url = f"https://{HOST.rest}{path}" + (f"?{query}" if query else "")
        request = self._http.build_request("GET", url)
        # Before the key is touched, and on what will be sent: not on the string passed in.
        check_allowed(request, SIGNED_PATHS if signed else PUBLIC_PATHS)
        # Before a slot is taken or anything signed: nothing waits for a call that cannot be made.
        if not self._route.ready():
            log.warning("Bybit %s: the relay is down", path)
            raise BybitError("relay", path)
        self._gate.wait()
        if signed:
            request.headers.update(
                self._key.headers(self.now_ms(), RECV_WINDOW_MS, request.url.query.decode())
            )
        response = self._send(request)
        kind: ErrorKind
        code: int | None = None
        result: Mapping[str, Any] | None = None
        if response is None:
            kind = "unavailable"
        elif response.status_code == 401:  # "need to use the correct key"
            kind = "rejected"
        elif response.status_code == 403:
            kind = "banned"
        elif response.status_code == 429:
            kind = "busy"
        elif response.status_code >= 500:
            kind = "unavailable"
        elif response.status_code != 200:  # redirects included: they are never followed
            kind = "unexpected"
        else:
            code, result = _envelope(response)
            if code == 0 and result is not None:
                return result
            kind = "unexpected" if code is None or code == 0 else _CODES.get(code, "unexpected")
        if kind == "banned":
            self._gate.pause(BAN_PAUSE_S)
        log.warning("Bybit %s failed: %s (code %s)", path, kind, code)
        raise BybitError(kind, path, code)

    def _send(self, request: httpx.Request) -> httpx.Response | None:
        """None when nothing usable came back. The library's error holds the request with its
        headers, so it is dropped here and nothing is raised while it is being handled."""
        try:
            return self._http.send(request)
        except ForbiddenCall:
            raise
        except Exception as error:
            log.warning("Bybit %s: %s", request.url.path, type(error).__name__)
        return None

    def _correct_clock(self) -> None:
        millis = _millis(self._attempt("/v5/market/time", "", signed=False).get("timeNano"))
        if millis is None:
            raise BybitError("unexpected", "timeNano")
        self._offset_ms = 0
        self._offset_ms = millis - self.now_ms()

    # Pages ----------------------------------------------------------------------------------------

    def _all_rows(self, path: str, params: Sequence[tuple[str, str]]) -> list[Mapping[str, Any]]:
        rows = self._rows(path, params, MAX_PAGES)
        if rows is None:
            raise BybitError("unexpected", path)
        return rows

    def _rows(
        self, path: str, params: Sequence[tuple[str, str]], max_pages: int
    ) -> list[Mapping[str, Any]] | None:
        """Every row of a paged list; None when `max_pages` was not enough."""
        rows: list[Mapping[str, Any]] = []
        cursor: str | None = None
        seen: set[str] = set()
        for _ in range(max_pages):
            result = self._get(path, params, cursor)
            self.pages_read += 1
            page = result.get("list")
            if not isinstance(page, list) or not all(isinstance(row, dict) for row in page):
                raise _unreadable(path, "list")
            rows += page
            following = result.get("nextPageCursor")
            if following is None or following == "":
                return rows
            if not isinstance(following, str) or not _CURSOR.fullmatch(following):
                raise _unreadable(path, "nextPageCursor")
            if following in seen:
                raise _unreadable(path, "nextPageCursor")
            seen.add(following)
            cursor = following
        return None


def _unreadable(path: str, name: str) -> BybitError:
    """For an answer that was accepted and then could not be read: the log names the path."""
    log.warning("Bybit %s: unreadable %s", path, name)
    return BybitError("unexpected", name)


@contextmanager
def _naming(path: str) -> Iterator[None]:
    try:
        yield
    except BybitError as error:
        log.warning("Bybit %s: %s", path, error)
        raise


def _envelope(response: httpx.Response) -> tuple[int | None, Mapping[str, Any] | None]:
    """Bybit's retCode and result; None for whatever is missing or of another type."""
    try:
        body = response.json()
    except (ValueError, RecursionError):
        return None, None
    if not isinstance(body, dict) or type(body.get("retCode")) is not int:
        return None, None
    result = body.get("result")
    return body["retCode"], result if isinstance(result, dict) else None
