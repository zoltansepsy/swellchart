"""Asking for the official schedule pages: one plain request each, under a name that says what it
is. A site that refuses it is not asked under another name."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial

import httpx

from swellchart.domain import ContextSourceError, ReleaseEvent
from swellchart.releases.model import CalendarError, Release
from swellchart.releases.pages import dates_without_time, parse_bls, parse_fed, rows_unread

USER_AGENT = "release-calendar/1.0"
# Sent to this host only: it asks automated clients for a contact.
CONTACT_HOST = "www.bls.gov"
MAX_BYTES = 2_000_000
TIMEOUT_SECONDS = 30.0

_REFUSED = frozenset({401, 403, 451})
_GONE = frozenset({404, 410})


@dataclass(frozen=True, slots=True)
class Source:
    event: ReleaseEvent
    url: str
    parse: Callable[[str, datetime], list[Release]]
    # What a page that could be read holds but was not stored: rows with a time that are not
    # understood, and dates with no time.
    unread: Callable[[str], list[str]] = lambda text: []
    undated: Callable[[str], list[str]] = lambda text: []


def _bls(event: ReleaseEvent, page: str) -> Source:
    return Source(
        event,
        f"https://{CONTACT_HOST}/schedule/news_release/{page}",
        partial(_parse_bls, event),
        rows_unread,
        dates_without_time,
    )


def _parse_bls(event: ReleaseEvent, text: str, now: datetime) -> list[Release]:
    return parse_bls(text, event, now)


SOURCES: tuple[Source, ...] = (
    Source(
        ReleaseEvent.FOMC_STATEMENT,
        "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
        parse_fed,
    ),
    _bls(ReleaseEvent.CPI, "cpi.htm"),
    _bls(ReleaseEvent.JOBS_REPORT, "empsit.htm"),
)


def make_client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=False)


def read_page(client: httpx.Client, url: str, contact: str | None) -> str:
    agent = USER_AGENT
    if contact and httpx.URL(url).host == CONTACT_HOST:
        agent = f"{USER_AGENT} ({contact})"
    try:
        with client.stream(
            "GET", url, headers={"User-Agent": agent}, follow_redirects=False
        ) as response:
            _check(response.status_code)
            body = bytearray()
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise CalendarError(ContextSourceError.CHANGED, "the page is too large")
            encoding = response.charset_encoding or "utf-8"
    except httpx.HTTPError as exc:
        raise CalendarError(ContextSourceError.UNREACHABLE, type(exc).__name__) from exc
    try:
        return body.decode(encoding, errors="replace")
    except LookupError:  # an encoding Python does not know
        return body.decode("utf-8", errors="replace")


def _check(status: int) -> None:
    if status == 200:
        return
    if status in _REFUSED:
        kind = ContextSourceError.REFUSED
    elif status in _GONE or 300 <= status < 400:
        kind = ContextSourceError.CHANGED
    else:
        kind = ContextSourceError.UNREACHABLE
    raise CalendarError(kind, f"HTTP {status}")
