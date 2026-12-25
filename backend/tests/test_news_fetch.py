"""One request for one feed."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from swellchart.domain import ContextSourceError, NewsSource
from swellchart.news import fetch
from swellchart.news.fetch import Fetched, SourceProblem, new_client, read_feed
from tests.news_fakes import Chunks, Site, answer, spec

SPEC = spec(NewsSource.SEC)


def site(*answers: object) -> Site:
    found = Site()
    found.give(SPEC.key, *answers)
    return found


def problem(*answers: object, etag: str | None = None) -> SourceProblem:
    asked = site(*answers)
    with pytest.raises(SourceProblem) as raised:
        read_feed(asked.client(), SPEC, etag=etag)
    assert len(asked.requests) == 1  # one request a try, whatever the answer
    return raised.value


def test_a_good_answer_and_its_conditions_sent_back() -> None:
    asked = site(answer(200, b"<rss/>", ETag='"v1"', Last_Modified="yesterday"), answer(304))
    client = asked.client()
    got = read_feed(client, SPEC)
    assert got == Fetched(b"<rss/>", '"v1"', "yesterday")
    assert "If-None-Match" not in asked.requests[0].headers
    assert read_feed(client, SPEC, etag=got.etag, last_modified=got.last_modified) is None
    sent = asked.requests[1].headers
    assert (sent["If-None-Match"], sent["If-Modified-Since"]) == ('"v1"', "yesterday")


def test_long_conditions_are_dropped() -> None:
    got = read_feed(site(answer(200, b"x", ETag="e" * 301, Last_Modified="m" * 101)).client(), SPEC)
    assert got == Fetched(b"x", None, None)


def test_304_without_a_condition() -> None:
    assert problem(answer(304)).error is ContextSourceError.CHANGED


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, ContextSourceError.REFUSED),
        (403, ContextSourceError.REFUSED),
        (451, ContextSourceError.REFUSED),
        (301, ContextSourceError.CHANGED),
        (404, ContextSourceError.CHANGED),
        (410, ContextSourceError.CHANGED),
        (429, ContextSourceError.UNREACHABLE),
        (503, ContextSourceError.UNREACHABLE),
        (400, ContextSourceError.UNREACHABLE),
    ],
)
def test_status(status: int, error: ContextSourceError) -> None:
    found = problem(answer(status, Location="https://elsewhere.example/"))
    assert (found.error, found.note) == (error, f"HTTP {status}")


def test_network_errors() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("text from the network", request=request)

    found = problem(refuse)
    assert (found.error, found.note) == (ContextSourceError.UNREACHABLE, "ConnectTimeout")


def test_a_compressed_answer_is_not_unpacked() -> None:
    found = problem(answer(200, b"\x1f\x8b", Content_Encoding="gzip"))
    assert (found.error, found.note) == (
        ContextSourceError.CHANGED,
        "compressed although not asked",
    )


def test_over_the_size_limit_stops_early() -> None:
    body = Chunks([b"a" * 100_000] * 1000)
    found = problem(httpx.Response(200, stream=body))
    assert (found.error, found.note) == (ContextSourceError.CHANGED, "over 2 MB")
    assert body.read == 21


def test_a_slow_answer_hits_the_deadline() -> None:
    clock = [0.0]

    def tick() -> None:
        clock[0] += 9

    body = Chunks([b"a"] * 100, tick)
    with pytest.raises(SourceProblem) as raised:
        read_feed(site(httpx.Response(200, stream=body)).client(), SPEC, monotonic=lambda: clock[0])
    assert raised.value.error is ContextSourceError.UNREACHABLE
    assert body.read == 3


def test_retry_after() -> None:
    def wait(value: str) -> timedelta | None:
        return problem(answer(429, Retry_After=value)).retry_after

    assert wait("120") == timedelta(minutes=2)
    assert wait("9" * 30) == timedelta(days=7)
    in_an_hour = wait(format_datetime(datetime.now(UTC) + timedelta(hours=1), usegmt=True))
    assert in_an_hour is not None
    assert timedelta(minutes=59) < in_an_hour <= timedelta(hours=1)
    for nonsense in ("soon", "-5", "", "Wed, 9 Dec 2020 19:00:00 GMT"):
        assert wait(nonsense) is None


def test_the_request_says_nothing_about_us_and_keeps_no_cookie() -> None:
    asked = site(lambda _: answer(200, b"x", Set_Cookie="id=42; Path=/"))
    with new_client() as real:
        assert real.follow_redirects is False
        client = httpx.Client(transport=httpx.MockTransport(asked.handle), headers=real.headers)
    read_feed(client, SPEC)
    read_feed(client, SPEC)
    for request in asked.requests:
        assert request.headers["User-Agent"] == fetch.USER_AGENT == "feed-reader/1.0"
        assert request.headers["Accept-Encoding"] == "identity"
        assert "rss+xml" in request.headers["Accept"]
        assert "cookie" not in request.headers
