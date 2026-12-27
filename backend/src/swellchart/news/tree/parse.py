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
from urllib.parse import urlsplit, urlunsplit

from swellchart.domain import NewsKind
from swellchart.news.clean import (
    MAX_KEY,
    MAX_TITLE,
    one_line,
    plain_lines,
    plain_text,
    safe_link,
)

# Hosts whose links are kept, each with its subdomains.
EXCHANGE_HOSTS = (
    "binance.com", "coinbase.com", "kraken.com", "bybit.com", "okx.com", "deribit.com",
    "bitfinex.com", "bitstamp.net", "upbit.com", "bithumb.com",
)  # fmt: skip
GOVERNMENT_HOSTS = (
    "sec.gov", "cftc.gov", "federalreserve.gov", "treasury.gov", "justice.gov", "whitehouse.gov",
    "bls.gov", "bea.gov", "congress.gov",
)  # fmt: skip
# Read from their own feeds already: a notice or government page of theirs is shown from there.
DIRECT_HOSTS = (
    "coindesk.com", "thedefiant.io", "federalreserve.gov", "bea.gov", "sec.gov", "cftc.gov",
    "status.coinbase.com",
)  # fmt: skip

# A name under a domain, not an address by number or one without a dot.
_DOMAIN = re.compile(r"(?:[a-z0-9\-]+\.)+(?:[a-z]{2,}|xn--[a-z0-9\-]+)", re.ASCII)
_X_HOSTS = frozenset({"x.com", "twitter.com", "www.x.com", "www.twitter.com", "mobile.twitter.com"})
_X_DOMAINS = ("x.com", "twitter.com")
_STATUS = re.compile(r"/([A-Za-z0-9_]{1,50})/status/([0-9]{1,19})/?", re.ASCII)
_X_EPOCH_MS = 1288834974657  # an X post number holds its time, counted from this
_EXCHANGE_SOURCES = re.compile(
    r"(?i)^(exchanges?|binance( \w+)?|upbit|bithumb|coinbase|bybit|okx)$"
)
# Where someone else's words may start: at the start of a line, or anywhere for the plainest
# forms. Guesses, as no sample of a quote was seen, so a doubt holds the post back.
_QUOTE = re.compile(
    r"(?im)(?:^[^\S\n]*(?:>>|> ?@|(?:quote|quoting) ?[\[@:]|qt ?@)"
    r"|>>\s*@|[↘»]\s*quot|quote ?\[\s*@)"
)
# The handle in "Name (@handle)" at the start of a title.
_TITLE_HANDLE = re.compile(r"(?s)^.{0,100}?\(@([A-Za-z0-9_]{1,50})\)")
# Parameters of a link that say where the reader came from, not which page it is.
_TRACKING = re.compile(
    r"(?i)^(utm_.*|ref|ref_.*|referrer|referral|fbclid|gclid|dclid|msclkid|yclid|igshid"
    r"|mc_cid|mc_eid|_ga)$"
)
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
    quoted: bool = False  # may hold someone else's words, and none were cut off
    other_name: bool = False  # the title names another account than the link does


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
    listed = (*EXCHANGE_HOSTS, *GOVERNMENT_HOSTS, *DIRECT_HOSTS)
    if not link.startswith("https://"):
        return None
    safe = next(
        (safe for h in listed if on_host(host, (h,)) and (safe := safe_link(link, h))), None
    )
    return None if safe is None else _without_tracking(safe)


def _article_link(link: str, host: str) -> str | None:
    """An article may be of any outlet. A link to X is not one: whose posts are shown is a list."""
    if not link.startswith("https://") or not _DOMAIN.fullmatch(host) or on_host(host, _X_DOMAINS):
        return None
    safe = safe_link(link, host)
    return None if safe is None else _without_tracking(safe)


def _without_tracking(link: str) -> str:
    parts = urlsplit(link)
    kept = [p for p in parts.query.split("&") if p and not _TRACKING.match(p.split("=", 1)[0])]
    return urlunsplit(parts._replace(query="&".join(kept)))


def _post_text(message: dict[str, Any], handle: str, *, is_quote: bool) -> tuple[str, bool]:
    """The account's own text, and whether it may still hold someone else's words: a sign of a
    quote with nothing cut off for it."""
    # "Name (@handle): text", where a message joins the two. Only the author's own handle: a post
    # may name others this way.
    named = re.compile(rf"(?i)^[^\n]{{0,100}}?\(@{handle}\)[ \t]*:?\s*")
    title = plain_lines(_text(message, "title"))
    joined = title[found.end() :] if (found := named.match(title)) else ""
    texts = [named.sub("", plain_lines(_text(message, f)), count=1) for f in ("en", "body")]
    texts.append(joined)
    chosen = next((t for t in texts if one_line(t, MAX_TITLE)), "")
    suspected = is_quote or any(_QUOTE.search(t) for t in texts)
    quote = _QUOTE.search(chosen)
    own = chosen if quote is None else chosen[: quote.start()]
    return one_line(own, MAX_TITLE), suspected and quote is None


def _names_another(message: dict[str, Any], handle: str) -> bool:
    found = _TITLE_HANDLE.match(plain_lines(_text(message, "title")))
    return found is not None and found[1].lower() != handle.lower()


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
        title, quoted = _post_text(message, handle, is_quote=bool(info.get("isQuote")))
        if not title:
            # Nothing of its own: a post of a picture or a video, or of a quote alone.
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
            quoted=quoted,
            other_name=_names_another(message, handle),
        )

    if not any(_text(message, f) for f in ("title", "en", "body")):
        return Skipped(no_text=False, fields=fields)
    # Never the body: of an article it is the article.
    title = plain_text(_text(message, "en") or _text(message, "title"), MAX_TITLE)
    if not title:
        return Skipped(no_text=True, fields=fields)
    ident = _text(message, "_id") or _text(message, "id")
    safe = _checked_link(link, host)
    # A notice or a government page only with a checked link to prove who wrote it.
    proven = "" if safe is None else host
    kind = NewsKind.UNKNOWN
    if _EXCHANGE_SOURCES.match(source) and on_host(proven, EXCHANGE_HOSTS):
        kind = NewsKind.NOTICE
    elif on_host(proven, GOVERNMENT_HOSTS):
        kind = NewsKind.GOVERNMENT
    elif source == "Blogs" and (article := _article_link(link, host)):
        kind, safe = NewsKind.ARTICLE, article
    # An article is its address; the query stays, as it may say which article.
    address = safe.split("#", 1)[0] if kind is NewsKind.ARTICLE and safe else ""
    key = address or ident or safe or link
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
