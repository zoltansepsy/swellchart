"""News alerts and the headlines of the daily brief (#114): what counts is `marking_version`."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from psycopg import errors

from swellchart.alerts.model import AlertDraft
from swellchart.domain import AlertReason, AlertStatus, AlertType, NewsSource
from swellchart.env import Env
from swellchart.news.alerts import NewsAlertJob, brief_news
from swellchart.news.model import FeedItem
from swellchart.news.store import MemoryNewsStore
from swellchart.news.text import LIMIT_REACHED, TOPIC_NAMES, brief_line, harmless
from swellchart.worker.news_jobs import add_news_job
from tests.alert_fakes import WEB, MemoryAlertStore
from tests.conftest import ADMIN_ID, TRADER_ID
from tests.news_fakes import NOW, item
from tests.test_news_store import pushed

CD, SEC, FED = NewsSource.COINDESK, NewsSource.SEC, NewsSource.FED
MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)
ETF, HACK = "Bitcoin ETF inflows rise", "Exchange hack drains bitcoin"
LISTING = "Kraken lists a new bitcoin pair"


def _address(key: str) -> str:
    return "https://example.com/" + key.replace(" ", "-")


class World:
    def __init__(self, **settings: Any) -> None:
        self.alerts = MemoryAlertStore()
        self.news = MemoryNewsStore()
        self.now = NOW
        self.member(TRADER_ID, **{"news_etf": True, **settings})
        # The first read of each source is never live.
        for source in (CD, SEC, FED):
            self.read(source)

    def member(self, who: UUID, **settings: Any) -> None:
        self.alerts.link(who)
        self.alerts.settings[who] = {"alerts": settings}

    def read(self, source: NewsSource, *items: FeedItem) -> None:
        self.news.save_read(
            source,
            items,
            received_at=self.now,
            etag=None,
            last_modified=None,
            next_try_at=self.now,
        )

    def arrive(
        self, source: NewsSource, *titles: str, after: timedelta = 5 * MINUTE, keys: str = ""
    ) -> None:
        """A read with these headlines, `after` the last one; the key is the title unless
        given."""
        self.now += after
        self.read(
            source,
            *(item(keys or t, t, published=self.now, link=_address(keys or t)) for t in titles),
        )

    def run(self) -> int:
        return NewsAlertJob(self.alerts, self.news, web_url=WEB, clock=lambda: self.now).run()

    def texts(self, who: UUID = TRADER_ID) -> list[str]:
        return [r.draft.message for r in self.alerts.rows if r.draft.user_id == who]


def test_off_by_default() -> None:
    world = World(news_etf=False)
    world.arrive(CD, ETF, HACK, LISTING)
    assert world.run() == 0


@pytest.mark.parametrize(
    ("switch", "title"),
    [
        ("news_etf", ETF),
        ("news_hack_outage", HACK),
        ("news_exchange", LISTING),
        ("news_regulation", "Court rules on bitcoin custody"),
        ("news_macro", "Fed holds interest rates"),
    ],
)
def test_only_the_topics_asked_for(switch: str, title: str) -> None:
    world = World(**{"news_etf": False, switch: True})
    others = [t for t in (ETF, HACK, LISTING) if t != title]
    world.arrive(CD, title, *others)
    assert world.run() == 1
    [row] = world.alerts.rows
    assert row.draft.type is AlertType.NEWS
    assert title in row.draft.message


def test_the_message() -> None:
    world = World()
    world.arrive(CD, "Bitcoin ETF <b>&amp;</b> more")
    assert world.run() == 1
    [draft] = [r.draft for r in world.alerts.rows]
    assert draft.message == (
        "<b>News · ETFs</b>\n"
        "Bitcoin ETF &lt;b&gt;&amp;amp;&lt;/\u2060b&gt; more\n"
        "CoinDesk, received 12:05 UTC. Context, not a signal.\n"
        f'<a href="{WEB}/news">Open in Swellchart</a>'
    )
    assert draft.summary == "ETFs: Bitcoin ETF <b>&amp;</\u2060b> more"
    assert (draft.link, draft.feeds, draft.event_id) == (f"{WEB}/news", (), None)
    assert TOPIC_NAMES.keys() == set(type(next(iter(TOPIC_NAMES))))


def test_a_long_title_is_cut_before_it_is_escaped() -> None:
    world = World()
    # As long as the database allows: cutting the escaped text would split an entity.
    title = ("Bitcoin ETF " + "&" * 400)[:300]
    world.arrive(CD, title)
    assert world.run() == 1
    [message] = world.texts()
    line = message.split("\n")[1]
    assert line == title.replace("&", "&amp;")


def test_once_per_item_also_after_an_edit_or_a_second_topic() -> None:
    world = World(news_hack_outage=True, news_exchange=True)
    world.arrive(CD, LISTING, keys="a")
    assert world.run() == 1
    assert world.run() == 0
    world.arrive(CD, ETF, keys="a")  # now also important
    assert world.run() == 0
    world.arrive(CD, HACK, keys="a", after=2 * HOUR)
    assert world.run() == 0


@pytest.mark.parametrize(
    ("published_ago", "sent"),
    [(timedelta(minutes=30), 1), (timedelta(minutes=59), 1), (HOUR, 0), (timedelta(days=6), 0)],
)
def test_an_edit_is_sent_only_soon_after_its_article_came_out(
    published_ago: timedelta, sent: int
) -> None:
    world = World()
    edit_at = world.now + 10 * MINUTE
    world.now += 5 * MINUTE
    world.read(CD, item("a", "Bitcoin does something", published=edit_at - published_ago))
    world.arrive(CD, ETF, keys="a")
    assert world.now == edit_at
    assert world.run() == sent
    # The marks and the brief keep it.
    assert len(brief_news(world.news, NOW, world.now + MINUTE)) == 1


@pytest.mark.parametrize(("ago", "sent"), [(30 * MINUTE, 1), (2 * HOUR, 0)])
def test_an_edit_of_an_article_without_a_time_counts_from_its_arrival(
    ago: timedelta, sent: int
) -> None:
    world = World()
    untimed = item("a", "Bitcoin does something", published=None)
    world.now += 5 * MINUTE
    world.read(CD, untimed)
    # The source goes on being read, so that the edit is live.
    for _ in range(int(ago / (5 * MINUTE)) - 1):
        world.now += 5 * MINUTE
        world.read(CD, untimed)
    world.arrive(CD, ETF, keys="a")
    assert world.run() == sent


@pytest.mark.parametrize("settings", [{"news_etf": False}, {}])
def test_a_later_topic_reaches_the_member_who_has_only_that_one(settings: Any) -> None:
    world = World(**{**settings, "news_hack_outage": True})
    world.arrive(CD, "Court rules on bitcoin custody", keys="a")
    assert world.run() == 0
    world.arrive(CD, HACK, keys="a")
    assert world.run() == 1
    assert "News · Hacks and outages" in world.texts()[0]


def test_two_matching_topics_are_one_alert() -> None:
    world = World(news_regulation=True, news_hack_outage=True)
    world.arrive(CD, "Court rules on bitcoin custody", keys="a")
    world.arrive(CD, HACK, keys="a", after=MINUTE)
    assert world.run() == 1
    assert "News · Regulation" in world.texts()[0]


def test_an_alert_not_sent_within_ten_minutes_is_dropped() -> None:
    world = World()
    world.arrive(CD, ETF)
    assert world.run() == 1
    queued = world.now
    assert world.alerts.claim_due(queued + 11 * MINUTE, 10) == []
    [row] = world.alerts.rows
    assert (row.status, row.reason) == (AlertStatus.EXPIRED, AlertReason.TOO_OLD)


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("Type /stop now", "Type /\u2060stop now"),
        ("(/start)", "(/\u2060start)"),
        ("#Bitcoin and $BTC up, $1INCH too", "#\u2060Bitcoin and $\u2060BTC up, $\u20601INCH too"),
        ("$3.5 billion, $5M, and/or C# 9", "$3.5 billion, $5M, and/or C# 9"),
    ],
)
def test_nothing_in_a_headline_can_be_tapped(text: str, shown: str) -> None:
    assert harmless(text) == shown


@pytest.mark.parametrize(
    ("title", "shown"),
    [
        ("Bitcoin ETF lure at evil-site.com/claim", "evil-site.\u2060com/claim"),
        ("Bitcoin ETF at 1.example.io up 3.5%", "1.\u2060example.\u2060io up 3.5%"),
        ("Bitcoin ETF. Then v.2 of the U.S. one", "ETF. Then v.\u20602 of the U.\u2060S. one"),
    ],
)
def test_no_address_in_a_headline_becomes_a_link(title: str, shown: str) -> None:
    world = World()
    world.arrive(CD, title)
    assert world.run() == 1
    assert shown in world.texts()[0]
    [m] = brief_news(world.news, NOW, world.now + MINUTE)
    assert shown in brief_line(m, world.now, ZoneInfo("UTC"))


def test_an_edit_that_makes_an_item_important_is_sent_at_the_edit() -> None:
    world = World()
    world.arrive(CD, "Bitcoin does something", keys="a")
    assert world.run() == 0
    world.arrive(CD, ETF, keys="a", after=15 * MINUTE)
    assert world.run() == 1
    assert "received 12:20 UTC" in world.texts()[0]


def test_the_limit_per_hour_its_line_and_a_new_hour() -> None:
    world = World(news_per_hour=2)
    world.arrive(CD, "Bitcoin ETF one")
    assert world.run() == 1
    assert LIMIT_REACHED not in world.texts()[0]
    world.arrive(CD, "Bitcoin ETF two")
    world.arrive(SEC, "SEC approves bitcoin ETF three", after=MINUTE)
    world.arrive(CD, "Bitcoin ETF four", after=MINUTE)
    assert world.run() == 1
    # The official source first, and the one that reaches the limit says so.
    assert "three" in world.texts()[1]
    assert LIMIT_REACHED in world.texts()[1]
    world.arrive(CD, "Bitcoin ETF five", after=MINUTE)
    assert world.run() == 0
    world.arrive(CD, after=HOUR)  # the source is read again after the pause
    world.arrive(CD, "Bitcoin ETF six")
    assert world.run() == 1


def test_oldest_first_within_a_run() -> None:
    world = World()
    world.arrive(CD, "Bitcoin ETF one")
    world.arrive(CD, "Bitcoin ETF two", after=MINUTE)
    assert world.run() == 2
    assert [("one" in t, "two" in t) for t in world.texts()] == [(True, False), (False, True)]


def test_quiet_hours_send_nothing_and_later_neither() -> None:
    world = World(quiet_hours=["12:00", "12:10"])
    world.arrive(CD, ETF)
    assert world.run() == 0
    world.now = NOW + 12 * MINUTE  # quiet hours are over, the headline is 7 minutes old
    assert world.run() == 0


def test_old_first_read_and_irrelevant_headlines_send_nothing() -> None:
    world = World()
    world.news = MemoryNewsStore()
    world.read(CD, item("first", ETF, published=NOW))  # a first read
    assert world.run() == 0
    world.arrive(CD, "Senate passes a farm bill")
    assert world.run() == 0
    # Read again after a long pause: nothing found then is live.
    world.arrive(CD, "Bitcoin ETF after the outage", after=HOUR)
    assert world.run() == 0
    world.arrive(CD, "Bitcoin ETF seen late")
    world.now += 11 * MINUTE
    assert world.run() == 0


def test_settings_that_do_not_validate_send_nothing() -> None:
    world = World(news_per_hour=999)
    world.arrive(CD, ETF)
    assert world.run() == 0


def test_one_members_error_does_not_stop_the_next_and_no_text_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()
    world.member(ADMIN_ID, news_etf=True)
    commit = world.alerts.commit_news_alerts
    failed: list[UUID] = []

    def once(drafts: Sequence[AlertDraft], now: Any) -> int:
        if not failed:
            failed.append(drafts[0].user_id)
            raise errors.CheckViolation(f"Failing row contains ({ETF})")
        return commit(drafts, now)

    world.alerts.commit_news_alerts = once  # type: ignore[method-assign]
    caplog.set_level(logging.DEBUG)
    world.arrive(CD, ETF)
    assert world.run() == 1
    assert "failed: CheckViolation" in caplog.text
    assert "inflows" not in caplog.text


def from_tree(world: World, title: str, link: str, *, after: timedelta = 5 * MINUTE) -> None:
    world.now += after
    world.news.save_pushed(
        [
            replace(
                pushed(f"tree {len(world.news.stored)}", title),
                link=link,
                published_at=world.now,
                received_at=world.now,
            )
        ]
    )


@pytest.mark.parametrize("tree_first", [False, True])
@pytest.mark.parametrize(
    ("title", "link"),
    [
        (f"BREAKING: {ETF.upper()}!", "https://elsewhere.test/story"),  # the same title
        ("Another headline on a spot ETF", f"{_address(ETF)}?utm_source=x"),  # link
    ],
)
def test_an_article_that_arrives_twice_is_one_alert(
    tree_first: bool, title: str, link: str
) -> None:
    world = World(news_tree=True)
    arrive: list[Callable[[], None]] = [
        lambda: world.arrive(CD, ETF),
        lambda: from_tree(world, title, link),
    ]
    first, second = reversed(arrive) if tree_first else arrive
    first()
    assert world.run() == 1
    second()
    assert world.run() == 0
    # Both at once are one too.
    both = World(news_tree=True)
    arrive = [lambda: both.arrive(CD, ETF), lambda: from_tree(both, title, link, after=MINUTE)]
    for one in reversed(arrive) if tree_first else arrive:
        one()
    assert both.run() == 1


def test_the_same_title_a_day_later_is_told_again() -> None:
    world = World(news_tree=True)
    world.arrive(CD, ETF)
    assert world.run() == 1
    world.arrive(CD, after=24 * HOUR)
    from_tree(world, ETF, "https://elsewhere.test/story")
    assert world.run() == 1


def test_a_tree_alert_at_the_limit_does_not_send_to_the_app() -> None:
    world = World(news_tree=True, news_per_hour=1)
    from_tree(world, "Spot ETF approved", "https://elsewhere.test/story")
    assert world.run() == 1
    assert LIMIT_REACHED not in world.texts()[0]


def test_the_alert_job_needs_a_token() -> None:
    for token, jobs in (("", ["news"]), ("123:abc", ["news", "news_alerts"])):
        scheduler = BackgroundScheduler(timezone="UTC")
        add_news_job(
            scheduler,
            store=MemoryNewsStore(),
            env=Env(_env_file=None, telegram_bot_token=token),
            alerts=MemoryAlertStore(),
        )
        assert sorted(j.id for j in scheduler.get_jobs()) == jobs
    job = next(j for j in scheduler.get_jobs() if j.id == "news_alerts")
    assert "second='55'" in str(job.trigger)
    job.func()


def test_the_headlines_of_a_brief() -> None:
    world = World()
    world.arrive(CD, "Bitcoin ETF old")
    start = world.now + MINUTE
    world.arrive(CD, "Bitcoin ETF one", LISTING)
    world.arrive(CD, "Bitcoin ETF two", after=MINUTE)
    world.arrive(CD, HACK, after=MINUTE)
    world.arrive(CD, "Bitcoin ETF three", after=MINUTE)
    world.arrive(CD, "Bitcoin ETF four", after=MINUTE)
    world.arrive(SEC, "SEC sues bitcoin firm", after=MINUTE)

    def titles() -> list[str]:
        return [m.headline.latest.title for m in brief_news(world.news, start, world.now + MINUTE)]

    # Official first, then by topic, then the newest; at most five; exchange news is not there.
    assert titles() == [
        "SEC sues bitcoin firm",
        HACK,
        "Bitcoin ETF four",
        "Bitcoin ETF three",
        "Bitcoin ETF two",
    ]
    assert brief_news(world.news, world.now + MINUTE, world.now + HOUR) == ()
    # What arrives at the end is left for the next brief.
    assert "SEC sues bitcoin firm" not in [
        m.headline.latest.title for m in brief_news(world.news, start, world.now)
    ]
