"""The price moves on Postgres: the store, what may stand beside a move, and the pruning. Set
SWELLCHART_TEST_DATABASE_URL (see the README) or these are not run. The news and move tables are
shared: they are emptied before and after, so use a database that holds nothing you want."""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta

import pytest
from psycopg_pool import ConnectionPool

from swellchart.domain import NewsHeldBack
from swellchart.moves.rule import Direction, Move
from swellchart.moves.store import PostgresMoveStore
from swellchart.news.store import PostgresNewsStore
from tests.news_fakes import NOW
from tests.test_news_store import pushed

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

MINUTE = timedelta(minutes=1)
MOVE = Move(Direction.DOWN, 5, NOW - 3 * MINUTE, NOW, 100.0, 98.4, 0.016, 0.001, 0.012)


def _empty(pool: ConnectionPool) -> None:
    with pool.connection() as conn:
        conn.execute("delete from price_move")
        conn.execute("delete from news_headline")
        conn.execute("delete from news_source")


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=2, timeout=5, open=True) as pool:
        _empty(pool)
        yield pool
        _empty(pool)


@pytest.fixture
def instrument(pool: ConnectionPool) -> int:
    with pool.connection() as conn:
        found = conn.execute(
            "select id from instrument where key = 'BTCUSDT@bybit-perp'"
        ).fetchone()
    assert found is not None
    return int(found[0])


def test_a_move_and_its_headlines(pool: ConnectionPool, instrument: int) -> None:
    news, moves = PostgresNewsStore(pool), PostgresMoveStore(pool)
    news.save_pushed(
        [
            replace(pushed("shown", "One"), author="example"),
            replace(pushed("desk", "Two", held=NewsHeldBack.WORDS), author="DeItaone"),
            replace(pushed("person", "Three", held=NewsHeldBack.WORDS), author="saylor"),
            replace(pushed("reply", "Four", held=NewsHeldBack.REPLY), author="DeItaone"),
            replace(pushed("late", "Five", after=timedelta(hours=1)), author="example"),
        ]
    )
    until = NOW + 10 * MINUTE
    beside = news.beside(["deitaone"], between=(NOW, until), read_until=until)
    assert sorted(h.first.key for h in beside) == ["desk", "shown"]
    numbers = {h.first.key: h.first.id for h in beside}
    later = (NOW + 30 * MINUTE, NOW + 2 * timedelta(hours=1))
    late = news.beside([], between=later, read_until=later[1])
    assert [h.first.key for h in late] == ["late"]
    # "late" was published a minute before it was listed: an end between the two takes it only
    # while it may still be read.
    listed = NOW + timedelta(hours=1)
    cut = (NOW + 30 * MINUTE, listed - timedelta(seconds=30))
    assert [h.first.key for h in news.beside([], between=cut, read_until=listed)] == ["late"]
    assert news.beside([], between=cut, read_until=cut[1]) == []

    def add() -> int | None:
        return moves.add(
            instrument,
            MOVE,
            detected_at=NOW,
            tree_connected=False,
            headline_ids=[numbers["shown"], 10**12],  # one that is gone is passed over
        )

    number = add()
    assert number is not None
    assert add() is None  # the same minute
    assert moves.link(number, sorted(numbers.values())) == 1
    assert moves.links([number]) == {number: {numbers["shown"]: True, numbers["desk"]: False}}
    last = moves.last(instrument)
    assert last is not None
    assert (last.move, last.detected_at, last.tree_connected) == (MOVE, NOW, False)
    assert moves.detected_since(NOW) == [last]
    assert moves.detected_since(NOW + MINUTE) == []
    assert moves.moves(limit=5) == [last]
    assert moves.moves(limit=5, before=number) == []
    # By when the move ended, both ends included.
    end = MOVE.ended_at
    for after, upto, found in [
        (end, None, [last]),
        (None, end, [last]),
        (end - MINUTE, end + MINUTE, [last]),
        (end + MINUTE, None, []),
        (None, end - MINUTE, []),
    ]:
        assert moves.moves(limit=5, since=after, until=upto) == found, (after, upto)
    assert moves.moves(limit=5, before=number, since=end) == []
    assert sorted(h.first.key for h in news.items(list(numbers.values()))) == ["desk", "shown"]

    # "person" and "reply" go; what stands beside the move stays.
    assert news.prune_held_back(NOW + timedelta(days=40), limit=10) == 2
    assert moves.links([number])[number].keys() == set(numbers.values())
    news.forget()
    assert moves.links([number]) == {number: {}}
