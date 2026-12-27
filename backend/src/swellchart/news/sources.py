"""The feeds that are read, and how often. Code, not settings: a change is a release. Taking a
source out is removing its line in `SOURCES`; its stored headlines stay and still show."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from urllib.parse import urlsplit

from swellchart.domain import ContextSourceError, NewsSource
from swellchart.news.model import SourceState

# Publishers that speak for themselves: their descriptions are summaries, not articles.
OFFICIAL = frozenset(
    {
        NewsSource.FED,
        NewsSource.BEA,
        NewsSource.SEC,
        NewsSource.CFTC,
        NewsSource.COINBASE_STATUS,
    }
)

# The feeds: what lists, marks, alerts, the brief and the export hold when no source is named. Any
# other source is read only when asked for by name. Written out: a feed that is no longer read
# stays here.
FEEDS = (
    NewsSource.COINDESK,
    NewsSource.DEFIANT,
    NewsSource.FED,
    NewsSource.BEA,
    NewsSource.SEC,
    NewsSource.CFTC,
    NewsSource.COINBASE_STATUS,
)


@dataclass(frozen=True, slots=True)
class SourceSpec:
    key: NewsSource
    name: str
    url: str
    every: timedelta
    quiet_after: timedelta  # nothing new for this long is shown as a silent source
    link_host: str  # links to any other site are left out
    summary: bool = True
    crypto_site: bool = False

    @property
    def official(self) -> bool:
        return self.key in OFFICIAL


_M5, _M10, _M30 = timedelta(minutes=5), timedelta(minutes=10), timedelta(minutes=30)


def _days(n: int) -> timedelta:
    return timedelta(days=n)


NAMES: dict[NewsSource, str] = {
    NewsSource.COINDESK: "CoinDesk",
    NewsSource.DEFIANT: "The Defiant",
    NewsSource.FED: "Federal Reserve",
    NewsSource.BEA: "BEA",
    NewsSource.SEC: "SEC",
    NewsSource.CFTC: "CFTC",
    NewsSource.COINBASE_STATUS: "Coinbase status",
    NewsSource.TREE: "Tree News",
}


def _spec(
    key: NewsSource,
    url: str,
    every: timedelta,
    quiet_after: timedelta,
    link_host: str,
    *,
    summary: bool = True,
    crypto_site: bool = False,
) -> SourceSpec:
    return SourceSpec(
        key, NAMES[key], url, every, quiet_after, link_host, summary=summary,
        crypto_site=crypto_site,
    )  # fmt: skip


SOURCES: tuple[SourceSpec, ...] = (
    _spec(
        NewsSource.COINDESK,
        "https://www.coindesk.com/arc/outboundfeeds/rss/",
        _M5,
        _days(2),
        "coindesk.com",
        crypto_site=True,
    ),
    _spec(
        NewsSource.DEFIANT,
        "https://thedefiant.io/api/feed",
        _M5,
        _days(2),
        "thedefiant.io",
        crypto_site=True,
    ),
    _spec(
        NewsSource.FED,
        "https://www.federalreserve.gov/feeds/press_all.xml",
        _M5,
        _days(21),
        "federalreserve.gov",
    ),
    _spec(NewsSource.BEA, "https://apps.bea.gov/rss/rss.xml", _M5, _days(35), "bea.gov"),
    _spec(NewsSource.SEC, "https://www.sec.gov/news/pressreleases.rss", _M10, _days(14), "sec.gov"),
    _spec(NewsSource.CFTC, "https://www.cftc.gov/RSS/RSSGP/rssgp.xml", _M30, _days(21), "cftc.gov"),
    _spec(
        NewsSource.COINBASE_STATUS,
        "https://status.coinbase.com/history.atom",
        _M5,
        _days(10),
        "coinbase.com",
        summary=False,
    ),
)


def spec_of(source: NewsSource) -> SourceSpec | None:
    """None for a source that was taken out."""
    return next((s for s in SOURCES if s.key is source), None)


class Trouble(StrEnum):
    NEVER_READ = "never_read"
    NOT_READING = "not_reading"
    SILENT = "silent"


MIN_UNREAD = timedelta(hours=1)
CLOCK_SLACK = timedelta(minutes=5)  # a read dated further ahead than this: the clock was wrong


def not_reading_after(every: timedelta) -> timedelta:
    """How long without a good read means a source is shown as not being read."""
    return max(MIN_UNREAD, 3 * every)


def trouble(
    spec: SourceSpec, state: SourceState | None, newest: datetime | None, now: datetime
) -> Trouble | None:
    """What is wrong with a source, if anything. `newest` is its newest headline's `listed_at`.
    Not read for long also shows a worker that stopped. A read dated in the future shows a clock
    that was ahead: the source is not asked again until its next try, which is as far ahead."""
    if state is None or state.read_at is None:
        return Trouble.NEVER_READ
    age = now - state.read_at
    if age > not_reading_after(spec.every) or age < -CLOCK_SLACK:
        return Trouble.NOT_READING
    if newest is None or now - newest > spec.quiet_after:
        return Trouble.SILENT
    return None


MAX_WAIT = timedelta(hours=1)
REFUSED_WAIT = timedelta(hours=1)
MAX_REFUSED_WAIT = timedelta(hours=24)


def next_try(
    spec: SourceSpec,
    now: datetime,
    *,
    error: ContextSourceError | None = None,
    failures: int = 0,
    retry_after: timedelta | None = None,
) -> datetime:
    """When to ask again. `failures` counts this one."""
    if error is None:
        return now + spec.every
    doubled = 2 ** min(max(failures - 1, 0), 16)
    if error is ContextSourceError.REFUSED:
        wait = min(REFUSED_WAIT * doubled, MAX_REFUSED_WAIT)
    else:
        wait = min(spec.every * doubled, MAX_WAIT)
    if retry_after is not None:
        wait = max(wait, min(retry_after, MAX_REFUSED_WAIT))
    return now + wait


# A Tree News item is named after the site its checked link opens, never after anything it says.
_OUTLETS = {
    "coindesk.com": "CoinDesk",
    "thedefiant.io": "The Defiant",
    "cointelegraph.com": "Cointelegraph",
    "theblock.co": "The Block",
    "decrypt.co": "Decrypt",
    "bitcoinmagazine.com": "Bitcoin Magazine",
    "beincrypto.com": "BeInCrypto",
    "cryptopotato.com": "CryptoPotato",
    "protos.com": "Protos",
    "cnbc.com": "CNBC",
    "investinglive.com": "investingLive",
    "fxstreet.com": "FXStreet",
    "cryptoslate.com": "CryptoSlate",
    "binance.com": "Binance",
    "coinbase.com": "Coinbase",
    "kraken.com": "Kraken",
    "bybit.com": "Bybit",
    "okx.com": "OKX",
    "deribit.com": "Deribit",
    "bitfinex.com": "Bitfinex",
    "bitstamp.net": "Bitstamp",
    "upbit.com": "Upbit",
    "bithumb.com": "Bithumb",
}


def link_host(link: str | None) -> str:
    """The host of a stored link, without "www."; empty without one."""
    try:
        return (urlsplit(link or "").hostname or "").removeprefix("www.")
    except ValueError:
        return ""


# What Tree says of an item itself, kept where a post keeps its handle: these values stand for it.
TREE_SOURCE_NAMES = {
    "TreeTerminal": "Terminal headline, via Tree News",
    "TreeBloomberg": "Bloomberg headline, via Tree News",
    "TreeBinance": "Binance notice, via Tree News",
    "TreeGov": "US government release, via Tree News",
}
POST_HOSTS = ("x.com", "truthsocial.com")
TREE_HOSTS = ("tree.news", "treeofalpha.com")


def name_of(source: NewsSource, link: str | None, author: str | None = None) -> str:
    """The name shown with a headline; a post is "Tree News". `author`: of a post its handle; of
    another item what Tree called it, for a source in `TREE_SOURCE_NAMES` or a page of Tree's."""
    host = link_host(link)
    if source is not NewsSource.TREE or host in POST_HOSTS:
        return NAMES[source]
    if author in TREE_SOURCE_NAMES:
        return TREE_SOURCE_NAMES[author]
    if any(host == h or host.endswith("." + h) for h in TREE_HOSTS):
        return f"{author.replace('_', ' ')}, via Tree News" if author else NAMES[source]
    if not host:
        return NAMES[source]
    return next((n for h, n in _OUTLETS.items() if host == h or host.endswith("." + h)), host)
