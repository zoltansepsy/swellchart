"""Walks the executions since the last sync, oldest window first (M9·1). Pure but for the read it
is given.

Bybit answers newest first, so a window counts only when all of its pages were read: then, and only
then, may `fills_through` move to its end.

A walk has a budget of pages, so a busy stretch takes several. `FillCursor` keeps how far the last
one got, and the next goes on from there: the late hour is read again only after a walk that
reached its end, or a busy hour would be read over and over and nothing after it.

A catch-up's later rounds do not look behind the place already reached, so a fill that Bybit lists
late would be lost. `FillCursor.complete` therefore holds `fills_through` back to the time the
catch-up's first round began: the walk after the catch-up starts an hour before that, and reads it.
The mark is what is stored, so this holds across a restart too.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime, timedelta

from swellchart.account.errors import BybitError
from swellchart.account.model import Fill

FIRST_SYNC = timedelta(days=7)  # the most one request covers
LATE_ROWS = timedelta(hours=1)  # read again: Bybit may list a fill after its time
MAX_WINDOW = timedelta(days=7)
MIN_WINDOW = timedelta(minutes=1)
WINDOW_PAGES = 20
# A window of a minute or less is read to its end by cursor, whatever the budget: nothing smaller
# can be asked for. The limit is only there to end a runaway list.
SMALLEST_WINDOW_PAGES = 1000  # 100,000 fills within a minute
ROUND_PAGES = 60  # of windows that were read in full
ROUND_PAGES_WITH_WASTED = 300  # those of windows that turned out too big included

# read(start, end, max_pages): every fill of the window, or None when the pages were not enough.
Read = Callable[[datetime, datetime, int], list[Fill] | None]


def start_of(fills_through: datetime | None, now: datetime) -> datetime:
    return now - FIRST_SYNC if fills_through is None else fills_through - LATE_ROWS


class FillCursor:
    """One session's place in the executions."""

    def __init__(self) -> None:
        self._reached: datetime | None = None  # by a walk that has not finished
        self._began: datetime | None = None  # when the first walk of this catch-up ran

    def start(self, fills_through: datetime | None, now: datetime) -> datetime:
        if fills_through is None:  # nothing stored, or forgotten
            self._reached = None
        if self._reached is None:
            self._began = now
        return self._reached or start_of(fills_through, now)

    def complete(self, through: datetime) -> datetime:
        """What may be stored as `fills_through`. A catch-up's later rounds do not look behind the
        place already reached, so nothing after its first round is complete until it is read
        again."""
        return through if self._began is None else min(through, self._began)

    def reached(self, through: datetime, end: datetime) -> None:
        if through < end:
            self._reached = through
        else:
            self._reached = self._began = None


def walk(
    read: Read,
    start: datetime,
    end: datetime,
    *,
    pages: Callable[[], int],
    budget: int = ROUND_PAGES,
) -> Iterator[tuple[list[Fill], datetime]]:
    """Yields `(fills, through)`: all the fills from `start` up to `through`. `pages` says how
    many pages have been read so far. The walk ends short of `end` once it has used its budget,
    but never before one window is done, so that a walk that goes on from `through` gets further."""
    began = pages()
    used = 0  # by the windows that were read in full
    width = MAX_WINDOW
    done = False
    while start < end and not (
        done and (used >= budget or pages() - began >= ROUND_PAGES_WITH_WASTED)
    ):
        until = min(start + width, end)
        smallest = until - start <= MIN_WINDOW
        before = pages()
        found = read(start, until, SMALLEST_WINDOW_PAGES if smallest else WINDOW_PAGES)
        if found is None:
            if smallest:
                raise BybitError("unexpected", "too many executions")
            width = max((until - start) / 4, MIN_WINDOW)
            continue
        used += pages() - before
        yield found, until
        start, done = until, True
        width = min(width * 2, MAX_WINDOW)
