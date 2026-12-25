"""Feed text is untrusted: plain text only, limited sizes, links to the source's own site only,
times as given. This is the first line of defence, not the only one (the web app and Telegram treat
the result as text too)."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit

from swellchart.news.feeds import MAX_FIELD, RawItem
from swellchart.news.model import FeedItem
from swellchart.news.sources import SourceSpec

MAX_TITLE = MAX_SUMMARY = 300
MAX_LINK = 2000
MAX_KEY = 200


class _Text(HTMLParser):
    """Keeps text only, a space for each tag, and nothing inside `script` and `style`."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self._hidden += 1
        self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._hidden:
            self._hidden -= 1
        self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)


def _printable(text: str, limit: int) -> str:
    """Line breaks and control characters become spaces; format, surrogate and private-use
    characters (zero width, text direction) go; whitespace collapses; a longer text is cut."""
    out = []
    for char in text:
        category = unicodedata.category(char)
        if category in ("Cc", "Zl", "Zp"):
            out.append(" ")
        elif category not in ("Cf", "Cs", "Co"):
            out.append(char)
    joined = " ".join("".join(out).split())
    return joined if len(joined) <= limit else joined[: limit - 1].rstrip() + "…"


def plain_text(raw: str, limit: int) -> str:
    parser = _Text()
    try:
        parser.feed(raw[:MAX_FIELD])
        parser.close()
    except (AssertionError, ValueError):  # the library gives up on some broken markup
        return ""
    return _printable("".join(parser.parts), limit)


def safe_link(raw: str, host: str) -> str | None:
    """The link if it is plain http(s) on `host` or a subdomain of it, else None."""
    link = raw.strip()
    if not link or len(link) > MAX_LINK or "\\" in link or " " in link or not link.isprintable():
        return None
    try:
        parts = urlsplit(link)
        name = parts.hostname or ""
        _ = parts.port  # raises on a port that is not a number
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or parts.username or parts.password:
        return None
    # ASCII names only: a browser may read other characters as a different host.
    if not re.fullmatch(r"[a-z0-9.\-]+", name) or not (name == host or name.endswith("." + host)):
        return None
    return parts.geturl()


def read_time(raw: str | None) -> datetime | None:
    """The feed's time in UTC, or None when missing, unreadable or in a zone this cannot know.
    A time in the future or oddly old is kept as given."""
    text = (raw or "").strip()[:80]
    try:
        at = (
            datetime.fromisoformat(text)
            if re.match(r"\d{4}-", text)
            else parsedate_to_datetime(text)
        )
    except (ValueError, TypeError, IndexError, OverflowError):
        return None
    if at.tzinfo is None:
        if re.search(r"[A-Za-z]$", text):  # "CET": guessing would be hours off
            return None
        at = at.replace(tzinfo=UTC)  # no zone, or "-0000"
    try:
        at = at.astimezone(UTC)
    except OverflowError:
        return None
    return at if 2000 <= at.year < 2100 else None


def clean_item(raw: RawItem, spec: SourceSpec) -> FeedItem | None:
    """None without a title or a link of the source's own."""
    title = plain_text(raw.title, MAX_TITLE)
    link = safe_link(raw.link, spec.link_host)
    if not title or link is None:
        return None
    summary = plain_text(raw.summary, MAX_SUMMARY) if spec.summary else ""
    # An id is not markup: it is kept as written, so it does not change under us.
    key = _printable(raw.key, MAX_FIELD) or link
    if len(key) > MAX_KEY:
        key = "sha256:" + hashlib.sha256(key.encode()).hexdigest()
    return FeedItem(
        key,
        title,
        link,
        read_time(raw.published),
        summary if summary and summary != title else None,
    )
