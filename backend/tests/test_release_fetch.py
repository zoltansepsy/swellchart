"""Asking for a schedule page. No test uses the network."""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from swellchart.domain import ContextSourceError, ReleaseEvent
from swellchart.releases.fetch import MAX_BYTES, SOURCES, make_client, read_page
from swellchart.releases.model import CalendarError

FED, CPI, JOBS = (s.url for s in SOURCES)


class Site:
    def __init__(self, answer: Callable[[httpx.Request], httpx.Response]) -> None:
        self.asked: list[httpx.Request] = []
        self.answer = answer
        self.client = httpx.Client(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        return self.answer(request)


def status(code: int) -> Site:
    return Site(lambda _: httpx.Response(code, text="page"))


def test_the_three_pages() -> None:
    assert [s.event for s in SOURCES] == list(ReleaseEvent)
    assert [s.url for s in SOURCES] == [
        "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
        "https://www.bls.gov/schedule/news_release/cpi.htm",
        "https://www.bls.gov/schedule/news_release/empsit.htm",
    ]


def test_a_page_is_read_once_under_a_plain_name() -> None:
    site = status(200)
    assert read_page(site.client, FED, None) == "page"
    [request] = site.asked
    assert (request.method, str(request.url)) == ("GET", FED)
    assert request.headers["user-agent"] == "release-calendar/1.0"


def test_the_contact_goes_to_the_statistics_site_only() -> None:
    site = status(200)
    for url in (FED, CPI, JOBS):
        read_page(site.client, url, "ops@example.com")
    assert [r.headers["user-agent"] for r in site.asked] == [
        "release-calendar/1.0",
        "release-calendar/1.0 (ops@example.com)",
        "release-calendar/1.0 (ops@example.com)",
    ]


@pytest.mark.parametrize(
    ("code", "kind"),
    [
        (301, ContextSourceError.CHANGED),
        (403, ContextSourceError.REFUSED),
        (401, ContextSourceError.REFUSED),
        (404, ContextSourceError.CHANGED),
        (410, ContextSourceError.CHANGED),
        (429, ContextSourceError.UNREACHABLE),
        (451, ContextSourceError.REFUSED),
        (503, ContextSourceError.UNREACHABLE),
    ],
)
def test_what_a_status_means(code: int, kind: ContextSourceError) -> None:
    site = status(code)
    with pytest.raises(CalendarError) as caught:
        read_page(site.client, CPI, None)
    assert caught.value.kind is kind
    assert len(site.asked) == 1


def test_a_redirect_is_not_followed() -> None:
    site = Site(lambda _: httpx.Response(302, headers={"location": "https://elsewhere.invalid/"}))
    with pytest.raises(CalendarError):
        read_page(site.client, FED, None)
    assert len(site.asked) == 1
    with make_client() as client:
        assert not client.follow_redirects


def test_a_timeout_is_unreachable() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("too slow", request=request)

    with pytest.raises(CalendarError) as caught:
        read_page(Site(fail).client, FED, None)
    assert caught.value.kind is ContextSourceError.UNREACHABLE


def test_a_page_over_the_limit_is_not_read() -> None:
    site = Site(lambda _: httpx.Response(200, content=b"x" * (MAX_BYTES + 1)))
    with pytest.raises(CalendarError) as caught:
        read_page(site.client, FED, None)
    assert caught.value.kind is ContextSourceError.CHANGED
