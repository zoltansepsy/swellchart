"""Feed text, links and times are untrusted."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

import pytest

from swellchart.domain import NewsSource
from swellchart.news.clean import clean_item, plain_text, read_time, safe_link
from swellchart.news.feeds import MAX_FIELD, RawItem, parse_feed
from tests.news_fakes import feed_bytes, spec

TEXTS = [
    ("<p>A <b>bold</b> move</p>", "A bold move"),
    ("Bitcoin<script>alert(1)</script> up<style>p{}</style>", "Bitcoin up"),
    ("&lt;b&gt; stays", "<b> stays"),
    ("Bitcoin < $50K", "Bitcoin < $50K"),
    ("AT&amp;T  and\n\ttabs", "AT&T and tabs"),
    ("a\x00b​c‮d﻿e fg", "a bcde fg"),
    ("  ", ""),
    ("<![x broken", ""),
]


@pytest.mark.parametrize(("raw", "clean"), TEXTS)
def test_plain_text(raw: str, clean: str) -> None:
    assert plain_text(raw, 300) == clean


def test_plain_text_is_cut() -> None:
    assert plain_text("a" * 301, 300) == "a" * 299 + "…"
    assert plain_text("a" * 300, 300) == "a" * 300


@pytest.mark.parametrize(
    "link",
    [
        "javascript:alert(1)",
        "data:text/html,<b>",
        "//coindesk.com/a",
        "/a",
        "ftp://coindesk.com/a",
        "https://user@coindesk.com/a",
        "https://user:pw@coindesk.com/a",
        "https://other.com/a",
        "https://evilcoindesk.com/a",
        "https://coindesk.com.evil.com/a",
        "https://evil.com%2f.coindesk.com/a",
        "https://coindesk.com:port/a",
        "https://evil.com\\@coindesk.com/a",
        "https://coindesk.com/a b",
        "https://coindesk.com/a\x01",
        "https://[coindesk.com/a",
        "https://coindesk.com/" + "a" * 2000,
        "",
    ],
)
def test_bad_links(link: str) -> None:
    assert safe_link(link, "coindesk.com") is None


def test_good_links() -> None:
    for link in ("https://coindesk.com/a?b=1#c", "http://www.coindesk.com/a"):
        assert safe_link(f"  {link} ", "coindesk.com") == link
    assert safe_link("HTTPS://coindesk.com/a", "coindesk.com") == "https://coindesk.com/a"


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


@pytest.mark.parametrize(
    ("raw", "at"),
    [
        ("Fri, 25 Dec 2026 11:40:00 GMT", utc(2026, 12, 25, 11, 40)),
        ("Tue, 22 Dec 2026 16:30:00 -0500", utc(2026, 12, 22, 21, 30)),
        ("Wed, 23 Dec 2026 08:30:00 EST", utc(2026, 12, 23, 13, 30)),
        ("Thu, 8 Oct 2026 08:30:00 EDT", utc(2026, 10, 8, 12, 30)),
        ("2026-12-24T03:10:00-08:00", utc(2026, 12, 24, 11, 10)),
        ("2026-12-24T03:10:00Z", utc(2026, 12, 24, 3, 10)),
        ("2026-12-24T03:10:00", None),  # no zone
        ("Fri, 25 Dec 2026 11:40:00 -0000", utc(2026, 12, 25, 11, 40)),
        ("2030-01-01T00:00:00Z", utc(2030, 1, 1)),  # in the future: kept as given
        ("Fri, 25 Dec 2026 11:40:00 CET", None),
        ("Tue, 1 Jan 1980 00:00:00 GMT", None),
        ("9999-12-31T23:59:59-08:00", None),
        # An offset with a colon is an offset, not no zone.
        ("Fri, 25 Dec 2026 10:00:00 -05:00", utc(2026, 12, 25, 15)),
        ("Fri, 25 Dec 2026 10:00:00 +09:00", utc(2026, 12, 25, 1)),
        ("Fri, 25 Dec 2026 1:30 PM -0500", utc(2026, 12, 25, 18, 30)),
        ("Fri, 25 Dec 2026 12:05 AM GMT", utc(2026, 12, 25, 0, 5)),
        ("Fri, 25 Dec 2026 13:30 PM GMT", None),
        ("Fri, 25 Dec 2026 1:30 p.m. GMT", None),
        ("Fri, 25 Dec 2026 10:00:00 GMT+2", None),
        ("Fri, 25 Dec 2026 10:00:00 GMT +2", None),
        ("Fri, 25 Dec 2026 10:00:00 +2", None),
        ("Fri, 25 Dec 2026 10:00:00 +9900", None),
        ("Fri, 25 Dec 2026 10:00:00 (EST)", None),
        ("Fri, 25 Dec 2026 10:00:00 Eastern Standard Time", None),
        ("Fri, 25 Dec 2026 10:00:00", None),
        ("Thu, 25 Dec 2026 10:00:00 GMT", None),  # it was a Friday
        ("Someday, 25 Dec 2026 10:00:00 GMT", None),
        ("Friday, 25-Dec-2026 10:00:00 GMT", utc(2026, 12, 25, 10)),
        ("25 Dec 2026 10:00:00 GMT", utc(2026, 12, 25, 10)),
        ("Wed, 8 Jul 2026 08:30:00 EST", utc(2026, 7, 8, 13, 30)),  # as written
        # The weekday is that of the date as written, not of the date in UTC.
        ("Fri, 25 Dec 2026 23:00:00 -0500", utc(2026, 12, 26, 4)),
        ("Fri, 25 Dec 2026 10:00:00 UT", utc(2026, 12, 25, 10)),
        ("2026-12-25 10:00:00+09:00", utc(2026, 12, 25, 1)),
        ("2026-12-25T10:00:00.123Z", utc(2026, 12, 25, 10)),
        ("2026-12-25T10:00:00 CET", None),
        ("2026-12-25", None),  # no clock time
        ("25 Dec 26 10:00 GMT", None),
        ("Fri, 30 Feb 2027 10:00:00 GMT", None),
        ("yesterday", None),
        ("", None),
        (None, None),
    ],
)
def test_times(raw: str | None, at: datetime | None) -> None:
    assert read_time(raw) == at


def raw_item(**changes: str) -> RawItem:
    fields = {
        "key": "k",
        "title": "A title",
        "link": "https://coindesk.com/a",
        "published": "",
        "summary": "",
    }
    return RawItem(**{**fields, **changes})


def test_an_item() -> None:
    source = spec(NewsSource.COINDESK)
    assert clean_item(raw_item(title=""), source) is None
    assert clean_item(raw_item(title="<p></p>"), source) is None
    assert clean_item(raw_item(link="javascript:x"), source) is None
    same = clean_item(raw_item(summary="<p>A title</p>"), source)
    assert same is not None
    assert same.summary is None
    no_id = clean_item(raw_item(key=""), source)
    assert no_id is not None
    assert no_id.key == "https://coindesk.com/a"
    long = clean_item(raw_item(key="g" * 500, summary="s" * 500), source)
    assert long is not None
    assert long.key == "sha256:" + hashlib.sha256(b"g" * 500).hexdigest()
    assert long.summary == "s" * 299 + "…"


@pytest.mark.parametrize(("source", "kept"), [(NewsSource.COINDESK, False), (NewsSource.SEC, True)])
def test_a_description_that_reaches_the_raw_cut_is_too_long(source: NewsSource, kept: bool) -> None:
    link = "https://coindesk.com/a" if source is NewsSource.COINDESK else "https://sec.gov/a"
    markup = ("A short start " + "<br>" * 6000)[:MAX_FIELD]  # as the feed reader cuts it
    found = clean_item(raw_item(link=link, summary=markup), spec(source))
    assert found is not None
    assert (found.summary is not None) is kept


def test_a_source_without_summaries() -> None:
    raw = raw_item(link="https://status.coinbase.com/incidents/a", summary="A log")
    found = clean_item(raw, spec(NewsSource.COINBASE_STATUS))
    assert found is not None
    assert found.summary is None


def test_the_hostile_feed() -> None:
    source = spec(NewsSource.COINDESK)
    items = [
        c for r in parse_feed(feed_bytes("hostile")) if (c := clean_item(r, source)) is not None
    ]
    assert [i.link.rsplit("/", 1)[1] for i in items] == ["ok-markup", "long", "bidi"]
    markup, long, bidi = items
    assert (markup.title, markup.summary) == ("Bitcoin moves", "click here")
    assert len(long.title) == 300
    assert long.summary is None  # a description this long is not a summary
    assert long.key.startswith("sha256:")
    assert bidi.title == "Bitcoin reversed"


@pytest.mark.parametrize(("source", "kept"), [(NewsSource.COINDESK, False), (NewsSource.SEC, True)])
def test_a_description_that_is_an_article_is_not_stored(source: NewsSource, kept: bool) -> None:
    link = "https://coindesk.com/a" if source is NewsSource.COINDESK else "https://sec.gov/a"
    article = clean_item(raw_item(link=link, summary="<p>word </p>" * 200), spec(source))
    assert article is not None
    assert (article.summary is not None) is kept
    short = clean_item(raw_item(link=link, summary="s" * 600), spec(source))
    assert short is not None
    assert short.summary == "s" * 299 + "…"
