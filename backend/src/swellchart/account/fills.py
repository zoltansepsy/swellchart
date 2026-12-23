"""Walks the executions since the last sync, oldest window first (M9·1). Pure but for the read it
is given.

Bybit answers newest first, so a window counts only when all of its pages were read: then, and only
then, may `fills_through` move to its end.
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
SMALLEST_WINDOW_PAGES = 200  # 20,000 fills within a minute
ROUND_PAGES = 60

# read(start, end, max_pages): every fill of the window, or None when the pages were not enough.
Read = Callable[[datetime, datetime, int], list[Fill] | None]


def start_of(fills_through: datetime | None, now: datetime) -> datetime:
    return now - FIRST_SYNC if fills_through is None else fills_through - LATE_ROWS


def walk(
    read: Read,
    start: datetime,
    end: datetime,
    *,
    pages: Callable[[], int],
    budget: int = ROUND_PAGES,
) -> Iterator[tuple[list[Fill], datetime]]:
    """Yields `(fills, through)`: all the fills up to `through`. `pages` says how many pages have
    been read so far. Once `budget` of them are used the rest waits for the next walk, but never
    before one window is done, so that every walk gets further."""
    began = pages()
    width = MAX_WINDOW
    done = False
    while start < end and not (done and pages() - began >= budget):
        until = min(start + width, end)
        smallest = until - start <= MIN_WINDOW
        found = read(start, until, SMALLEST_WINDOW_PAGES if smallest else WINDOW_PAGES)
        if found is None:
            if smallest:
                raise BybitError("unexpected", "too many executions")
            width = max((until - start) / 4, MIN_WINDOW)
            continue
        yield found, until
        start, done = until, True
        width = min(width * 2, MAX_WINDOW)
