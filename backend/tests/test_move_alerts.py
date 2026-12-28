"""Telegram messages about sudden moves: their words and their limits. Invented data."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote
from uuid import UUID

import pytest
from apscheduler.schedulers.background import BackgroundScheduler

from swellchart.domain import AlertStatus, AlertType, NewsKind, ReleaseEvent
from swellchart.env import Env
from swellchart.moves.alerts import MoveAlertJob
from swellchart.moves.messages import NO_HEADLINE, NOT_CONNECTED, NOT_IN_USE, usual_line
from swellchart.moves.rule import Direction, Move
from swellchart.moves.store import MemoryMoveStore
from swellchart.news.store import MemoryNewsStore
from swellchart.releases.model import Release
from swellchart.worker import move_jobs
from tests.alert_fakes import MemoryAlertStore
from tests.conftest import ADMIN_ID, TRADER_ID
from tests.data_fakes import BYBIT, MemoryCandleStore
from tests.news_fakes import NOW
from tests.test_news_store import pushed

MINUTE = timedelta(minutes=1)
WEB = "https://app.example"


def move(end: datetime, size: float = 0.018, direction: Direction = Direction.DOWN) -> Move:
    return Move(direction, 5, end - 5 * MINUTE, end, 87_984.0, 86_400.0, size, 0.002, 0.012)


class World:
    def __init__(self, **settings: Any) -> None:
        self.alerts = MemoryAlertStore()
        self.news = MemoryNewsStore()
        self.moves = MemoryMoveStore(self.news.of_moves)
        self.now = NOW
        self.near: list[Release] = []
        self.member(TRADER_ID, **{"price_move": True, **settings})

    def member(self, who: UUID, **settings: Any) -> None:
        self.alerts.link(who)
        self.alerts.settings[who] = {"alerts": settings}

    def headline(
        self, title: str, *, author: str = "example", link: str | None = None, ago: int = 5
    ) -> int:
        at = self.now - ago * MINUTE
        self.news.save_pushed(
            [
                replace(
                    pushed(str(len(self.news.stored)), title, author=author),
                    kind=NewsKind.POST,
                    link=link or f"https://x.com/{author}/status/1",
                    published_at=at,
                    received_at=at,
                )
            ]
        )
        return self.news.stored[-1].id

    def happen(
        self, size: float = 0.018, *, headlines: Sequence[int] = (), tree: bool | None = True
    ) -> None:
        """A move that ended a moment ago, found now."""
        found = self.moves.add(
            BYBIT.id,
            move(self.now - timedelta(seconds=12), size),
            detected_at=self.now,
            tree_connected=tree,
            headline_ids=headlines,
        )
        assert found is not None

    def run(self) -> int:
        return MoveAlertJob(
            self.alerts,
            self.moves,
            self.news,
            MemoryCandleStore(),
            web_url=WEB,
            clock=lambda: self.now,
            releases=lambda now: self.near,
        ).run()

    def later(self, **by: float) -> None:
        self.now += timedelta(**by)

    def texts(self, who: UUID = TRADER_ID) -> list[str]:
        return [r.draft.message for r in self.alerts.rows if r.draft.user_id == who]


def test_off_by_default() -> None:
    world = World()
    world.member(ADMIN_ID)
    world.happen()
    assert world.run() == 1
    assert world.texts(ADMIN_ID) == []


def test_the_message_with_headlines() -> None:
    world = World()
    numbers = [world.headline("A large exchange halts withdrawals")]
    world.happen(headlines=numbers)
    assert world.run() == 1
    assert world.run() == 0  # once per move
    assert world.texts() == [
        "<b>Bitcoin fell 1.8% in 5 minutes (11:54 to 11:59 UTC), to 86,400.</b>\n"
        "Usual for this hour: about 0.2% within any 5 minutes.\n"
        "Published around that time:\n"
        "11:55 UTC · Post by @⁠example: &quot;A large exchange halts withdrawals&quot;\n"
        "Close in time does not prove the cause. Context, not a signal.\n"
        f'<a href="{WEB}/chart?instrument={quote(BYBIT.key, safe="")}">Open in Swellchart</a>'
    ]
    (row,) = world.alerts.rows
    assert row.draft.type is AlertType.PRICE_MOVE
    assert row.draft.summary == ("Bitcoin fell 1.8% in 5 minutes (11:54 to 11:59 UTC), to 86,400.")


@pytest.mark.parametrize("tree", [True, False, None])
def test_without_headlines_and_without_tree(tree: bool | None) -> None:
    world = World(timezone="Europe/Budapest")
    world.happen(tree=tree)
    world.run()
    (text,) = world.texts()
    assert "(12:54 to 12:59 CET)" in text
    assert f"\n{NO_HEADLINE}\n" in text
    assert (NOT_CONNECTED in text) is (tree is False)
    assert (NOT_IN_USE in text) is (tree is None)
    assert text.count("Context, not a signal.") == 1
    assert "prove the cause" not in text


def test_three_headlines_and_nothing_that_becomes_a_link() -> None:
    world = World()
    numbers = [
        world.headline('<b>Claim</b> at http://evil.example/x & "@admin" *now* _here_'),
        world.headline("Second thing", ago=4),
        world.headline("Third thing", ago=3),
        world.headline("Fourth thing", ago=2),
    ]
    world.happen(headlines=numbers)
    world.run()
    (text,) = world.texts()
    assert text.count("Post by") == 3
    assert "Fourth" not in text  # the three nearest the start of the move
    line = next(s for s in text.split("\n") if "Claim" in s)
    assert "&lt;b&gt;Claim&lt;/\u2060b&gt;" in line
    assert "http:⁠//⁠evil.⁠example/x &amp; &quot;@⁠admin&quot; *now* _here_" in line
    assert "<" not in line


@pytest.mark.parametrize(
    ("zone", "end"), [("Europe/Budapest", "01:00"), ("America/New_York", "19:00")]
)
def test_the_fifth_names_the_end_of_the_day_in_the_members_time(zone: str, end: str) -> None:
    world = World(timezone=zone)
    for _ in range(5):
        world.happen()
        world.run()
        world.later(minutes=61)
    assert (
        f"No more messages about sudden moves until {end} (your time). The app goes on "
        in (world.texts()[-1])
    )


@pytest.mark.parametrize(
    ("usual", "said"),
    [(0.0004, "less than 0.1%"), (0.0005, "about 0.1%"), (0.002, "about 0.2%")],
)
def test_the_usual_size(usual: float, said: str) -> None:
    line = usual_line(replace(move(NOW), usual=usual))
    assert line == f"Usual for this hour: {said} within any 5 minutes."


def test_the_release_line() -> None:
    world = World()
    world.near = [Release(NOW + 30 * MINUTE, ReleaseEvent.CPI)]
    world.happen()
    world.run()
    assert "moves are larger than usual around releases." in world.texts()[0]


def test_quiet_hours_drop_it_for_good() -> None:
    world = World(quiet_hours=("11:00", "12:05"))
    world.happen()
    assert world.run() == 0
    world.later(minutes=6)  # quiet is over, the move is still young
    assert world.run() == 0


def test_an_old_move_is_not_told() -> None:
    world = World()
    world.happen()
    world.later(minutes=10)
    assert world.run() == 0


def test_not_sent_in_time_it_is_dropped() -> None:
    world = World()
    world.happen()
    world.run()
    world.later(minutes=9, seconds=48)
    assert [len(c.alerts) for c in world.alerts.claim_due(world.now, 10)] == []
    assert world.alerts.rows[0].status is AlertStatus.EXPIRED


def test_one_an_hour_and_once_more_for_one_twice_as_large() -> None:
    world = World()
    world.happen(0.018)
    assert world.run() == 1
    world.later(minutes=20)
    world.happen(0.035)  # not quite twice
    assert world.run() == 0
    world.later(minutes=20)
    world.happen(0.036)
    assert world.run() == 1
    world.later(minutes=15)
    world.happen(0.09)  # only once in an hour
    assert world.run() == 0
    world.later(minutes=61)
    world.happen(0.012)
    assert world.run() == 1


def test_five_a_day_and_the_fifth_says_so() -> None:
    world = World()
    for _ in range(5):
        world.happen()
        assert world.run() == 1
        world.later(minutes=61)
    end = "No more messages about sudden moves until 00:00 (your time)."
    assert [end in t for t in world.texts()] == [False] * 4 + [True]
    world.happen(0.2)
    assert world.run() == 0
    world.later(hours=12)  # past midnight UTC
    world.happen()
    assert world.run() == 1


def test_a_message_that_never_left_does_not_count() -> None:
    world = World()
    world.happen()
    world.run()
    world.alerts.rows[0].status = AlertStatus.EXPIRED
    world.later(minutes=2)
    world.happen()
    assert world.run() == 1


def test_one_members_error_does_not_stop_the_next(caplog: pytest.LogCaptureFixture) -> None:
    world = World()
    world.member(ADMIN_ID, price_move=True)
    world.happen(headlines=[world.headline("Secretword")])
    calls: list[UUID] = []
    commit = world.alerts.commit_move_alerts

    def once(drafts: Any, now: datetime) -> int:
        calls.append(drafts[0].user_id)
        if len(calls) == 1:
            raise RuntimeError(drafts[0].message)
        return commit(drafts, now)

    world.alerts.commit_move_alerts = once  # type: ignore[method-assign]
    assert world.run() == 1
    assert "Secretword" not in caplog.text


def test_news_alerts_take_tree_only_when_asked() -> None:
    from tests.test_news_alerts import World as NewsWorld

    for asked in (False, True):
        world = NewsWorld(news_tree=asked)
        world.now += 5 * MINUTE
        world.news.save_pushed(
            [
                replace(
                    pushed("t", "Spot ETF @someone", author="example"),
                    link="https://x.com/example/status/1",
                    received_at=world.now,
                    published_at=world.now,
                )
            ]
        )
        assert world.run() == (1 if asked else 0)
        if asked:
            (text,) = world.texts()
            assert "Post by @⁠example: &quot;Spot ETF @⁠someone&quot;" in text
            assert "Tree News, received" in text


@pytest.mark.parametrize(
    ("token", "search_fails", "queued"),
    [("123:abc", False, 1), ("", False, 0), ("123:abc", True, 1)],
)
def test_the_job_of_the_worker(
    monkeypatch: pytest.MonkeyPatch, token: str, search_fails: bool, queued: int
) -> None:
    world = World()

    class Search:
        def __init__(self, *args: Any) -> None: ...

        def run(self) -> None:
            if search_fails:
                raise RuntimeError("no candles")
            world.happen()

    if search_fails:
        world.happen()  # found by an earlier run
    monkeypatch.setattr(move_jobs, "MoveJob", Search)
    monkeypatch.setattr(move_jobs, "releases_now", lambda *args: lambda now: ())
    scheduler = BackgroundScheduler(timezone="UTC")
    move_jobs.add_move_job(
        scheduler,
        clock=lambda: world.now,
        reader=MemoryCandleStore(),
        store=world.moves,
        news=world.news,
        env=Env(_env_file=None, telegram_bot_token=token),
        alerts=world.alerts,
    )
    [job] = scheduler.get_jobs()
    job.func()
    assert len(world.alerts.rows) == queued
