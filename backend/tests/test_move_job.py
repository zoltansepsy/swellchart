"""The search for sudden moves, the headlines beside them and /price-moves. Invented data."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.api.gaps import get_now
from swellchart.data.store import get_market_reader
from swellchart.domain import InstrumentKind, NewsHeldBack, NewsKind, NewsSource, NewsTopic
from swellchart.moves.headlines import distinct
from swellchart.moves.job import MARKETS, MoveJob
from swellchart.moves.store import MemoryMoveStore, get_move_store
from swellchart.news.model import SourceState, build_headlines
from swellchart.news.store import MemoryNewsStore, get_news_store
from tests.conftest import Headers
from tests.data_fakes import BINANCE, BYBIT, MemoryCandleStore, ins
from tests.move_fakes import MINUTE, PRICE, moved, path, quiet_markets
from tests.news_fakes import NOW, Clock, item
from tests.test_news_store import pushed

ETHER = ins(6, "ETHUSDT@bybit-perp", InstrumentKind.PERP)
ETHER_SPOT = ins(7, "ETHUSDT@binance-spot", InstrumentKind.SPOT)
FALL = path((30, PRICE), (3, PRICE * 0.984))
FOUND = NOW + timedelta(seconds=12)


class Market:
    def __init__(self) -> None:
        self.candles = MemoryCandleStore([BINANCE, BYBIT, ETHER, ETHER_SPOT])
        self.news = MemoryNewsStore()
        self.moves = MemoryMoveStore(self.news.of_moves)
        self.clock = Clock(FOUND)
        self.job = MoveJob(self.candles, self.moves, self.news, self.clock)
        quiet_markets(self.candles, [BINANCE, BYBIT, ETHER, ETHER_SPOT])

    def fall(self, end: datetime = NOW, closes: list[float] = FALL) -> None:
        moved(self.candles, {BYBIT: closes, BINANCE: closes}, end)

    def run(self, at: datetime = FOUND) -> None:
        self.clock.now = at
        self.job.run()

    def headline(
        self,
        key: str,
        title: str,
        at: datetime,
        *,
        author: str = "example",
        held: NewsHeldBack | None = None,
        kind: NewsKind = NewsKind.POST,
    ) -> None:
        self.news.save_pushed(
            [
                replace(
                    pushed(key, title, held=held, author=author),
                    kind=kind,
                    link=f"https://x.com/{author}/status/1",
                    published_at=at,
                    received_at=at,
                    seen_after=at - MINUTE,
                )
            ]
        )

    def beside(self, move_id: int = 1) -> dict[str, bool]:
        rows = {r.id: r.key for r in self.news.stored}
        return {rows[i]: there for i, there in self.moves.headlines[move_id].items()}


@pytest.fixture
def market() -> Market:
    return Market()


def test_a_move_is_stored_once(market: Market) -> None:
    market.run(NOW - timedelta(seconds=48))  # quiet so far
    assert market.moves.stored == []
    market.fall()
    market.run()
    market.run(FOUND + timedelta(seconds=20))
    (stored,) = market.moves.stored
    assert (stored.instrument_id, stored.detected_at) == (BYBIT.id, FOUND)
    assert stored.move.size == pytest.approx(0.016)
    assert stored.tree_connected is None
    # The next minute is the same move: inside the pause and no further.
    market.fall(NOW + MINUTE, [*FALL, PRICE * 0.984])
    market.run(FOUND + MINUTE)
    assert len(market.moves.stored) == 1


def test_a_move_that_goes_further_is_a_new_one(market: Market) -> None:
    market.fall()
    market.run()
    on = [*FALL, *path((6, PRICE * 0.984), (3, PRICE * 0.95), start=PRICE * 0.984)]
    market.fall(NOW + 9 * MINUTE, on)
    market.run(FOUND + 9 * MINUTE)
    assert len(market.moves.stored) == 2


def test_nothing_about_old_moves_after_an_outage(market: Market) -> None:
    market.fall()
    market.run(NOW + 3 * MINUTE)
    assert market.moves.stored == []


def test_another_watched_market_never_starts_a_move(market: Market) -> None:
    assert MARKETS == (("BTCUSDT@bybit-perp", "BTCUSDT@binance-spot"),)
    moved(market.candles, {ETHER: FALL, ETHER_SPOT: FALL}, NOW)
    market.fall(closes=[PRICE] * 33)
    market.run()
    assert market.moves.stored == []


def test_no_detection_without_two_weeks(market: Market) -> None:
    short = MemoryCandleStore([BINANCE, BYBIT])
    moved(short, {BYBIT: FALL, BINANCE: FALL}, NOW)
    MoveJob(short, market.moves, market.news, market.clock).run()
    assert market.moves.stored == []


def test_the_headlines_of_the_time_and_how_they_grow(market: Market) -> None:
    begin = NOW - 3 * MINUTE
    market.headline("early", "Alpha thing", begin - 11 * MINUTE)
    market.headline("lead", "Bravo thing", begin - 10 * MINUTE)
    market.headline("desk", "Charlie", begin, author="DeItaone", held=NewsHeldBack.WORDS)
    market.headline("president", "Delta", begin, author="realDonaldTrump", held=NewsHeldBack.WORDS)
    market.headline("person", "Echo", begin, author="saylor", held=NewsHeldBack.WORDS)
    market.headline("stranger", "Foxtrot", begin, held=NewsHeldBack.ACCOUNT)
    market.headline("reply", "Golf", begin, author="DeItaone", held=NewsHeldBack.REPLY)
    market.news.save_read(
        NewsSource.COINDESK,
        [item("feed", "Hotel bitcoin news")],
        received_at=begin,
        etag=None,
        last_modified=None,
        next_try_at=NOW,
    )
    market.fall()
    market.run()
    there = {"lead": True, "desk": True, "president": True, "feed": True}
    assert market.beside() == there

    market.headline("later", "India thing", FOUND + 10 * MINUTE)
    market.headline("late", "Juliett thing", FOUND + 11 * MINUTE)
    market.run(FOUND + 12 * MINUTE)
    assert market.beside() == {**there, "later": False}
    # What stands beside a move is never pruned, held back or not.
    assert market.news.prune_held_back(NOW + timedelta(days=40), limit=10) == 3
    assert {r.key for r in market.news.stored} >= {"desk", "president"}


@pytest.mark.parametrize(
    ("state", "connected"),
    [
        (SourceState(NewsSource.TREE, NOW, NOW, NOW), True),
        (SourceState(NewsSource.TREE, NOW, NOW - timedelta(minutes=10), NOW), False),
    ],
)
def test_whether_tree_was_connected(market: Market, state: SourceState, connected: bool) -> None:
    market.news.sources[NewsSource.TREE] = state
    market.fall()
    market.run()
    assert market.moves.stored[0].tree_connected is connected


def told(*titles: str) -> list[tuple[str, int]]:
    store = MemoryNewsStore()
    for number, title in enumerate(titles):
        store.save_pushed([pushed(str(number), title, after=number * MINUTE)])
    # Equal titles are held back by the store; here they all count.
    return [(t.headline.first.title, t.similar) for t in distinct(build_headlines(store.stored))]


def test_one_story_stands_once() -> None:
    assert told(
        "SEC approves a spot fund for bitcoin",
        "Exchange halts withdrawals",
        "BREAKING: SEC APPROVES SPOT BITCOIN FUND",
    ) == [
        ("Exchange halts withdrawals", 0),
        ("SEC approves a spot fund for bitcoin", 1),
    ]
    # Another figure is other news.
    assert len(told("US CPI rose 3.1% in November", "US CPI rose 3.4% in November")) == 2


def test_the_list(client: TestClient, trader: Headers, market: Market) -> None:
    market.headline("a", "SEC approves a spot fund for bitcoin", NOW - 5 * MINUTE)
    market.headline("b", "BREAKING: SEC approves spot bitcoin fund", NOW - 4 * MINUTE)
    market.fall()
    market.run()
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_move_store] = lambda: market.moves
    app.dependency_overrides[get_news_store] = lambda: market.news
    app.dependency_overrides[get_market_reader] = lambda: market.candles
    app.dependency_overrides[get_now] = lambda: NOW

    assert client.get("/price-moves").status_code == 401
    (move,) = client.get("/price-moves", headers=trader).json()["moves"]
    assert (move["instrument"], move["direction"]) == (BYBIT.key, "down")
    assert move["detected_at"] == "2026-12-25T12:00:12Z"
    (headline,) = move["headlines"]
    assert headline["title"] == "SEC approves a spot fund for bitcoin"
    assert (headline["similar"], headline["at_detection"]) == (1, True)
    assert (headline["name"], headline["author"]) == ("Tree News", "example")
    assert headline["topic"] == NewsTopic.ETF
    assert client.get("/price-moves?before=1", headers=trader).json()["moves"] == []
    assert client.get("/price-moves?limit=101", headers=trader).status_code == 422


def test_counts_plans_sizes_and_backtests_read_no_news_and_no_moves() -> None:
    code = (
        "import sys, importlib, pkgutil\n"
        "for name in ('swellchart.waves', 'swellchart.planner', 'swellchart.backtest'):\n"
        "    package = importlib.import_module(name)\n"
        "    for found in pkgutil.walk_packages(getattr(package, '__path__', []), name + '.'):\n"
        "        importlib.import_module(found.name)\n"
        "print(sorted(m for m in sys.modules "
        "if m.startswith(('swellchart.news', 'swellchart.moves'))))\n"
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "[]"
