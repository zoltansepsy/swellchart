"""One polite request for one feed: conditional, bounded in size and time, no cookies, no
redirects, and a User-Agent that says nothing about who runs this. A refusal is final for that
try: no second User-Agent, no mirror, no scraping.

The time limit is on the whole request. A read timeout alone restarts with every byte, so a site
that trickles its headers would hold the job for good; the request therefore runs on its own event
loop, which can cancel it wherever it waits."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx

from swellchart.domain import ContextSourceError
from swellchart.news.sources import SourceSpec

USER_AGENT = "feed-reader/1.0"
ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.1"
MAX_BYTES = 2_000_000
DEADLINE = 20.0  # seconds for one answer, from the first byte sent to the last received
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
MAX_ETAG, MAX_LAST_MODIFIED = 300, 100
MAX_RETRY_AFTER = 7 * 24 * 3600


class SourceProblem(Exception):  # noqa: N818
    """A read that failed. The note is ours: never text from the site."""

    def __init__(
        self, error: ContextSourceError, note: str, retry_after: timedelta | None = None
    ) -> None:
        super().__init__(note)
        self.error = error
        self.note = note[:200]
        self.retry_after = retry_after


@dataclass(frozen=True, slots=True)
class Fetched:
    body: bytes
    etag: str | None
    last_modified: str | None


def new_client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    """A client for one request: it holds no cookie from before, so a site cannot know us again."""
    return httpx.AsyncClient(
        transport=transport,
        timeout=TIMEOUT,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT, "Accept": ACCEPT, "Accept-Encoding": "identity"},
    )


def _retry_after(value: str | None) -> timedelta | None:
    """Whole seconds or an HTTP date; anything else is ignored."""
    text = (value or "").strip()
    if text.isascii() and text.isdigit():
        return timedelta(seconds=min(int(text[:12]), MAX_RETRY_AFTER))
    try:
        wait = parsedate_to_datetime(text) - datetime.now(UTC)
    except (ValueError, TypeError, IndexError, OverflowError):
        return None
    return min(wait, timedelta(seconds=MAX_RETRY_AFTER)) if wait > timedelta(0) else None


def _kept(value: str | None, limit: int) -> str | None:
    """A condition to send back, if it is one that can be sent."""
    if value and len(value) <= limit and value.isascii() and value.isprintable():
        return value
    return None


def _refusal(response: httpx.Response) -> SourceProblem:
    status = response.status_code
    if status in (401, 403, 451):
        error = ContextSourceError.REFUSED
    elif 300 <= status < 400 or status in (404, 410):
        error = ContextSourceError.CHANGED
    else:  # 429, 5xx and anything unforeseen
        error = ContextSourceError.UNREACHABLE
    return SourceProblem(error, f"HTTP {status}", _retry_after(response.headers.get("Retry-After")))


async def _answer(response: httpx.Response, *, conditional: bool) -> Fetched | None:
    if response.status_code == 304:
        if conditional:
            return None
        raise SourceProblem(ContextSourceError.CHANGED, "HTTP 304 without a condition")
    if response.status_code != 200:
        raise _refusal(response)
    encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
    if encoding not in ("", "identity"):  # so there is no decompression bomb
        raise SourceProblem(ContextSourceError.CHANGED, "compressed although not asked")
    chunks, size = [], 0
    # The raw bytes: `aiter_bytes` would unpack a compressed answer.
    async for chunk in response.aiter_raw():
        size += len(chunk)
        if size > MAX_BYTES:
            raise SourceProblem(ContextSourceError.CHANGED, "over 2 MB")
        chunks.append(chunk)
    return Fetched(
        b"".join(chunks),
        _kept(response.headers.get("ETag"), MAX_ETAG),
        _kept(response.headers.get("Last-Modified"), MAX_LAST_MODIFIED),
    )


async def _request(
    url: str,
    headers: dict[str, str],
    deadline: float,
    transport: httpx.AsyncBaseTransport | None,
) -> Fetched | None:
    async with new_client(transport) as client:
        # Leaving the blocks on a timeout closes the connection.
        async with asyncio.timeout(deadline):
            async with client.stream("GET", url, headers=headers) as response:
                return await _answer(response, conditional=bool(headers))


def read_feed(
    spec: SourceSpec,
    *,
    etag: str | None = None,
    last_modified: str | None = None,
    deadline: float = DEADLINE,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Fetched | None:
    """The feed, or None when it has not changed. Raises `SourceProblem`."""
    headers = {}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    try:
        return asyncio.run(_request(spec.url, headers, deadline, transport))
    except TimeoutError as exc:
        raise SourceProblem(ContextSourceError.UNREACHABLE, "answer too slow") from exc
    except httpx.HTTPError as exc:
        raise SourceProblem(ContextSourceError.UNREACHABLE, type(exc).__name__) from exc
