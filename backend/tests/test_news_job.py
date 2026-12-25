"""A round of reading: one source that fails never stops the others."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import httpx
import pytest
from psycopg import errors

from swellchart.domain import ContextSourceError, NewsSource
from swellchart.news.clean import clean_item
from swellchart.news.job import NewsJob
from swellchart.news.sources import SOURCES
from swellchart.news.store import MemoryNewsStore
from tests.news_fakes import NOW, Clock, Site, all_fixtures, answer, rss

CD, SEC = NewsSource.COINDESK, NewsSource.SEC
MINUTE = timedelta(minutes=1)


def make(site: Site, store: MemoryNewsStore, clock: Clock) -> NewsJob:
    return NewsJob(store, transport=site.transport(), clock=clock)


def test_a_first_round() -> None:
    site, store = all_fixtures(), MemoryNewsStore()
    report = make(site, store, Clock()).run()
    assert (report.asked, report.failed) == (len(SOURCES), 0)
    assert report.new == len(store.headlines) == 14
    assert not any(r.live for r in store.headlines)


def _timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("x", request=request)


FAILURES: dict[str, tuple[Any, ContextSourceError]] = {
    "refused": (answer(403), ContextSourceError.REFUSED),
    "server": (answer(500), ContextSourceError.UNREACHABLE),
    "timeout": (_timeout, ContextSourceError.UNREACHABLE),
    "html": (
        lambda r: answer(200, b"<!DOCTYPE html><html></html>"),
        ContextSourceError.CHANGED,
    ),
    "empty feed": (lambda r: answer(200, rss()), ContextSourceError.CHANGED),
    "compressed": (answer(200, b"x", Content_Encoding="br"), ContextSourceError.CHANGED),
}


@pytest.mark.parametrize(("given", "error"), FAILURES.values(), ids=FAILURES)
def test_one_failing_source_does_not_stop_the_others(given: Any, error: ContextSourceError) -> None:
    site, store = all_fixtures(), MemoryNewsStore()
    site.give(CD, given)
    report = make(site, store, Clock()).run()
    assert (report.asked, report.failed) == (7, 1)
    assert report.new == 12
    assert store.sources[CD].error is error
    assert store.sources[SEC].error is None


def test_a_broken_feed_keeps_the_old_headlines_and_its_etag_is_not_stored() -> None:
    site, store, clock = Site(), MemoryNewsStore(), Clock()
    site.give(
        CD,
        answer(200, rss(("a", "Bitcoin one")), ETag='"good"'),
        answer(200, b"<rss", ETag='"broken"'),
        answer(304),
    )
    job = NewsJob(store, transport=site.transport(), clock=clock, sources=SOURCES[:1])
    job.run()
    clock.forward(minutes=5)
    assert job.run().failed == 1
    assert (len(store.headlines), store.sources[CD].etag) == (1, '"good"')
    clock.forward(minutes=5)
    job.run()
    assert site.requests[-1].headers["If-None-Match"] == '"good"'
    state = store.sources[CD]
    assert (state.failures, state.error, state.read_at) == (0, None, clock.now)


def test_not_due_is_not_asked_also_after_a_restart() -> None:
    site, store, clock = all_fixtures(), MemoryNewsStore(), Clock()
    make(site, store, clock).run()
    assert make(site, store, clock).run().asked == 0
    clock.forward(minutes=4, seconds=30)
    assert make(site, store, clock).run().asked == 0
    clock.forward(seconds=15)  # within the slack of the 5-minute sources
    assert make(site, store, clock).run().asked == 5
    assert (site.asked(CD), site.asked(SEC)) == (2, 1)


def test_failures_wait_longer_and_longer() -> None:
    site, store, clock = Site(), MemoryNewsStore(), Clock()
    site.give(CD, answer(500))
    job = NewsJob(store, transport=site.transport(), clock=clock, sources=SOURCES[:1])
    waits = []
    for _ in range(6):
        job.run()
        state = store.sources[CD]
        waits.append((state.next_try_at - clock.now) / MINUTE)
        clock.now = state.next_try_at
    assert waits == [5, 10, 20, 40, 60, 60]
    assert store.sources[CD].failures == 6


def test_one_warning_per_kind_and_no_headline_in_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="swellchart.worker")
    site, store, clock = Site(), MemoryNewsStore(), Clock()
    secret = "Bitcoin does something memorable"
    site.give(
        CD,
        answer(403),
        answer(403),
        answer(500),
        answer(200, rss(("a", secret))),
    )
    job = NewsJob(store, transport=site.transport(), clock=clock, sources=SOURCES[:1])
    for _ in range(4):
        job.run()
        clock.forward(days=2)
    warned = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warned) == 2
    assert warned[0] == "news: coindesk could not be read (refused: HTTP 403); next try 13:00"
    assert "news: coindesk is read again" in caplog.text
    assert secret not in caplog.text


def test_an_unexpected_error_is_counted(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real = clean_item

    def broken(raw: Any, spec: Any) -> Any:
        if spec.key is CD:
            raise KeyError("bug")
        return real(raw, spec)

    monkeypatch.setattr("swellchart.news.job.clean_item", broken)
    site, store = all_fixtures(), MemoryNewsStore()
    report = make(site, store, Clock()).run()
    assert (report.asked, report.failed) == (7, 1)
    state = store.sources[CD]
    assert (state.error, state.error_note) == (ContextSourceError.CHANGED, "unexpected error")
    assert state.next_try_at == NOW + 5 * MINUTE
    assert "news: coindesk: unexpected error" in caplog.text


def test_a_database_error_does_not_stop_the_next_source(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Failing(MemoryNewsStore):
        def save_read(self, source: NewsSource, *args: Any, **kwargs: Any) -> int:
            if source is CD:
                raise errors.OperationalError("the row with its text")
            return super().save_read(source, *args, **kwargs)

    site, store = all_fixtures(), Failing()
    report = make(site, store, Clock()).run()
    assert (report.asked, report.failed, report.new) == (7, 1, 12)
    assert "news: coindesk: OperationalError" in caplog.text
    assert "the row with its text" not in caplog.text


def test_a_database_error_waits_longer_each_time() -> None:
    class Failing(MemoryNewsStore):
        def save_read(self, source: NewsSource, *args: Any, **kwargs: Any) -> int:
            raise errors.CheckViolation("no")

    site, store, clock = all_fixtures(), Failing(), Clock()
    job = NewsJob(store, transport=site.transport(), clock=clock, sources=SOURCES[:1])
    for _ in range(60):  # an hour of minute ticks, a 5-minute source
        job.run()
        clock.forward(minutes=1)
    assert site.asked(CD) == 4  # at 0, 5, 15 and 35 minutes


@pytest.mark.parametrize(("foreign", "level"), [(1, logging.INFO), (14, logging.WARNING)])
def test_items_left_out_are_counted(
    foreign: int, level: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="swellchart.worker")
    items = [(f"a{n}", f"Bitcoin {n}") for n in range(15)]
    body = rss(*items)
    for guid, _ in items[:foreign]:
        body = body.replace(f"https://coindesk.com/{guid}<".encode(), b"https://other.example/x<")
    site, store = Site(), MemoryNewsStore()
    site.give(CD, answer(200, body))
    report = NewsJob(store, transport=site.transport(), clock=Clock(), sources=SOURCES[:1]).run()
    assert (report.new, report.left_out, report.failed) == (15 - foreign, foreign, 0)
    [record] = [r for r in caplog.records if "left out" in r.getMessage()]
    assert record.levelno == level
    assert f"{foreign} of 15 items left out" in record.getMessage()
