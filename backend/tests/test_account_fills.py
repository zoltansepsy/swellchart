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


def sync(
    exchange: Exchange,
    fills_through: datetime | None = START,
    *,
    budget: int = walking.ROUND_PAGES,
    rounds: int = 200,
) -> tuple[set[str], int]:
    """Round after round as a session makes them, until a walk reaches the end: what was stored,
    and the rounds that took. The store keeps the latest `through` it was ever given."""
    stored: set[str] = set()
    cursor = walking.FillCursor()
    for n in range(1, rounds + 1):
        reached = cursor.start(fills_through, NOW)
        for found, until in walking.walk(
            exchange.read, reached, NOW, pages=lambda: exchange.pages, budget=budget
        ):
            stored |= {f.exec_id for f in found}
            assert until > reached
            cursor.reached(until, NOW)
            reached = until
            fills_through = until if fills_through is None else max(fills_through, until)
        if reached >= NOW:
            return stored, n
    raise AssertionError("never finished")


def spread(count: int, over: timedelta, ending: datetime) -> list[Fill]:
    return [fill(n, ending - over * n / count) for n in range(count)]


def test_the_first_sync_reads_seven_days_and_later_ones_an_hour_again() -> None:
    assert walking.start_of(None, NOW) == NOW - timedelta(days=7)
    assert walking.start_of(NOW, NOW) == NOW - timedelta(hours=1)


def test_a_walk_stops_at_its_budget_but_never_without_progress() -> None:
    dense = spread(20_000, timedelta(days=6), NOW)
    exchange = Exchange(dense)
    first = list(
        walking.walk(
            exchange.read, NOW - timedelta(days=7), NOW, pages=lambda: exchange.pages, budget=1
        )
    )
    assert len(first) == 1
    stored, _ = sync(Exchange(dense), NOW - timedelta(days=7))
    assert len(stored) == 20_000


@pytest.mark.parametrize(
    ("count", "over"),
    [
        (4_000, timedelta(minutes=10)),
        (4_000, timedelta(hours=1)),
        (2_500, timedelta(seconds=50)),
    ],
)
@pytest.mark.parametrize("offset", [timedelta(seconds=s) for s in (0, 17, 1234, 3599)])
def test_a_busy_hour_is_got_past(count: int, over: timedelta, offset: timedelta) -> None:
    fills = spread(count, over, NOW - offset)
    for stored_before in (None, NOW - offset - timedelta(hours=1)):
        stored, rounds = sync(Exchange(fills), stored_before)
        assert stored == {f.exec_id for f in fills}
        assert rounds <= 4, stored_before


def test_a_minute_beyond_the_budget_is_read_to_its_end() -> None:
    fills = spread(2_500, timedelta(seconds=30), NOW - timedelta(minutes=5))
    stored, rounds = sync(Exchange(fills), budget=1)
    assert len(stored) == 2_500
    assert rounds <= 40


def test_a_runaway_minute_is_an_error() -> None:
    exchange = Exchange(spread(1_100, timedelta(seconds=1), NOW), size=1)
    with pytest.raises(BybitError):
        sync(exchange)


@settings(max_examples=60, deadline=None)
@given(
    st.lists(st.tuples(st.integers(0, 30 * 24 * 60), st.integers(1, 60)), max_size=8),
    st.integers(1, 5),
    st.integers(1, 10),
    st.none() | st.integers(0, 30 * 24 * 60),
)
def test_any_arrangement_is_stored_in_full_and_ends(
    clusters: list[tuple[int, int]], size: int, budget: int, stored_until: int | None
) -> None:
    fills = [
        fill(n, START + timedelta(minutes=minute, milliseconds=i))
        for n, (minute, i) in enumerate(
            (minute, i) for minute, count in clusters for i in range(count)
        )
    ]
    through = None if stored_until is None else START + timedelta(minutes=stored_until)
    stored, _ = sync(Exchange(fills, size), through, budget=budget, rounds=2_000)
    first = walking.start_of(through, NOW)
    assert stored >= {f.exec_id for f in fills if first <= f.ts <= NOW}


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
