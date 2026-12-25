"""Fakes for the news tests: a feed site behind `httpx.MockTransport`, a clock, and items. No test
reaches the network."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import httpx

from swellchart.domain import NewsSource
from swellchart.news.model import FeedItem
from swellchart.news.sources import SOURCES, SourceSpec, spec_of

FEEDS = Path(__file__).parent / "feeds"
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def feed_bytes(name: str) -> bytes:
    return (FEEDS / f"{name}.xml").read_bytes()


def spec(source: NewsSource) -> SourceSpec:
    found = spec_of(source)
    assert found is not None
    return found


def item(
    key: str,
    title: str = "Bitcoin does something",
    *,
    published: datetime | None = NOW,
    link: str = "https://coindesk.com/a",
    summary: str | None = None,
) -> FeedItem:
    return FeedItem(key, title, link, published, summary)


def rss(*items: tuple[str, str], host: str = "coindesk.com") -> bytes:
    """A small feed of (guid, title) items."""
    body = "".join(
        f"<item><title>{escape(title)}</title><link>https://{host}/{guid}</link>"
        f"<guid>{guid}</guid><pubDate>Fri, 25 Dec 2026 11:00:00 GMT</pubDate></item>"
        for guid, title in items
    )
    return f'<rss version="2.0"><channel>{body}</channel></rss>'.encode()


class Chunks(httpx.SyncByteStream):
    """A body that is read as it is asked for, so that `iter_raw` works as it does on the wire."""

    def __init__(self, chunks: list[bytes], each: Callable[[], None] | None = None) -> None:
        self.chunks = chunks
        self.each = each
        self.read = 0

    def __iter__(self) -> Iterator[bytes]:
        for chunk in self.chunks:
            if self.each:
                self.each()
            self.read += 1
            yield chunk


def answer(status: int = 200, body: bytes = b"", **headers: str) -> httpx.Response:
    named = {k.replace("_", "-"): v for k, v in headers.items()}
    return httpx.Response(status, headers=named, stream=Chunks([body] if body else []))


@dataclass
class Site:
    """Answers each URL with its queued answers, the last one again and again."""

    answers: dict[str, list[Any]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def give(self, source: NewsSource, *answers: Any) -> None:
        """An answer is a response, or a function of the request that makes or raises one."""
        self.answers[spec(source).url] = list(answers)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        queue = self.answers[str(request.url)]
        found = queue.pop(0) if len(queue) > 1 else queue[0]
        made = found(request) if callable(found) else found
        assert isinstance(made, httpx.Response)
        return made

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle), follow_redirects=False)

    def asked(self, source: NewsSource) -> int:
        url = spec(source).url
        return sum(str(r.url) == url for r in self.requests)


@dataclass
class Clock:
    now: datetime = NOW

    def __call__(self) -> datetime:
        return self.now

    def forward(self, **by: float) -> datetime:
        self.now += timedelta(**by)
        return self.now


def all_fixtures() -> Site:
    """A site where every source answers with its fixture."""
    site = Site()
    for s in SOURCES:
        body = feed_bytes(s.key.value)
        site.give(s.key, lambda _request, body=body: answer(200, body))
    return site
