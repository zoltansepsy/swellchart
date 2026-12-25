"""Feed text is untrusted: plain text only, limited sizes, links to the source's own site only,
times as given. This is the first line of defence, not the only one (the web app and Telegram treat
the result as text too)."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import urlsplit

from swellchart.news.feeds import MAX_FIELD, RawItem
from swellchart.news.model import FeedItem
from swellchart.news.sources import SourceSpec

MAX_TITLE = MAX_SUMMARY = 300
MAX_DESCRIPTION = 600  # longer than this is not a summary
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
    return cut(" ".join("".join(out).split()), limit)


def cut(text: str, limit: int) -> str:
    """At most `limit` characters, the last one "…" when some were left out. Cut before escaping,
    never after: an entity must stay whole."""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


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


# Zones whose meaning is certain, in hours from UTC.
_ZONES = {
    "Z": 0,
    "GMT": 0,
    "UTC": 0,
    "UT": 0,
    "EST": -5,
    "EDT": -4,
    "CST": -6,
    "CDT": -5,
    "MST": -7,
    "MDT": -6,
    "PST": -8,
    "PDT": -7,
}
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_OFFSET = re.compile(r"([+-])(\d{2})(?::?(\d{2}))?", re.ASCII)
_ISO = re.compile(
    r"(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})[T ](?P<hour>\d{2}):(?P<minute>\d{2})"
    r"(?::(?P<second>\d{2})(?:\.\d+)?)?(?P<half>)(?: ?(?P<zone>[A-Z]{1,4}|[+-]\d{2}(?::?\d{2})?))?",
    re.ASCII | re.IGNORECASE,
)
_RFC = re.compile(
    r"(?:(?P<weekday>[A-Z]{3,9}),? )?(?P<day>\d{1,2})[ -](?P<month>"
    + "|".join(_MONTHS)
    + r")[A-Z]*\.?[ -]"
    r"(?P<year>\d{4}) (?P<hour>\d{1,2}):(?P<minute>\d{2})(?::(?P<second>\d{2}))?"
    r"(?: ?(?P<half>[AP]M))?(?: (?P<zone>[A-Z]{1,4}|[+-]\d{2}:?\d{2}))?",
    re.ASCII | re.IGNORECASE,
)


def _offset(zone: str) -> timedelta | None:
    """How far `zone` is from UTC; None when that is not certain."""
    if (hours := _ZONES.get(zone.upper())) is not None:
        return timedelta(hours=hours)
    found = _OFFSET.fullmatch(zone)
    if found is None:
        return None
    sign, hour, minute = found[1], int(found[2]), int(found[3] or 0)
    if hour > 14 or minute > 59:
        return None
    offset = timedelta(hours=hour, minutes=minute)
    return -offset if sign == "-" else offset


def read_time(raw: str | None) -> datetime | None:
    """The feed's time in UTC, or None when missing or when any part of it is not certain: no
    zone, or a weekday that is not the date's. A wrong time would stay wrong for good. A time in the
    future or oddly old is kept as given."""
    text = " ".join((raw or "").split())
    found = _ISO.fullmatch(text) or _RFC.fullmatch(text)
    if found is None or found["zone"] is None:
        return None
    offset = _offset(found["zone"])
    if offset is None:
        return None
    month = found["month"]
    hour = int(found["hour"])
    if half := found["half"]:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half.upper() == "PM" else 0)
    try:
        at = datetime(
            int(found["year"]),
            int(month) if month.isdigit() else _MONTHS.index(month.lower()) + 1,
            int(found["day"]),
            hour,
            int(found["minute"]),
            int(found["second"] or 0),
            tzinfo=UTC,
        )
        weekday = found.groupdict().get("weekday")
        if weekday and weekday[:3].lower() != _WEEKDAYS[at.weekday()]:
            return None
        at -= offset
    except (ValueError, OverflowError):
        return None
    return at if 2000 <= at.year < 2100 else None


def clean_item(raw: RawItem, spec: SourceSpec) -> FeedItem | None:
    """None without a title or a link of the source's own."""
    title = plain_text(raw.title, MAX_TITLE)
    link = safe_link(raw.link, spec.link_host)
    if not title or link is None:
        return None
    summary = plain_text(raw.summary, MAX_FIELD) if spec.summary else ""
    # A commercial site that puts the article in its description: none of it is stored.
    # A description that reaches the cut of the raw text is longer than what can be seen of it.
    if not spec.official and (len(raw.summary) >= MAX_FIELD or len(summary) > MAX_DESCRIPTION):
        summary = ""
    else:
        summary = cut(summary, MAX_SUMMARY)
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
