"""Reading RSS and Atom: the fixtures, what is never kept, and what is refused."""

from __future__ import annotations

import time

import pytest

from swellchart.news.feeds import MAX_FIELD, MAX_ITEMS, FeedUnreadableError, parse_feed
from tests.news_fakes import feed_bytes

EXPECTED = {
    "coindesk": (2, "3f0c1a52-0000-4000-8000-000000000001", "Fri, 25 Dec 2026 11:40:00 +0000"),
    "defiant": (
        2,
        "https://thedefiant.io/news/ether-etf-inflows",
        "Fri, 25 Dec 2026 10:15:00 GMT",
    ),
    "fed": (
        2,
        "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm",
        "Wed, 9 Dec 2026 19:00:00 GMT",
    ),
    "bea": (
        3,
        "https://www.bea.gov/news/2026/personal-income-and-outlays-november-2026",
        "Wed, 23 Dec 2026 08:30:00 EST",
    ),
    "sec": (2, "9c1f7a10-0000-4000-8000-000000000001", "Tue, 22 Dec 2026 16:30:00 -0500"),
    "cftc": (1, "9901-26", "Fri, 18 Dec 2026 10:00:00 -0500"),
    "coinbase_status": (
        2,
        "tag:status.coinbase.com,2005:Incident/900001",
        "2026-12-24T03:10:00-08:00",
    ),
}


@pytest.mark.parametrize("name", EXPECTED)
def test_each_fixture(name: str) -> None:
    items = parse_feed(feed_bytes(name))
    count, key, published = EXPECTED[name]
    assert (len(items), items[0].key, items[0].published) == (count, key, published)
    assert all(i.title and i.link for i in items)


def test_what_is_never_kept() -> None:
    for name in EXPECTED:
        text = repr(parse_feed(feed_bytes(name)))
        for unwanted in ("MEDIA TITLE", "THE WHOLE ARTICLE", "THE UPDATE LOG"):
            assert unwanted not in text


def test_fields_of_their_own_kind() -> None:
    fed = parse_feed(feed_bytes("fed"))  # byte order mark and CDATA
    assert fed[0].link.endswith("monetary20261209a.htm")
    bea = parse_feed(feed_bytes("bea"))  # us-ascii, HTML in the description
    assert "<strong>increased</strong>" in bea[0].summary
    assert bea[1].key == ""  # no guid: the link stands in later
    status = parse_feed(feed_bytes("coinbase_status"))
    assert status[0].link == "https://status.coinbase.com/incidents/abc123"  # not rel="replies"
    assert status[1].link == "https://status.coinbase.com/incidents/abc122"  # no rel
    assert status[1].published == "2026-12-23T12:00:00-08:00"  # updated stands in
    coindesk = parse_feed(feed_bytes("coindesk"))
    assert coindesk[0].summary == "Traders watched a quiet holiday session."


RSS = b'<rss version="2.0"><channel>%s</channel></rss>'
UNREADABLE = {
    "entity expansion": b'<!DOCTYPE r [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><rss>&b;</rss>',
    "external entity": b'<!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]><rss>&x;</rss>',
    "bare doctype": b"<!DOCTYPE rss><rss/>",
    "html page": b"<html><body>Too many requests</body></html>",
    "html doctype": b"<!DOCTYPE html><html></html>",
    "cut off": b'<rss version="2.0"><channel><item><title>Bit',
    "empty": b"",
    "unknown encoding": b'<?xml version="1.0" encoding="klingon"?><rss/>',
    "nul": RSS % b"<item><title>a&#0;b</title></item>",
    "too deep": RSS % (b"<a>" * 5000 + b"</a>" * 5000),
}


@pytest.mark.parametrize("body", UNREADABLE.values(), ids=UNREADABLE)
def test_unreadable(body: bytes) -> None:
    with pytest.raises(FeedUnreadableError):
        parse_feed(body)


def test_limits() -> None:
    many = RSS % (b"<item><title>x</title></item>" * 5000)
    assert len(parse_feed(many)) == MAX_ITEMS
    long = RSS % b"<item><title>%s</title></item>" % (b"a" * 1_900_000)
    started = time.monotonic()
    [item] = parse_feed(long)
    assert len(item.title) == MAX_FIELD
    assert time.monotonic() - started < 2
