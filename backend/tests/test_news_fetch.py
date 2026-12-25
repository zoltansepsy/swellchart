"""One request for one feed."""

from __future__ import annotations

import socket
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from threading import Event, Thread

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
        read_feed(SPEC, etag=etag, transport=asked.transport())
    assert len(asked.requests) == 1  # one request a try, whatever the answer
    return raised.value


def test_a_good_answer_and_its_conditions_sent_back() -> None:
    asked = site(answer(200, b"<rss/>", ETag='"v1"', Last_Modified="yesterday"), answer(304))
    got = read_feed(SPEC, transport=asked.transport())
    assert got is not None
    assert got == Fetched(b"<rss/>", '"v1"', "yesterday")
    assert "If-None-Match" not in asked.requests[0].headers
    again = read_feed(
        SPEC, etag=got.etag, last_modified=got.last_modified, transport=asked.transport()
    )
    assert again is None
    sent = asked.requests[1].headers
    assert (sent["If-None-Match"], sent["If-Modified-Since"]) == ('"v1"', "yesterday")


def test_long_conditions_are_dropped() -> None:
    asked = site(answer(200, b"x", ETag="e" * 301, Last_Modified="m" * 101))
    assert read_feed(SPEC, transport=asked.transport()) == Fetched(b"x", None, None)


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


class Trickle:
    """A loopback server that sends the start of an answer and then one byte at a time, forever.
    `MockTransport` cannot show this: no read ever times out."""

    def __init__(self, start: bytes) -> None:
        self.start = start
        self.closed = Event()  # set once the client has gone
        self.stop = Event()
        self.server = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.server.getsockname()[1]}/"
        self.thread = Thread(target=self._serve)
        self.thread.start()

    def _serve(self) -> None:
        connection, _ = self.server.accept()
        with connection:
            connection.recv(65536)
            connection.sendall(self.start)
            connection.settimeout(0.05)
            while not self.stop.is_set():
                try:
                    if connection.recv(1) == b"":
                        break
                except TimeoutError:
                    pass
                except OSError:
                    break
                try:
                    connection.sendall(b"0")
                except OSError:
                    break
            else:
                return
            self.closed.set()

    def end(self) -> None:
        self.stop.set()
        self.thread.join(5)
        self.server.close()


@pytest.mark.parametrize(
    "start",
    [
        b"HTTP/1.1 200 OK\r\nX-Slow: ",
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n",
    ],
    ids=["in a header", "in a chunk-size line"],
)
def test_the_deadline_covers_the_whole_request(
    start: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    server = Trickle(start)
    try:
        began = time.monotonic()
        with pytest.raises(SourceProblem) as raised:
            read_feed(replace(SPEC, url=server.url), deadline=0.5)
        assert time.monotonic() - began < 3
        assert (raised.value.error, raised.value.note) == (
            ContextSourceError.UNREACHABLE,
            "answer too slow",
        )
        assert server.closed.wait(2)  # the connection was closed, not left behind
    finally:
        server.end()
    assert not server.thread.is_alive()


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
    transport = asked.transport()
    read_feed(SPEC, transport=transport)
    read_feed(SPEC, transport=transport)
    for request in asked.requests:
        assert request.headers["User-Agent"] == fetch.USER_AGENT == "feed-reader/1.0"
        assert request.headers["Accept-Encoding"] == "identity"
        assert "rss+xml" in request.headers["Accept"]
        assert "cookie" not in request.headers
    assert new_client().follow_redirects is False
