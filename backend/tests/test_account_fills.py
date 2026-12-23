"""Walking the executions: every fill once, and never past what was not read (M9·1)."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.account import fills as walking
from swellchart.account import parse
from swellchart.account.errors import BybitError
from swellchart.account.model import Fill
from tests.bybit_fakes import EXECUTION, NOW

START = NOW - timedelta(days=30)
_FILL = parse.fill(EXECUTION)
assert _FILL is not None


def fill(n: int, ts: datetime) -> Fill:
    assert _FILL is not None
    return replace(_FILL, exec_id=str(n), ts=ts)


class Exchange:
    """Pages of `size` fills; counts the pages it was asked for."""

    def __init__(self, fills: list[Fill], size: int = 100, fail_after: int | None = None) -> None:
        self.fills, self.size, self.fail_after = fills, size, fail_after
        self.pages = 0
        self.windows: list[tuple[datetime, datetime]] = []

    def read(self, start: datetime, end: datetime, max_pages: int) -> list[Fill] | None:
        assert end - start <= walking.MAX_WINDOW
        if self.fail_after is not None and len(self.windows) >= self.fail_after:
            raise BybitError("unavailable", "/v5/execution/list")
        self.windows.append((start, end))
        found = [f for f in self.fills if start <= f.ts <= end]
        needed = max(1, math.ceil(len(found) / self.size))
        self.pages += min(needed, max_pages)
        return None if needed > max_pages else found


def sync(exchange: Exchange, start: datetime = START) -> tuple[set[str], list[datetime]]:
    """Walks round after round until the end is reached."""
    stored: set[str] = set()
    through = [start]
    for _ in range(200):
        for found, until in walking.walk(
            exchange.read, through[-1], NOW, pages=lambda: exchange.pages
        ):
            stored |= {f.exec_id for f in found}
            assert until > through[-1]
            through.append(until)
        if through[-1] >= NOW:
            return stored, through
    raise AssertionError("never finished")


def test_the_first_sync_reads_seven_days_and_later_ones_an_hour_again() -> None:
    assert walking.start_of(None, NOW) == NOW - timedelta(days=7)
    assert walking.start_of(NOW, NOW) == NOW - timedelta(hours=1)


def test_a_round_stops_at_its_budget_but_never_without_progress() -> None:
    dense = [fill(n, NOW - timedelta(seconds=30 * n)) for n in range(20_000)]
    exchange = Exchange(dense)
    first = list(
        walking.walk(
            exchange.read, NOW - timedelta(days=7), NOW, pages=lambda: exchange.pages, budget=1
        )
    )
    assert len(first) == 1
    stored, _ = sync(Exchange(dense), NOW - timedelta(days=7))
    assert len(stored) == 20_000


def test_too_many_in_one_minute_is_an_error() -> None:
    exchange = Exchange([fill(n, NOW - timedelta(seconds=1)) for n in range(300)], size=1)
    with pytest.raises(BybitError):
        sync(exchange)


@settings(max_examples=60, deadline=None)
@given(
    st.lists(st.integers(0, 30 * 24 * 60), max_size=300),
    st.integers(1, 100),
)
def test_every_fill_is_stored_once(minutes: list[int], size: int) -> None:
    fills = [fill(n, START + timedelta(minutes=m)) for n, m in enumerate(minutes)]
    fits = max((minutes.count(m) for m in minutes), default=0) <= 2 * size * 100
    if fits:
        stored, _ = sync(Exchange(fills, size))
        assert stored == {f.exec_id for f in fills}


@settings(max_examples=40, deadline=None)
@given(st.lists(st.integers(0, 30 * 24 * 60), max_size=200), st.integers(0, 6))
def test_a_failure_never_moves_past_what_was_not_read(minutes: list[int], after: int) -> None:
    fills = [fill(n, START + timedelta(minutes=m)) for n, m in enumerate(minutes)]
    exchange = Exchange(fills, 10, fail_after=after)
    stored: set[str] = set()
    through = START
    try:
        for found, until in walking.walk(exchange.read, START, NOW, pages=lambda: exchange.pages):
            stored |= {f.exec_id for f in found}
            through = until
    except BybitError:
        pass
    assert {f.exec_id for f in fills if f.ts <= through} <= stored or through == START
