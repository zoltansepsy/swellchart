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
            complete = cursor.complete(until)
            cursor.reached(until, NOW)
            reached = until
            fills_through = complete if fills_through is None else max(fills_through, complete)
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


# Late fills --------------------------------------------------------------------------------------


class LateExchange(Exchange):
    """Lists a fill only from `ts + delay` on; the clock is what `now` says."""

    def __init__(self, fills: list[tuple[Fill, timedelta]], size: int = 100) -> None:
        super().__init__([], size)
        self.listed = fills
        self.now = NOW

    def read(self, start: datetime, end: datetime, max_pages: int) -> list[Fill] | None:
        self.fills = [f for f, delay in self.listed if f.ts + delay <= self.now]
        return super().read(start, end, max_pages)


class Store:
    """What the session and the database keep between rounds."""

    def __init__(self, fills_through: datetime | None = START) -> None:
        self.fills_through = fills_through
        self.stored: set[str] = set()
        self.cursor = walking.FillCursor()

    def round(self, exchange: LateExchange, *, budget: int = 1) -> bool:
        """One round; True when the walk reached its end."""
        now = exchange.now
        reached = self.cursor.start(self.fills_through, now)
        for found, until in walking.walk(
            exchange.read, reached, now, pages=lambda: exchange.pages, budget=budget
        ):
            self.stored |= {f.exec_id for f in found}
            complete = self.cursor.complete(until)
            self.fills_through = max(self.fills_through or complete, complete)
            self.cursor.reached(until, now)
            reached = until
        return reached >= now


@pytest.mark.parametrize("restart_after", [None, 5])
def test_a_fill_listed_late_behind_a_catch_up_is_read(restart_after: int | None) -> None:
    # A burst makes the walk take rounds. The fill just before it is listed 40 minutes late:
    # after the first round passed its time, and over an hour before the catch-up ends.
    late = fill(999_999, NOW - timedelta(minutes=5))
    burst = spread(3_000, timedelta(minutes=4), NOW)
    exchange = LateExchange(
        [(f, timedelta()) for f in burst] + [(late, timedelta(minutes=40))], size=10
    )
    store = Store(NOW - timedelta(hours=2))
    first = exchange.now
    rounds = 0
    while not store.round(exchange):
        rounds += 1
        assert store.fills_through is not None
        assert store.fills_through <= first
        if rounds == restart_after:
            store.cursor = walking.FillCursor()
            first = exchange.now + timedelta(minutes=5)
        exchange.now += timedelta(minutes=5)
    assert rounds >= 3
    assert exchange.now - late.ts > walking.LATE_ROWS
    for _ in range(40):
        exchange.now += timedelta(minutes=5)
        store.round(exchange)
    assert store.stored == {f.exec_id for f, _ in exchange.listed}


def test_a_one_round_walk_marks_its_end() -> None:
    exchange = LateExchange([])
    store = Store(NOW - timedelta(hours=2))
    assert store.round(exchange)
    assert store.fills_through == NOW


def test_a_failed_save_moves_neither_the_mark_nor_the_place() -> None:
    cursor = walking.FillCursor()
    start = cursor.start(START, NOW)
    cursor.complete(NOW - timedelta(days=20))  # the save that follows fails: nothing is recorded
    assert cursor.start(START, NOW + timedelta(minutes=5)) == start


@settings(max_examples=40, deadline=None)
@given(
    st.lists(st.tuples(st.integers(0, 28 * 24 * 60), st.integers(0, 60)), max_size=60),
    st.integers(1, 5),
    st.integers(1, 4),
    st.lists(st.integers(1, 40), max_size=4),
)
def test_everything_listed_within_an_hour_is_stored_once_caught_up(
    rows: list[tuple[int, int]], size: int, budget: int, restarts: list[int]
) -> None:
    """Fills up to an hour late, any budget, restarts at any round."""
    base = NOW - timedelta(days=28)
    listed = [
        (fill(n, base + timedelta(minutes=minute)), timedelta(minutes=delay))
        for n, (minute, delay) in enumerate(rows)
    ]
    exchange = LateExchange(listed, size)
    store = Store(base - timedelta(days=1))
    caught_up = 0
    for n in range(1, 3_000):
        if n in restarts:
            store.cursor = walking.FillCursor()
        caught_up = caught_up + 1 if store.round(exchange, budget=budget) else 0
        if caught_up >= 3 and n > 40:
            break
        exchange.now += timedelta(minutes=5)
    else:
        raise AssertionError("never finished")
    assert store.stored == {f.exec_id for f, d in listed if f.ts + d <= exchange.now}
