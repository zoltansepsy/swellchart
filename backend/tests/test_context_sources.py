"""The market readings' sources, on recorded answers (no network). `bybit_ratio_page1.json` is a
page of four with a cursor, `page2` the three hours before it."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from swellchart.domain import ContextSourceError
from swellchart.market_context import sources
from swellchart.market_context.model import Point, SourceError
from swellchart.market_context.sources import (
    fetch_binance_ratio,
    fetch_bybit_ratio,
    fetch_volatility,
)

FIXTURES = Path(__file__).parent / "fixtures" / "market_context"
NOW = datetime(2026, 12, 25, 18, 19, tzinfo=UTC)
START = NOW - timedelta(hours=6)
HOUR = timedelta(hours=1)


def recorded(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def at(hour: int) -> datetime:
    return datetime(2026, 12, 25, hour, 0, tzinfo=UTC)


def millis(ts: datetime) -> int:
    return int(ts.timestamp() * 1000)


class Site:
    def __init__(self, answer: Callable[[httpx.Request], httpx.Response]) -> None:
        self.asked: list[httpx.Request] = []
        self._answer = answer
        self.transport = httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        return self._answer(request)


def answering(*bodies: Any) -> Site:
    queue = list(bodies)
    return Site(lambda _: httpx.Response(200, json=queue.pop(0) if len(queue) > 1 else queue[0]))


def test_binance_gives_accounts_long_for_each_short() -> None:
    site = answering(recorded("binance_ratio.json"))
    points = fetch_binance_ratio(site.transport, START, NOW, NOW)
    assert [p.ts for p in points] == [at(h) for h in range(13, 19)]
    assert points[0].value == pytest.approx(0.5810 / 0.4190)
    [request] = site.asked
    assert request.url.host == "fapi.binance.com"
    assert dict(request.url.params) == {
        "symbol": "BTCUSDT",
        "period": "1h",
        "limit": "500",
        "startTime": str(millis(START)),
        "endTime": str(millis(NOW)),
    }


def test_binance_is_asked_a_page_of_time_at_a_time() -> None:
    site = answering([])
    start = NOW - timedelta(days=29, hours=23)
    assert fetch_binance_ratio(site.transport, start, NOW, NOW) == []
    windows = [(int(r.url.params["startTime"]), int(r.url.params["endTime"])) for r in site.asked]
    assert len(windows) == 2
    assert windows[0] == (millis(start), millis(start + 499 * HOUR))
    assert windows[1] == (windows[0][1] + 1, millis(NOW))


def test_bybit_follows_the_cursor_and_is_put_oldest_first() -> None:
    site = answering(recorded("bybit_ratio_page1.json"), recorded("bybit_ratio_page2.json"))
    points = fetch_bybit_ratio(site.transport, NOW - 7 * HOUR, NOW, NOW)
    assert [p.ts for p in points] == [at(h) for h in range(12, 19)]
    assert points[-1].value == pytest.approx(0.6336 / 0.3664)
    first, second = site.asked
    assert "cursor" not in first.url.params
    assert second.url.params["cursor"] == "lastid%3D0%26lasttime%3D1798210800"
    assert second.url.host == "api.bybit.com"


def test_deribit_takes_the_close_at_the_end_of_each_finished_hour() -> None:
    body = recorded("deribit_volatility.json")
    site = answering(body)
    points = fetch_volatility(site.transport, START, NOW, NOW)
    # The bar opened at 18:00 is still forming at 18:19.
    assert points[-1] == Point(at(18), 60.83)
    assert [p.ts for p in points] == [at(h) for h in range(13, 19)]
    assert points[0].value == 60.95
    assert site.asked[0].url.params["resolution"] == "3600"


def test_deribit_older_pages_follow_the_continuation() -> None:
    older = millis(at(14))
    pages = [
        {"result": {"data": [[millis(at(15)), 1, 1, 1, 61.0]], "continuation": older}},
        {"result": {"data": [[millis(at(13)), 1, 1, 1, 60.0]], "continuation": None}},
    ]
    site = answering(*pages)
    points = fetch_volatility(site.transport, START, NOW, NOW)
    assert points == [Point(at(14), 60.0), Point(at(16), 61.0)]
    assert site.asked[1].url.params["end_timestamp"] == str(older)
    assert site.asked[1].url.params["start_timestamp"] == str(millis(START))


def test_pages_are_capped() -> None:
    cursor = iter(range(100))
    site = Site(
        lambda _: httpx.Response(
            200,
            json={
                "retCode": 0,
                "result": {
                    "list": [
                        {"buyRatio": "0.6", "sellRatio": "0.4", "timestamp": str(millis(at(1)))}
                    ],
                    "nextPageCursor": str(next(cursor)),
                },
            },
        )
    )
    fetch_bybit_ratio(site.transport, START, NOW, NOW)
    assert len(site.asked) == 10


@pytest.mark.parametrize("bad", ["", "0", None])
def test_empty_and_zero_hours_are_skipped(bad: str | None) -> None:
    rows = [
        {"longAccount": bad, "shortAccount": "0.4", "timestamp": millis(at(13))},
        {"longAccount": "0.6", "shortAccount": "0.4", "timestamp": millis(at(14))},
    ]
    points = fetch_binance_ratio(answering(rows).transport, START, NOW, NOW)
    assert [p.ts for p in points] == [at(14)]
    bars = [[millis(at(13)), 1, 1, 1, bad], [millis(at(14)), 1, 1, 1, 46.0]]
    body = {"result": {"data": bars, "continuation": None}}
    assert [p.value for p in fetch_volatility(answering(body).transport, START, NOW, NOW)] == [46.0]


FETCHERS = [fetch_binance_ratio, fetch_bybit_ratio, fetch_volatility]


@pytest.mark.parametrize("fetch", FETCHERS)
@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (401, ContextSourceError.REFUSED),
        (403, ContextSourceError.REFUSED),
        (451, ContextSourceError.REFUSED),
        (418, ContextSourceError.UNREACHABLE),
        (429, ContextSourceError.UNREACHABLE),
        (503, ContextSourceError.UNREACHABLE),
        (302, ContextSourceError.CHANGED),
        (400, ContextSourceError.CHANGED),
        (404, ContextSourceError.CHANGED),
    ],
)
def test_a_status_says_what_went_wrong(
    fetch: Callable[..., list[Point]], status: int, kind: ContextSourceError
) -> None:
    site = Site(lambda _: httpx.Response(status, text="no"))
    with pytest.raises(SourceError) as failed:
        fetch(site.transport, START, NOW, NOW)
    assert failed.value.kind is kind
    assert len(site.asked) == 1  # no retry


@pytest.mark.parametrize("fetch", FETCHERS)
def test_a_timeout_is_unreachable(fetch: Callable[..., list[Point]]) -> None:
    def late(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("late", request=request)

    with pytest.raises(SourceError) as failed:
        fetch(Site(late).transport, START, NOW, NOW)
    assert failed.value.kind is ContextSourceError.UNREACHABLE


@pytest.mark.parametrize("fetch", FETCHERS)
@pytest.mark.parametrize("body", [b"<html>blocked</html>", b"{}", b"null", b'{"result": 3}'])
def test_an_unexpected_answer_is_changed(fetch: Callable[..., list[Point]], body: bytes) -> None:
    with pytest.raises(SourceError) as failed:
        fetch(Site(lambda _: httpx.Response(200, content=body)).transport, START, NOW, NOW)
    # Bybit names its own failures: an answer without a retCode is not one.
    assert failed.value.kind is ContextSourceError.CHANGED


def test_a_bybit_error_code_is_unreachable() -> None:
    body = {"retCode": 10016, "retMsg": "server error", "result": {}}
    with pytest.raises(SourceError) as failed:
        fetch_bybit_ratio(answering(body).transport, START, NOW, NOW)
    assert failed.value.kind is ContextSourceError.UNREACHABLE


@pytest.mark.parametrize(
    "shares", [("0.6", "0.5"), ("0.5", "0.4"), ("nan", "0.4"), ("-0.6", "1.6"), ("a", "0.4")]
)
def test_shares_that_make_no_sense_are_changed(shares: tuple[str, str]) -> None:
    rows = [{"longAccount": shares[0], "shortAccount": shares[1], "timestamp": millis(at(13))}]
    with pytest.raises(SourceError) as failed:
        fetch_binance_ratio(answering(rows).transport, START, NOW, NOW)
    assert failed.value.kind is ContextSourceError.CHANGED


@pytest.mark.parametrize("fetch", [fetch_binance_ratio, fetch_bybit_ratio])
def test_a_ratio_outside_the_asked_hours_is_left_out(fetch: Callable[..., list[Point]]) -> None:
    hours = [NOW - 8 * HOUR, at(13), at(18) + 72 * HOUR]
    body: Any
    if fetch is fetch_binance_ratio:
        body = [
            {"longAccount": "0.6", "shortAccount": "0.4", "timestamp": millis(t)} for t in hours
        ]
    else:
        rows = [{"buyRatio": "0.6", "sellRatio": "0.4", "timestamp": str(millis(t))} for t in hours]
        body = {"retCode": 0, "result": {"list": rows, "nextPageCursor": ""}}
    assert [p.ts for p in fetch(answering(body).transport, START, NOW, NOW)] == [at(13)]


class Trickle(httpx.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        for _ in range(1000):
            await asyncio.sleep(0.01)
            yield b" "


async def slow_headers(_: httpx.Request) -> httpx.Response:
    await asyncio.sleep(60)
    return httpx.Response(200, json=[])


async def slow_body(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, stream=Trickle())


@pytest.mark.parametrize("answer", [slow_headers, slow_body])
def test_the_deadline_is_on_the_whole_request(
    answer: Callable[[httpx.Request], Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sources, "DEADLINE", 0.05)
    with pytest.raises(SourceError) as failed:
        fetch_binance_ratio(httpx.MockTransport(answer), START, NOW, NOW)
    assert failed.value.kind is ContextSourceError.UNREACHABLE
    assert failed.value.detail == "answer too slow"
