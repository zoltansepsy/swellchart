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
from swellchart.news.sources import TREE_HOSTS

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

# What Tree says of an item's origin in `source`. Tree sets it, not whoever wrote the item, so
# these four are taken at their word, with or without a link.
_TRUSTED = {
    "Terminal": (NewsKind.ARTICLE, "TreeTerminal"),
    "Bloomberg": (NewsKind.ARTICLE, "TreeBloomberg"),
    "Binance EN": (NewsKind.NOTICE, "TreeBinance"),
    "usGov": (NewsKind.GOVERNMENT, "TreeGov"),
}
_END_LINKS = re.compile(r"(?:(?:^|\s)https?://\S+)+$")
_TRUTH_POST = re.compile(r"/@([A-Za-z0-9_]{1,50})/([0-9]{1,19})/?", re.ASCII)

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
    note: str | None = None  # "Quotes a post by @x"
    repeats: str | None = None  # the key of the item Tree says this one repeats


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


def _truth_post(link: str) -> tuple[str, str] | None:
    """The handle and number of a link to a post on Truth Social."""
    try:
        parts = urlsplit(link)
    except ValueError:
        return None
    if parts.scheme != "https" or parts.netloc != "truthsocial.com":
        return None
    found = _TRUTH_POST.fullmatch(parts.path)
    return None if found is None else (found[1], found[2])


def _words(text: str) -> str:
    return " ".join(text.split()).casefold()


def _quoted(message: dict[str, Any]) -> tuple[str, str]:
    """The text of the quoted post and its author's handle, where the message keeps them apart."""
    info = message.get("info")
    user = info.get("quotedUser") if isinstance(info, dict) else None
    if not isinstance(user, dict):
        return "", ""
    return _text(user, "text"), _text(user, "screen_name")


def _first_paragraph(text: str) -> str:
    """A post's title and body run together. Links at its end are left out: they say nothing,
    and an outlet's post of its own article would else not read as that headline."""
    for part in re.split(r"\n[^\S\n]*\n", text):
        if found := one_line(_END_LINKS.sub("", part.rstrip()), MAX_TITLE):
            return found
    return ""


def _without_outlet(title: str, message: dict[str, Any]) -> str:
    """ "REUTERS: ..." from REUTERS: the outlet's name is no part of the headline."""
    name = one_line(_text(message, "sourceName"), MAX_TITLE)
    if name and title.casefold().startswith(name.casefold() + ":"):
        return title[len(name) + 1 :].strip()
    return title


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


def _preview_link(link: str) -> str | None:
    """Tree's own page of a notice that has no other."""
    safe = safe_link(link, "tree.news") if link.startswith("https://tree.news/") else None
    return safe if safe and urlsplit(safe).path == "/preview_article" else None


def _member_page(link: str, host: str) -> bool:
    """Binance Square: written by members."""
    try:
        return on_host(host, ("binance.com",)) and "square" in urlsplit(link).path.split("/")
    except ValueError:
        return False


def _origin(message: dict[str, Any]) -> str | None:
    """The outlet Tree names, in a form that can be stored."""
    return re.sub(r"[^A-Za-z0-9]+", "_", _text(message, "sourceName")).strip("_")[:50] or None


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
    # The quoted text kept apart, and not in the title: the title is the account's alone.
    theirs = _words(plain_lines(_quoted(message)[0]))
    if theirs and theirs[:40] not in _words(chosen):
        return _first_paragraph(chosen), False
    suspected = is_quote or any(_QUOTE.search(t) for t in texts)
    quote = _QUOTE.search(chosen)
    own = chosen if quote is None else chosen[: quote.start()]
    return _first_paragraph(own), suspected and quote is None


def _names_another(message: dict[str, Any], handle: str) -> bool:
    found = _TITLE_HANDLE.match(plain_lines(_text(message, "title")))
    return found is not None and found[1].lower() != handle.lower()


def _key(raw: str) -> str:
    return raw if len(raw) <= MAX_KEY else "sha256:" + hashlib.sha256(raw.encode()).hexdigest()


def _many_pages(link: str) -> bool:
    """A home page, or an address whose pages differ only after "#"."""
    try:
        parts = urlsplit(link)
    except ValueError:
        return True
    return parts.path in ("", "/") or bool(parts.fragment)


def _made_of(
    message: dict[str, Any], source: str, link: str, host: str
) -> tuple[NewsKind, str | None, str | None]:
    """The kind, the link that is safe to keep, and what the name shown needs of Tree's words."""
    listed = _checked_link(link, host)  # an exchange, a government, or a source read directly
    if _member_page(link, host):
        return NewsKind.UNKNOWN, listed, None
    if source in _TRUSTED:
        kind, origin = _TRUSTED[source]
        if kind is NewsKind.ARTICLE:
            return kind, _article_link(link, host), origin
        if kind is NewsKind.NOTICE:
            return kind, listed or _preview_link(link), origin
        return kind, listed, origin
    # Otherwise a notice or a government page only with a checked link to prove who wrote it.
    proven = "" if listed is None else host
    if _EXCHANGE_SOURCES.match(source) and on_host(proven, EXCHANGE_HOSTS):
        return NewsKind.NOTICE, listed, None
    if on_host(proven, GOVERNMENT_HOSTS):
        return NewsKind.GOVERNMENT, listed, None
    if source == "Blogs" and (article := _article_link(link, host)):
        tree_page = on_host(host, TREE_HOSTS)
        return NewsKind.ARTICLE, article, _origin(message) if tree_page else None
    return NewsKind.UNKNOWN, listed, None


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

    mark = message.get("repeatOf")
    repeats = _key(mark) if isinstance(mark, str) and mark else None
    truth = _truth_post(link)
    if post := _post(link) or truth:
        handle, number = post
        title, quoted = _post_text(message, handle, is_quote=bool(info.get("isQuote")))
        if not title:
            # Nothing of its own: a post of a picture or a video, or of a quote alone.
            return Skipped(no_text=True, fields=fields)
        # Both numbers hold their time: X's from its own epoch, Truth Social's from 1970.
        posted = (int(number) >> 16) if truth else (int(number) >> 22) + _X_EPOCH_MS
        known = int(number) >= 1 << (16 if truth else 22)
        quoted_by = _quoted(message)[1] if info.get("isQuote") else ""
        note = None
        if not quoted and re.fullmatch(r"[A-Za-z0-9_]{1,50}", quoted_by):
            note = f"Quotes a post by @{quoted_by}"
        return Parsed(
            key=number,
            kind=NewsKind.POST,
            author=handle,
            title=title,
            link=(
                f"https://truthsocial.com/@{handle}/{number}"
                if truth
                else f"https://x.com/{handle}/status/{number}"
            ),
            published_at=_time(posted) if known else None,
            relayed_at=relayed,
            host="truthsocial.com" if truth else "x.com",
            reply=info.get("isReply") is True or title.startswith("@"),
            repost=info.get("isRetweet") is True or title.startswith("RT @"),
            thread=info.get("isSelfReply") is True,
            quoted=quoted,
            other_name=_names_another(message, handle),
            note=note,
            repeats=repeats,
        )

    if not any(_text(message, f) for f in ("title", "en", "body")):
        return Skipped(no_text=False, fields=fields)
    # Never the body: of an article it is the article.
    title = plain_text(_text(message, "en") or _text(message, "title"), MAX_TITLE)
    title = _without_outlet(title, message)
    if not title:
        return Skipped(no_text=True, fields=fields)
    kind, safe, origin = _made_of(message, source, link, host)
    # Tree's id tells items apart, also two with one address. Without one, the address does, and
    # the title where the address alone may stand for many pages.
    ident = _text(message, "_id") or _text(message, "id")
    key = ident or safe or link
    if not ident and key and _many_pages(key):
        key = f"{key} {title}"
    if not key or not key.isprintable():
        return Skipped(no_text=False, fields=fields)
    return Parsed(
        key=_key(key),
        kind=kind,
        author=origin,
        title=title,
        link=safe,
        published_at=None,  # Tree's time is not the publisher's
        relayed_at=relayed,
        host=host or None,
        repeats=repeats,
    )


def is_login(raw: str | bytes) -> bool:
    """The server's answer to an accepted login: it names the user, which is never read."""
    try:
        message = json.loads(raw)
    except (ValueError, RecursionError):
        return False
    if not isinstance(message, dict) or not isinstance(message.get("user"), dict):
        return False
    return not any(_text(message, f) for f in ("title", "en", "body"))


def read_raw(raw: str | bytes) -> Parsed | Skipped:
    try:
        message = json.loads(raw)
    except (ValueError, RecursionError):
        return Skipped(no_text=False)
    return read(message)
