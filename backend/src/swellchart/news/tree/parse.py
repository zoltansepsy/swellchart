"""One message of Tree News, read. Everything in it is untrusted: every field is checked for its
type, texts become plain text with the limits of `news/clean.py`, and a link is built or checked
here, never passed on as it came.

The documentation and the messages differ: a link comes as `link` or `url`, and only some carry
`source`, `sourceName`, `en` (the English text) or `info`."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from swellchart.domain import NewsKind
from swellchart.news.clean import MAX_KEY, MAX_TITLE, plain_text, safe_link

# Hosts whose links are kept, each with its subdomains.
EXCHANGE_HOSTS = (
    "binance.com", "coinbase.com", "kraken.com", "bybit.com", "okx.com", "deribit.com",
    "bitfinex.com", "bitstamp.net", "upbit.com", "bithumb.com",
)  # fmt: skip
GOVERNMENT_HOSTS = (
    "sec.gov", "cftc.gov", "federalreserve.gov", "treasury.gov", "justice.gov", "whitehouse.gov",
    "bls.gov", "bea.gov", "congress.gov",
)  # fmt: skip
# Read from their own feeds already, so shown from there alone.
DIRECT_HOSTS = (
    "coindesk.com", "thedefiant.io", "federalreserve.gov", "bea.gov", "sec.gov", "cftc.gov",
    "status.coinbase.com",
)  # fmt: skip
# Left out by docs/decisions.md: their terms do not allow this use, are unclear, or they refuse
# automated readers. Tree's permission covers Tree's feed, not theirs.
LEFT_OUT_HOSTS = (
    "cointelegraph.com", "theblock.co", "decrypt.co", "bitcoinmagazine.com", "beincrypto.com",
    "cryptopotato.com", "protos.com", "cnbc.com", "investinglive.com", "fxstreet.com",
    "cryptoslate.com",
)  # fmt: skip
# Outlets whose articles are shown. None yet: an outlet is added once its terms were checked.
SHOWN_HOSTS: tuple[str, ...] = ()

_X_HOSTS = frozenset({"x.com", "twitter.com", "www.x.com", "www.twitter.com", "mobile.twitter.com"})
_STATUS = re.compile(r"/([A-Za-z0-9_]{1,50})/status/([0-9]{1,19})/?", re.ASCII)
_X_EPOCH_MS = 1288834974657  # an X post number holds its time, counted from this
_EXCHANGE_SOURCES = re.compile(
    r"(?i)^(exchanges?|binance( \w+)?|upbit|bithumb|coinbase|bybit|okx)$"
)
# Where a quoted post starts, on a line of its own below the post. Assumed forms: no sample of a
# quote was seen.
_QUOTE = re.compile(r"(?i)\n[ \t]*(?:>>|quote \[|quoting @|qt @|↘ ?quote)")
_NOT_A_NAME = re.compile(r"[^A-Za-z0-9_]")
_MAX_FIELDS = 20


@dataclass(frozen=True, slots=True)
class Parsed:
    key: str
    kind: NewsKind
    author: str | None
    title: str
    link: str | None
    published_at: datetime | None
    relayed_at: datetime | None
    host: str | None  # of the raw link, to count outlets; never stored
    reply: bool = False
    repost: bool = False
    thread: bool = False


@dataclass(frozen=True, slots=True)
class Skipped:
    no_text: bool  # understood, but there is nothing to show, such as a post of a picture alone
    fields: tuple[str, ...] = ()  # names only, safe for the log


def names_of(message: object) -> tuple[str, ...]:
    """The field names, made safe for a log."""
    if not isinstance(message, dict):
        return ()
    return tuple(_NOT_A_NAME.sub("?", str(k))[:30] for k in sorted(message, key=str)[:_MAX_FIELDS])


def on_host(name: str, hosts: tuple[str, ...]) -> bool:
    return any(name == h or name.endswith("." + h) for h in hosts)


def _text(message: dict[str, Any], field: str) -> str:
    value = message.get(field)
    return value if isinstance(value, str) else ""


def _time(milliseconds: float) -> datetime | None:
    try:
        at = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=milliseconds)
    except (OverflowError, ValueError):
        return None
    return at if 2010 <= at.year < 2100 else None


def _host_of(link: str) -> str:
    try:
        return urlsplit(link).hostname or ""
    except ValueError:
        return ""


def _post(link: str) -> tuple[str, str] | None:
    """The handle and number of a link to a post."""
    try:
        parts = urlsplit(link)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or (parts.hostname or "") not in _X_HOSTS:
        return None
    found = _STATUS.fullmatch(parts.path)
    return None if found is None else (found[1], found[2])


def _checked_link(link: str, host: str) -> str | None:
    listed = (*EXCHANGE_HOSTS, *GOVERNMENT_HOSTS, *DIRECT_HOSTS, *LEFT_OUT_HOSTS, *SHOWN_HOSTS)
    if not link.startswith("https://"):
        return None
    return next(
        (safe for h in listed if on_host(host, (h,)) and (safe := safe_link(link, h))), None
    )


def _post_text(message: dict[str, Any], handle: str) -> str:
    # "Name (@handle): text", where a message joins the two. Only the author's own handle: a post
    # may name others this way.
    named = re.compile(rf"(?i)^[^\n]{{0,100}}?\(@{handle}\)[ \t]*:?\s*")
    title = _text(message, "title")
    joined = title[found.end() :] if (found := named.match(title)) else ""
    for text in (_text(message, "en"), _text(message, "body"), joined):
        text = named.sub("", text, count=1)
        if quote := _QUOTE.search(text):
            text = text[: quote.start()]
        if clean := plain_text(text, MAX_TITLE):
            return clean
    return ""


def _key(raw: str) -> str:
    return raw if len(raw) <= MAX_KEY else "sha256:" + hashlib.sha256(raw.encode()).hexdigest()


def read(message: object) -> Parsed | Skipped:
    """One decoded message, from the connection or from the list of recent items."""
    if not isinstance(message, dict):
        return Skipped(no_text=False)
    fields = names_of(message)
    link = (_text(message, "link") or _text(message, "url")).strip()
    host = _host_of(link)
    info = message.get("info")
    info = info if isinstance(info, dict) else {}
    sent = message.get("time")
    relayed = _time(sent) if isinstance(sent, int | float) else None
    source = _text(message, "source")

    if post := _post(link):
        handle, number = post
        title = _post_text(message, handle)
        if not title:
            # A title that is only the name, and no body: a post of a picture or a video.
            return Skipped(no_text=True, fields=fields)
        posted = (int(number) >> 22) + _X_EPOCH_MS
        return Parsed(
            key=number,
            kind=NewsKind.POST,
            author=handle,
            title=title,
            link=f"https://x.com/{handle}/status/{number}",
            published_at=_time(posted) if int(number) >= 1 << 22 else None,
            relayed_at=relayed,
            host="x.com",
            reply=info.get("isReply") is True or title.startswith("@"),
            repost=info.get("isRetweet") is True or title.startswith("RT @"),
            thread=info.get("isSelfReply") is True,
        )

    if not any(_text(message, f) for f in ("title", "en", "body")):
        return Skipped(no_text=False, fields=fields)
    # Never the body: of an article it is the article.
    title = plain_text(_text(message, "en") or _text(message, "title"), MAX_TITLE)
    if not title:
        return Skipped(no_text=True, fields=fields)
    ident = _text(message, "_id") or _text(message, "id")
    safe = _checked_link(link, host)
    kind = NewsKind.UNKNOWN
    if _EXCHANGE_SOURCES.match(source):
        kind = NewsKind.NOTICE
    elif on_host(host, GOVERNMENT_HOSTS):
        kind = NewsKind.GOVERNMENT
    elif source == "Blogs" and on_host(host, (*DIRECT_HOSTS, *LEFT_OUT_HOSTS, *SHOWN_HOSTS)):
        kind = NewsKind.ARTICLE
    if kind is NewsKind.ARTICLE and link.startswith("https://"):
        key = link.split("?", 1)[0].split("#", 1)[0]
    else:
        key = ident or link
    if not key or not key.isprintable():
        return Skipped(no_text=False, fields=fields)
    return Parsed(
        key=_key(key),
        kind=kind,
        author=None,
        title=title,
        link=safe,
        published_at=None,  # Tree's time is not the publisher's
        relayed_at=relayed,
        host=host or None,
    )


def read_raw(raw: str | bytes) -> Parsed | Skipped:
    try:
        message = json.loads(raw)
    except (ValueError, RecursionError):
        return Skipped(no_text=False)
    return read(message)
