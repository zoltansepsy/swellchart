"""The two schedule pages, read with the standard library's HTML parser, and New York time to UTC.

Pure. A page that does not look as expected raises `CalendarError(CHANGED)`: a partly read
calendar would delete the dates it missed.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, date, datetime, time
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from swellchart.domain import ContextSourceError, ReleaseEvent
from swellchart.releases.model import NAMES, CalendarError, Release

NEW_YORK = ZoneInfo("America/New_York")
STATEMENT_TIME = time(14, 0)

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_YEAR = re.compile(r"^(\d{4}) FOMC Meetings$", re.IGNORECASE)
# A year's heading in a form we do not know would give its meetings to the panel above.
_LIKE_YEAR = re.compile(r"FOMC|\b20\d\d\b", re.IGNORECASE)
# The notes that mean no statement is due. Any other note in brackets keeps the meeting.
_NO_MEETING = re.compile(r"\([^()]*\b(?:notation votes?|cancell?ed|unscheduled)\b", re.IGNORECASE)
_NOTE = re.compile(r"\([^()]*\)")
_DAYS = re.compile(r"^(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?\s*\*?$")
_MIN_MEETINGS = 4  # the Fed meets eight times a year
_MAX_MEETINGS = 12
_BLS_NAMES = {
    ReleaseEvent.CPI: "consumer price index",
    ReleaseEvent.JOBS_REPORT: "employment situation",
}
_BLS_ROW = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),\s+(\d{4})"
    r"\s+(\d{1,2}):(\d{2})\s*([AP])\.?M",
    re.IGNORECASE,
)
_MIN_ROWS = 3
_QUOTE_MAX = 120
_BLS_TIME = re.compile(r"\b\d{1,2}:\d{2}\s*[AP]\.?M", re.IGNORECASE)
_BLS_DATE = r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}\b"
# A date with a time close behind it, whether or not it is a row we understand.
_BLS_TIMED = re.compile(_BLS_DATE + r".{0,12}?" + _BLS_TIME.pattern, re.IGNORECASE)
_BLS_DATED = re.compile(_BLS_DATE + r"(?:,?\s+\d{4})?", re.IGNORECASE)


def eastern(day: date, at: time) -> datetime:
    """A New York wall-clock time as UTC, daylight saving respected."""
    return datetime.combine(day, at, NEW_YORK).astimezone(UTC)


def _changed(detail: str) -> CalendarError:
    return CalendarError(ContextSourceError.CHANGED, detail)


class _FedPage(HTMLParser):
    """The year headings, month names and meeting days, in page order."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[tuple[str, str]] = []  # ("year" | "month" | "date", text)
        self._kind: str | None = None
        self._tag = ""
        self._depth = 0
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._kind is not None:
            self._depth += tag == self._tag
            return
        classes = (dict(attrs).get("class") or "").split()
        kind = None
        if tag == "h4":
            kind = "year"
        elif tag == "div" and "fomc-meeting__month" in classes:
            kind = "month"
        elif tag == "div" and "fomc-meeting__date" in classes:
            kind = "date"
        if kind is not None:
            self._kind, self._tag, self._depth, self._text = kind, tag, 1, []

    def handle_endtag(self, tag: str) -> None:
        if self._kind is None or tag != self._tag:
            return
        self._depth -= 1
        if self._depth == 0:
            text = " ".join("".join(self._text).split())
            self.found.append((self._kind, text))
            self._kind = None

    def handle_data(self, data: str) -> None:
        if self._kind is not None:
            self._text.append(data)


def _month(name: str) -> int:
    short = name.strip().lower()[:3]
    if short not in _MONTHS:
        raise _changed(f"unknown month {name[:20]!r}")
    return _MONTHS.index(short) + 1


def _statement_day(year: int, month: str, days: str) -> date:
    """The meeting's last day: the statement is due then."""
    found = _DAYS.match(days)
    if found is None:
        raise _changed(f"unknown meeting days {days[:20]!r}")
    first, last = int(found[1]), int(found[2] or found[1])
    months = month.split("/")
    if len(months) == 1:
        if last < first:
            raise _changed(f"{month} {days} ends before it starts")
        number = _month(months[0])
    elif len(months) == 2 and found[2] is not None:
        first_month, number = _month(months[0]), _month(months[1])
        year += number < first_month  # Dec/Jan ends in the next year
    else:
        raise _changed(f"unknown meeting month {month[:20]!r}")
    try:
        return date(year, number, last)
    except ValueError:
        raise _changed(f"no such day: {month} {days}") from None


def parse_fed(html: str, now: datetime) -> list[Release]:
    """The statements on the Fed's calendar page, from last year on. The page has one panel per
    year, not in order, and the coming year is at the bottom."""
    page = _FedPage()
    page.feed(html)
    page.close()
    year: int | None = None
    month: str | None = None
    meetings: list[tuple[int, str, str]] = []
    for kind, text in page.found:
        if kind == "year":
            found = _YEAR.match(text)
            if found is not None:
                if month is not None:
                    raise _changed("a month without a date")
                year = int(found[1])
            elif _LIKE_YEAR.search(text):
                raise _changed(f"unknown heading {text[:40]!r}")
        elif kind == "month":
            if month is not None:
                raise _changed("a month without a date")
            month = text
        else:
            if month is None or year is None:
                raise _changed("a date without a month or year")
            meetings.append((year, month, text))
            month = None
    if month is not None:
        raise _changed("a month without a date")

    releases: set[Release] = set()
    listed: Counter[int] = Counter()
    for year, month, days in meetings:
        if year < now.year - 1 or _NO_MEETING.search(days):
            continue
        days = _NOTE.sub("", days).strip()
        releases.add(
            Release(
                eastern(_statement_day(year, month, days), STATEMENT_TIME),
                ReleaseEvent.FOMC_STATEMENT,
            )
        )
        listed[year] += 1
    if listed[now.year] < _MIN_MEETINGS:
        raise _changed(f"only {listed[now.year]} meetings in {now.year}")
    for year, count in listed.items():
        if count > _MAX_MEETINGS:
            raise _changed(f"{count} meetings in {year}")
    return sorted(releases)


class _PlainText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._hidden += tag in ("script", "style")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._hidden:
            self._hidden -= 1

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)


def _plain(text: str) -> str:
    page = _PlainText()
    page.feed(text)
    page.close()
    return " ".join(" ".join(page.parts).split())


def _around(text: str, start: int, end: int) -> str:
    return text[max(0, start - 40) : end + 20].strip()[:_QUOTE_MAX]


def rows_unread(text: str) -> list[str]:
    """What surrounds each date of a BLS page that has a time near it and is not a row we
    understand, wherever it stands. `load` refuses such a page. The worker only warns: a sentence
    such as "the next release, March 10, at 8:30 AM" must not stop the weekly update."""
    plain = _plain(text)
    ends = {row.end() for row in _BLS_ROW.finditer(plain)}
    return [_around(plain, *m.span()) for m in _BLS_TIMED.finditer(plain) if m.end() not in ends]


def dates_without_time(text: str) -> list[str]:
    """What surrounds each date of a BLS page that has no AM/PM time near it: perhaps a row with
    the time written another way, perhaps only a footer. Such a date is not stored."""
    plain = _plain(text)
    timed = [m.span() for m in _BLS_TIMED.finditer(plain)]
    return [
        _around(plain, *m.span())
        for m in _BLS_DATED.finditer(plain)
        if not any(start <= m.start() < end for start, end in timed)
    ]


def parse_bls(text: str, event: ReleaseEvent, now: datetime) -> list[Release]:
    """The releases on a BLS schedule page, saved as HTML or with its table pasted as text:
    every date directly followed by a time, which is New York time."""
    plain = _plain(text)
    found = list(_BLS_ROW.finditer(plain))
    if len(found) < _MIN_ROWS:
        raise _changed(f"only {len(found)} dates with a time")
    # A menu names every release: the page's own heading is the name nearest before its table.
    before = plain[: found[0].start()].lower()
    named = {e: before.rfind(name) for e, name in _BLS_NAMES.items()}
    if named[event] < 0 or named[event] < max(named.values()):
        raise _changed(f"not the schedule of the {NAMES[event]}")
    # Every time among the rows must be a row's. Those before and after are `rows_unread`.
    ends = {row.end() for row in found}
    unread = [
        m
        for m in _BLS_TIME.finditer(plain, found[0].start(), found[-1].end())
        if m.end() not in ends
    ]
    if unread:
        near = _around(plain, *unread[0].span())
        raise _changed(
            f"{len(unread)} times without a date that was understood, the first in: {near!r}"
        )
    releases: set[Release] = set()
    for month, day, year, hour, minute, half in (row.groups() for row in found):
        try:
            on = date(int(year), _month(month), int(day))
            if not 1 <= int(hour) <= 12:
                raise ValueError("no such hour")
            at = time(int(hour) % 12 + (12 if half.lower() == "p" else 0), int(minute))
        except ValueError:
            raise _changed(f"no such time: {month} {day}, {year} {hour}:{minute}") from None
        if on.weekday() >= 5 or not time(6) <= at <= time(18):
            raise _changed(f"not a release time: {month} {day}, {year} {hour}:{minute}")
        releases.add(Release(eastern(on, at), event))
    return sorted(releases)
