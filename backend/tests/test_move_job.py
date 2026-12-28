"""The search for sudden moves, the headlines beside them and /price-moves. Invented data."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.api.gaps import get_now
from swellchart.data.store import get_market_reader
from swellchart.domain import (
    InstrumentKind,
    NewsHeldBack,
    NewsKind,
    NewsSource,
    NewsTopic,
    Timeframe,
)
from swellchart.moves.headlines import distinct
from swellchart.moves.job import MARKETS, MoveJob
from swellchart.moves.rule import Bar
from swellchart.moves.store import MemoryMoveStore, get_move_store
from swellchart.news.model import SourceState, build_headlines
from swellchart.news.store import MemoryNewsStore, get_news_store
from tests.conftest import Headers
from tests.data_fakes import BINANCE, BYBIT, MemoryCandleStore, ins
from tests.move_fakes import (
    MINUTE,
    PRICE,
    history,
    minutes,
    moved,
    path,
    put,
    quiet_markets,
)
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


def test_the_pause_does_not_hide_a_fall_after_a_rise(market: Market) -> None:
    rise = path((30, PRICE), (3, PRICE * 1.013))
    market.fall(closes=rise)
    market.run()
    on = [*rise, *path((17, PRICE * 1.013), (3, PRICE * 0.922), start=PRICE * 1.013)]
    market.fall(NOW + 20 * MINUTE, on)
    market.run(FOUND + 20 * MINUTE)
    assert [s.move.direction for s in market.moves.stored] == ["up", "down"]


def test_the_pause_does_not_hide_a_fall_after_a_wick(market: Market) -> None:
    quiet = minutes(NOW, [PRICE] * 33)
    wick = [*quiet[:-1], Bar(quiet[-1].ts, PRICE, PRICE * 0.95, PRICE)]
    put(market.candles, BYBIT, wick)
    put(market.candles, BINANCE, wick)
    market.run()
    on = path((17, PRICE), (3, PRICE * 0.92))
    market.fall(NOW + 20 * MINUTE, on)
    market.run(FOUND + 20 * MINUTE)
    assert [s.move.direction for s in market.moves.stored] == ["up", "down"]


def test_calm_inside_the_pause_counts(market: Market) -> None:
    market.fall()
    market.run()
    # Calm for most of the hour, then a slide that began before the pause was over.
    low = PRICE * 0.984
    on = [*FALL, *path((56, low), (3, low * 0.985), start=low)]
    market.fall(NOW + 59 * MINUTE, on)
    market.run(FOUND + 59 * MINUTE)
    assert len(market.moves.stored) == 1  # inside the pause and not far enough
    market.fall(NOW + 61 * MINUTE, [*on, low * 0.985, low * 0.985])
    market.run(FOUND + 61 * MINUTE)
    assert len(market.moves.stored) == 2


def test_only_the_perpetual_falling_is_nothing(market: Market) -> None:
    moved(market.candles, {BYBIT: FALL, BINANCE: [PRICE] * 33}, NOW)
    market.run()
    assert market.moves.stored == []


def test_a_minute_one_market_lacks_is_judged_when_it_comes(market: Market) -> None:
    market.fall()
    spot = market.candles.frame(BINANCE, Timeframe.M1)
    market.candles.bars[(BINANCE.id, Timeframe.M1)] = spot.head(spot.height - 1)
    market.run()
    assert market.moves.stored == []
    market.fall()
    market.run(FOUND + timedelta(seconds=20))
    assert len(market.moves.stored) == 1


def test_the_usual_is_worked_out_again_each_hour(market: Market) -> None:
    # Half an hour short of two weeks at first (the hour before 11:00); an hour later, enough.
    short = MemoryCandleStore([BINANCE, BYBIT])
    begin = NOW - timedelta(days=14, minutes=30)
    for instrument in (BINANCE, BYBIT):
        put(short, instrument, [b for b in history(NOW) if b.ts >= begin])
    job = MoveJob(short, market.moves, market.news, market.clock)
    market.clock.now = FOUND
    job.run()
    on = path((90, PRICE), (3, PRICE * 0.984))
    moved(short, {BYBIT: on, BINANCE: on}, NOW + timedelta(hours=1))
    market.clock.now = FOUND + timedelta(hours=1)
    job.run()
    assert len(market.moves.stored) == 1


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


def tree(read: timedelta, since: timedelta) -> SourceState:
    """Last heard `read` ago, over a connection that began `since` ago."""
    return SourceState(NewsSource.TREE, NOW, NOW - read, NOW, etag=(NOW - since).isoformat())


@pytest.mark.parametrize(
    ("state", "connected"),
    [
        (tree(timedelta(), timedelta(hours=1)), True),
        (tree(timedelta(minutes=10), timedelta(hours=1)), False),
        # Back only after the time the headlines are taken from had begun.
        (tree(timedelta(), timedelta(minutes=5)), False),
        # Switched off: neither connected nor not.
        (replace(tree(timedelta(), timedelta(hours=1)), switched_off=True), None),
    ],
)
def test_whether_tree_was_connected(
    market: Market, state: SourceState, connected: bool | None
) -> None:
    market.news.sources[NewsSource.TREE] = state
    market.fall()
    market.run()
    assert market.moves.stored[0].tree_connected is connected


def told(*titles: str) -> list[tuple[str, int]]:
    store = MemoryNewsStore()
    # Held back copies would not be shown at all: each stands as its own item here.
    for number, title in enumerate(titles):
        store.save_pushed([pushed(str(number), f"{title} {number}", after=number * MINUTE)])
    rows = [replace(r, title=titles[int(r.key)]) for r in store.stored]
    found = distinct(build_headlines(rows), FOUND + timedelta(hours=1))
    return [(t.shown.title, len(t.others)) for t in found]


def test_the_same_title_stands_once() -> None:
    assert told(
        "SEC approves spot bitcoin fund",
        "Exchange halts withdrawals",
        "BREAKING: SEC APPROVES SPOT BITCOIN FUND!",
        "JUST IN: SEC approves spot bitcoin fund https://example.com/a",
    ) == [
        ("Exchange halts withdrawals", 0),
        ("SEC approves spot bitcoin fund", 2),
    ]


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("SEC approves the spot bitcoin fund", "SEC has not approved the spot bitcoin fund"),
        ("Fed raises rates by a quarter point", "Fed cuts rates by a quarter point"),
        ("Binance halts bitcoin withdrawals", "Binance resumes bitcoin withdrawals"),
        ("Israel strikes Iran", "Iran strikes Israel"),
        ("US CPI rose 3.1% in November", "US CPI rose 3.4% in November"),
        ("Bitcoin fund flows were +5% this week", "Bitcoin fund flows were -5% this week"),
    ],
)
def test_other_news_is_never_joined(one: str, other: str) -> None:
    assert told(one, other) == [(other, 0), (one, 0)]


def answer(client: TestClient, market: Market, headers: Headers) -> dict[str, Any]:
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_move_store] = lambda: market.moves
    app.dependency_overrides[get_news_store] = lambda: market.news
    app.dependency_overrides[get_market_reader] = lambda: market.candles
    app.dependency_overrides[get_now] = lambda: NOW
    (move,) = client.get("/price-moves", headers=headers).json()["moves"]
    return move  # type: ignore[no-any-return]


def test_a_headline_reads_as_when_the_move_was_found(
    client: TestClient, trader: Headers, market: Market
) -> None:
    market.headline("a", "Exchange says bitcoin is safe", NOW - 5 * MINUTE)
    market.fall()
    market.run()
    market.headline("a", "Exchange says bitcoin was stolen", FOUND + 5 * MINUTE)
    market.headline("b", "Bitcoin first wording", FOUND + 6 * MINUTE)
    market.headline("b", "Bitcoin second wording", FOUND + 7 * MINUTE)
    market.run(FOUND + 8 * MINUTE)
    late, early = answer(client, market, trader)["headlines"]
    assert (early["title"], early["at_detection"]) == ("Exchange says bitcoin is safe", True)
    assert early["edited_at"] == "2026-12-25T12:05:12Z"
    assert (late["title"], late["at_detection"]) == ("Bitcoin first wording", False)
    assert late["edited_at"] == "2026-12-25T12:07:12Z"


def test_a_joined_story_was_there_if_one_of_it_was(
    client: TestClient, trader: Headers, market: Market
) -> None:
    market.fall()
    market.run()
    market.headline("late", "Bitcoin exchange is down", FOUND + MINUTE)
    market.run(FOUND + 2 * MINUTE)
    # Read late, listed by its own earlier time: it leads the story, and the other was not there.
    market.moves.headlines[1][market.news.stored[0].id] = False
    market.headline("other", "BREAKING: Bitcoin exchange is down", FOUND + 2 * MINUTE)
    market.moves.link(1, [])
    market.moves.headlines[1][market.news.stored[-1].id] = True
    (headline,) = answer(client, market, trader)["headlines"]
    assert (headline["at_detection"], headline["similar"]) == (True, 1)


def test_at_most_thirty_headlines(client: TestClient, trader: Headers, market: Market) -> None:
    for number in range(33):
        market.headline(str(number), f"Bitcoin item {number}", NOW - timedelta(seconds=10 * number))
    market.fall()
    market.run()
    move = answer(client, market, trader)
    assert (len(move["headlines"]), move["headlines_left_out"]) == (30, 3)
    # The move began three minutes before: the three newest are the furthest from it.
    assert move["headlines"][0]["title"] == "Bitcoin item 3"


def test_a_feed_item_read_late_counts_by_its_own_time(
    client: TestClient, trader: Headers, market: Market
) -> None:
    def read(key: str, published: datetime, at: datetime) -> None:
        state = market.news.sources.get(NewsSource.CFTC)
        if state is None:
            market.news.save_unchanged(
                NewsSource.CFTC, at=NOW - timedelta(hours=1), next_try_at=NOW
            )
        market.news.save_read(
            NewsSource.CFTC,
            [item(key, f"Bitcoin {key}", published=published)],
            received_at=at,
            etag=None,
            last_modified=None,
            next_try_at=at,
        )

    market.fall()
    market.run()
    # Read 45 minutes after the move: published before it, after it, and long before it.
    read("before", NOW - 5 * MINUTE, FOUND + 45 * MINUTE)
    read("after", FOUND + 5 * MINUTE, FOUND + 46 * MINUTE)
    read("old", NOW - timedelta(minutes=30), FOUND + 47 * MINUTE)
    market.run(FOUND + 48 * MINUTE)
    read("too late", NOW - 5 * MINUTE, FOUND + 61 * MINUTE)
    market.run(FOUND + 59 * MINUTE)
    found = {h["title"]: h for h in answer(client, market, trader)["headlines"]}
    assert set(found) == {"Bitcoin before", "Bitcoin after"}
    assert found["Bitcoin after"]["published_at"] == "2026-12-25T12:05:12Z"
    assert found["Bitcoin after"]["listed_at"] == "2026-12-25T12:46:12Z"
    assert (found["Bitcoin after"]["live"], found["Bitcoin after"]["at_detection"]) == (True, False)


def test_the_list(client: TestClient, trader: Headers, market: Market) -> None:
    market.headline("a", "SEC approves a spot fund for bitcoin", NOW - 5 * MINUTE)
    market.headline("b", "BREAKING: SEC approves a spot fund for Bitcoin!", NOW - 4 * MINUTE)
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
    assert client.get("/price-moves?since=2026-12-25T00:00:00Z").status_code == 401
    # Ended then; both ends included.
    end = move["ended_at"]
    for query, count in [
        (f"since={end}", 1),
        (f"until={end}", 1),
        ("since=2026-12-25T11:00:00Z&until=2026-12-25T13:00:00Z", 1),
        ("since=2026-12-25T13:00:00Z", 0),
        ("until=2026-12-25T11:00:00Z", 0),
    ]:
        found = client.get(f"/price-moves?{query}", headers=trader).json()
        assert (len(found["moves"]), found["more"]) == (count, False), query
    for since in (end, "2026-12-25T13:00:00Z"):
        query = f"/price-moves?since={since}&until={end}"
        assert client.get(query, headers=trader).status_code == 422, query
    # Without a time zone nothing can be compared.
    assert client.get("/price-moves?since=2026-12-25T13:00:00", headers=trader).status_code == 422
    stored = market.moves.stored
    stored.append(replace(stored[0], id=stored[0].id + 1))
    first = client.get(f"/price-moves?since={end}&limit=1", headers=trader).json()
    assert ([m["id"] for m in first["moves"]], first["more"]) == ([2], True)
    rest = client.get(f"/price-moves?since={end}&limit=1&before=2", headers=trader).json()
    assert ([m["id"] for m in rest["moves"]], rest["more"]) == ([1], False)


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
