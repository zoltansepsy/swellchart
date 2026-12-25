"""A round of reading: one source that fails never stops the others."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from email.utils import format_datetime
from typing import Any

import httpx
import pytest
from psycopg import errors

from swellchart.domain import ContextSourceError, NewsSource
from swellchart.news.clean import clean_item
from swellchart.news.job import NewsJob
from swellchart.news.model import SourceState
from swellchart.news.sources import SOURCES
from swellchart.news.store import MemoryNewsStore
from tests.news_fakes import NOW, Clock, Site, all_fixtures, answer, rss

CD, SEC = NewsSource.COINDESK, NewsSource.SEC
MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)


def make(site: Site, store: MemoryNewsStore, clock: Clock) -> NewsJob:
    return NewsJob(store, transport=site.transport(), clock=clock)


def test_a_first_round() -> None:
    site, store = all_fixtures(), MemoryNewsStore()
    report = make(site, store, Clock()).run()
    assert (report.asked, report.failed) == (len(SOURCES), 0)
    assert report.new == len(store.stored) == 14
    assert not any(r.live for r in store.stored)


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
    assert (len(store.stored), store.sources[CD].etag) == (1, '"good"')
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


def test_the_warning_for_left_out_items_is_for_a_change(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="swellchart.worker")
    items = [("a", "Bitcoin one"), ("b", "Bitcoin two")]
    half = rss(*items).replace(b"https://coindesk.com/a<", b"https://other.example/x<")
    site, store, clock = Site(), MemoryNewsStore(), Clock()
    feeds = (half, half, rss(*items), half)
    site.give(CD, *[lambda _, body=body: answer(200, body) for body in feeds])
    job = NewsJob(store, transport=site.transport(), clock=clock, sources=SOURCES[:1])
    for _ in feeds:
        job.run()
        clock.forward(minutes=5)
    levels = [r.levelno for r in caplog.records if "left out" in r.getMessage()]
    assert levels == [logging.WARNING, logging.INFO, logging.WARNING]


def _feed(*items: tuple[str, datetime]) -> bytes:
    """A feed of (key, time published) items."""
    body = "".join(
        f"<item><title>Bitcoin {key}</title><link>https://coindesk.com/{key}</link>"
        f"<guid>{key}</guid><pubDate>{format_datetime(at, usegmt=True)}</pubDate></item>"
        for key, at in items
    )
    return f'<rss version="2.0"><channel>{body}</channel></rss>'.encode()


def _ok(*items: tuple[str, datetime]) -> Any:
    body = _feed(*items)
    return lambda _: answer(200, body, ETag='"e"')


def _reader() -> tuple[Site, MemoryNewsStore, Clock, NewsJob]:
    site, store, clock = Site(), MemoryNewsStore(), Clock()
    job = NewsJob(store, transport=site.transport(), clock=clock, sources=SOURCES[:1])
    return site, store, clock, job


def _live(store: MemoryNewsStore) -> dict[str, bool]:
    return {r.key: r.live for r in store.stored}


OLD = ("old", NOW - HOUR)


def _published_before(at: datetime, *hours: int) -> list[tuple[str, datetime]]:
    return [(f"h{n}", at - n * HOUR) for n in hours]


@pytest.mark.parametrize("first_answer", [answer(304), _ok(OLD)], ids=["304", "old copy"])
def test_not_live_after_an_outage_that_ends_with_an_old_answer(first_answer: Any) -> None:
    site, store, clock, job = _reader()
    missed = _published_before(NOW + 10 * HOUR + 5 * MINUTE, 9, 6, 3)
    site.give(CD, _ok(OLD), first_answer, _ok(*missed, OLD))
    job.run()
    clock.forward(hours=10)
    assert job.run().failed == 0
    assert store.sources[CD].read_at == clock.now  # a good read, whatever it brought
    clock.forward(minutes=5)
    assert job.run().new == 3
    assert not any(_live(store).values())


def test_not_live_when_a_feed_that_stood_still_moves_on() -> None:
    site, store, clock, job = _reader()
    moved = _published_before(NOW + 10 * HOUR, 9, 6, 3)
    site.give(CD, *[_ok(OLD)] * 120, _ok(*moved, OLD))
    for _ in range(121):
        job.run()
        clock.forward(minutes=5)
    assert _live(store) == {"old": False, "h9": False, "h6": False, "h3": False}


def test_not_live_when_the_second_read_brings_the_current_copy() -> None:
    site, store, clock, job = _reader()
    site.give(CD, _ok(OLD), _ok(*_published_before(NOW, 3, 9), OLD))
    job.run()
    clock.forward(minutes=5)
    assert job.run().new == 2
    assert not any(_live(store).values())


def test_not_live_when_an_older_item_moves_up_into_the_feed() -> None:
    site, store, clock, job = _reader()
    moved_up = ("up", NOW + 23 * HOUR - 19 * HOUR)
    site.give(CD, _ok(OLD), _ok(OLD), _ok(moved_up))
    job.run()
    clock.forward(hours=23)
    job.run()
    clock.forward(minutes=5)
    assert job.run().new == 1
    assert not any(_live(store).values())


def test_not_live_when_two_workers_get_different_copies_on_a_first_read() -> None:
    class Unaware(MemoryNewsStore):
        """The second worker asked for the states before the first one had saved."""

        blind = False

        def states(self) -> dict[NewsSource, SourceState]:
            return {} if self.blind else super().states()

    site, store, clock = Site(), Unaware(), Clock()
    site.give(CD, _ok(OLD), _ok(*_published_before(NOW, 3, 9), OLD))
    first = NewsJob(store, transport=site.transport(), clock=clock, sources=SOURCES[:1])
    second = NewsJob(store, transport=site.transport(), clock=clock, sources=SOURCES[:1])
    first.run()
    clock.forward(seconds=2)
    store.blind = True
    assert second.run().new == 2
    assert not any(_live(store).values())
