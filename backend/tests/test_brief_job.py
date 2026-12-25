"""The daily brief's run, through the outbox and the real sender to a fake Telegram."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from psycopg import errors

from swellchart.alerts.ratelimit import RateLimiter
from swellchart.alerts.sender import AlertSender
from swellchart.copilot.brief.facts import CountFacts, Lead, LeadWriter
from swellchart.copilot.brief.job import WAIT, BriefJob
from swellchart.copilot.brief.lead import ModelLeadWriter
from swellchart.domain import (
    AlertType,
    BriefLeadStatus,
    FeedState,
    NewsAbout,
    NewsSource,
    NewsTopic,
    PlanStatus,
    ReleaseEvent,
)
from swellchart.news.model import Headline, Marked, Row
from swellchart.planner.plans import Price2
from swellchart.planner.store import MemoryPlanStore
from swellchart.releases.model import BriefReleases, Release
from swellchart.settings import AnalysisSettings, CopilotSettings
from tests.alert_fakes import FakeTelegram, MemoryAlertStore
from tests.brief_fakes import (
    BAR,
    AnyTimeAsOf,
    BriefWorld,
    brief_world,
    day_up,
    four_down,
    user,
)
from tests.copilot_fakes import FakeModel, text_reply
from tests.data_fakes import BINANCE, BYBIT, CME_BTC
from tests.gap_read_fakes import MemoryGapReader
from tests.plan_fakes import draft

LEAD = "The daily count points up while the 4h count points down."
ANNA, BEN, CARA = user(101), user(102), user(103)
START = datetime(2026, 12, 22, 6, 0, tzinfo=UTC)
FAR = datetime(2030, 1, 1, tzinfo=UTC)


class Clock:
    def __init__(self, now: datetime = START) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class Ticks:
    """The rate limiter's clock: a sleep only advances it."""

    def __init__(self) -> None:
        self.now = 0.0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class World:
    def __init__(self, replies: int = 20, writer: LeadWriter | None = None) -> None:
        self.clock = Clock()
        self.brief: BriefWorld = brief_world()
        self.brief.reader = AnyTimeAsOf([day_up(), four_down()])
        self.brief.analyse(BINANCE, FAR)
        self.brief.analyse(CME_BTC, FAR)
        self.model = FakeModel([text_reply(LEAD) for _ in range(replies)])
        self.writer = writer or ModelLeadWriter(self.model, CopilotSettings)
        self.store = MemoryAlertStore()
        self.plans = MemoryPlanStore(clock=self.clock)
        self.follows: dict[UUID, list[int]] = {}
        self.gaps = MemoryGapReader()
        self.telegram = FakeTelegram()
        self.settings_reads = 0

    def member(
        self,
        who: UUID,
        *,
        follows: tuple[int, ...] = (BINANCE.id,),
        **alerts: Any,
    ) -> None:
        self.store.link(who)
        values = {"daily_brief": True, "timezone": "UTC", "daily_brief_time": "07:00", **alerts}
        self.store.settings[who] = {"alerts": values}
        self.follows[who] = list(follows)

    def settings(self) -> AnalysisSettings:
        self.settings_reads += 1
        return AnalysisSettings()

    def job(
        self,
        followed: Callable[[UUID], list[int]] | None = None,
        releases: Callable[[datetime], BriefReleases] | None = None,
        news: Callable[[datetime, datetime], Sequence[Marked]] | None = None,
    ) -> BriefJob:
        return BriefJob(
            self.store,
            self.brief.builder(self.writer),
            self.gaps,
            self.brief.market,
            self.plans,
            followed or (lambda u: self.follows.get(u, [])),
            self.settings,
            self.brief.store,
            web_url="http://app.test",
            clock=self.clock,
            releases=releases,
            news=news,
        )

    def sender(self) -> AlertSender:
        ticks = Ticks()
        limiter = RateLimiter(clock=ticks.time, sleep=ticks.sleep)
        return AlertSender(self.store, self.telegram, limiter, clock=self.clock)

    def run_until(self, end: datetime, job: BriefJob | None = None) -> None:
        job, sender = job or self.job(), self.sender()
        while self.clock.now <= end:
            job.run()
            sender.run(self.clock.now)
            self.clock.now += timedelta(minutes=1)

    def sent(self, who: UUID) -> list[str]:
        chat = self.store.links[who].chat_id
        return [text for c, text in self.telegram.sent if c == chat]

    def briefs(self) -> list[tuple[UUID, datetime]]:
        return [
            (r.draft.user_id, r.created_at)
            for r in self.store.rows
            if r.draft.type is AlertType.DAILY_BRIEF
        ]


def test_each_member_gets_one_brief_at_their_own_local_time() -> None:
    w = World()
    w.member(ANNA, timezone="Europe/Budapest", daily_brief_time="08:00")
    w.member(BEN, timezone="America/New_York", daily_brief_time="08:00")
    w.member(CARA, daily_brief=False)
    w.run_until(datetime(2026, 12, 22, 14, 0, tzinfo=UTC))
    assert w.briefs() == [
        (ANNA, datetime(2026, 12, 22, 7, 0, tzinfo=UTC)),
        (BEN, datetime(2026, 12, 22, 13, 0, tzinfo=UTC)),
    ]
    assert len(w.sent(ANNA)) == len(w.sent(BEN)) == 1
    assert w.sent(CARA) == []
    assert "Daily brief · 22 Dec" in w.sent(ANNA)[0]
    assert '<a href="http://app.test/scenarios">' in w.sent(ANNA)[0]


def test_members_at_the_same_time_share_one_model_call() -> None:
    w = World()
    for who in (ANNA, BEN, CARA):
        w.member(who)
    w.clock.now = BAR.replace(hour=7)
    assert w.job().run() == 3
    assert len(w.model.requests) == 1
    assert all(LEAD in r.draft.message for r in w.store.rows)


def armed(
    plans: MemoryPlanStore,
    who: UUID,
    name: str,
    entry: float,
    status: PlanStatus = PlanStatus.ARMED,
) -> None:
    d = draft()
    d = replace(
        d,
        instrument_id=BYBIT.id,
        scenario=replace(d.scenario, id=name),
        entry=replace(d.entry, price=Price2(entry, entry)),
        stop=Price2(entry - 4, entry - 4),  # its own trade: close to its entry
    )
    plan_id = plans.apply(who, [], [d], BAR, None).inserted[0]
    plans.plans[plan_id] = replace(plans.plans[plan_id], status=status, armed_at=BAR)


def test_one_members_plans_reach_no_one_else() -> None:
    w = World()
    w.member(ANNA)
    w.member(BEN)
    armed(w.plans, ANNA, "a", 111_111.0)
    armed(w.plans, BEN, "b", 122_222.0)
    armed(w.plans, ANNA, "c", 133_333.0, PlanStatus.PROPOSED)
    armed(w.plans, ANNA, "d", 144_444.0, PlanStatus.CLOSED)
    w.plans.user_ids.clear()
    w.clock.now = BAR.replace(hour=7)
    assert w.job().run() == 2
    messages = {r.draft.user_id: r.draft.message for r in w.store.rows}
    assert "111,111.0" in messages[ANNA]
    assert "122,222.0" not in messages[ANNA]
    assert "133,333.0" not in messages[ANNA]
    assert "144,444.0" not in messages[ANNA]
    assert "122,222.0" in messages[BEN]
    assert "111,111.0" not in messages[BEN]
    shared = str(w.model.requests) + str(w.brief.store.rows)
    for price in ("111,111", "122,222", "111111", "122222"):
        assert price not in shared
    assert w.plans.user_ids == [ANNA, BEN]


def test_a_brief_time_in_quiet_hours_waits_for_their_end() -> None:
    w = World()
    w.member(ANNA, daily_brief_time="06:30", quiet_hours=["22:00", "08:00"])
    w.run_until(datetime(2026, 12, 22, 9, 0, tzinfo=UTC))
    assert w.briefs() == [(ANNA, datetime(2026, 12, 22, 8, 0, tzinfo=UTC))]
    assert len(w.sent(ANNA)) == 1
    assert w.brief.store.rows.keys() == {(BINANCE.id, BAR)}


def test_restarts_send_nothing_twice_and_late_briefs_only_within_three_hours() -> None:
    w = World()
    w.member(ANNA)
    w.clock.now = BAR.replace(hour=7)
    assert w.job().run() == 1
    assert w.job().run() == 0

    w = World()
    w.member(ANNA)
    w.clock.now = BAR.replace(hour=9)  # down for two hours
    assert w.job().run() == 1

    w = World()
    w.member(ANNA)
    w.clock.now = BAR.replace(hour=11, minute=1)  # four hours
    assert w.job().run() == 0
    w.clock.now += timedelta(days=1)
    w.clock.now = w.clock.now.replace(hour=7, minute=0)
    assert w.job().run() == 1


def test_two_workers_queue_one_alert() -> None:
    w = World()
    w.member(ANNA)
    w.clock.now = BAR.replace(hour=7)
    [member] = w.store.brief_members()
    w.job().run()
    assert not w.store.commit_brief(
        ANNA, member.last_due_at, BAR.replace(hour=7), w.store.rows[0].draft, w.clock.now
    )
    assert len(w.store.rows) == 1


def test_an_incomplete_section_is_waited_for_ten_minutes() -> None:
    w = World()
    w.member(ANNA)
    w.brief.feed(BINANCE, status=FeedState.STALE)
    w.clock.now = BAR.replace(hour=7)
    job = w.job()
    for _ in range(10):
        assert job.run() == 0
        w.clock.now += timedelta(minutes=1)
    assert w.clock.now - BAR.replace(hour=7) == WAIT
    assert job.run() == 1
    assert "The data feed is stale" in w.store.rows[0].draft.message
    assert w.model.requests == []


def test_it_goes_out_as_soon_as_the_section_is_complete() -> None:
    w = World()
    w.member(ANNA)
    w.brief.feed(BINANCE, status=FeedState.STALE)
    w.clock.now = BAR.replace(hour=7)
    job = w.job()
    assert job.run() == 0
    w.brief.feed(BINANCE)
    w.clock.now += timedelta(minutes=1)
    assert job.run() == 1


def test_one_members_failure_does_not_stop_the_others(
    caplog: pytest.LogCaptureFixture,
) -> None:
    w = World()
    w.member(ANNA)
    w.member(BEN)

    def followed(who: UUID) -> list[int]:
        if who == ANNA:
            raise RuntimeError("broken")
        return w.follows[who]

    w.clock.now = BAR.replace(hour=7)
    job = w.job(followed)
    caplog.set_level(logging.ERROR)
    assert job.run() == 1
    w.clock.now += timedelta(minutes=1)
    assert job.run() == 0
    assert [r.draft.user_id for r in w.store.rows] == [BEN]
    assert len([r for r in caplog.records if r.levelno >= logging.ERROR]) == 1


@pytest.mark.parametrize("broken", [False, True])
def test_a_brief_names_the_releases_and_goes_out_without_them(
    broken: bool, caplog: pytest.LogCaptureFixture
) -> None:
    w = World()
    w.member(ANNA)
    w.clock.now = BAR.replace(hour=7)
    read: list[datetime] = []

    def releases(now: datetime) -> BriefReleases:
        read.append(now)
        if broken:
            raise errors.UndefinedTable("release_event")
        return BriefReleases((Release(now + timedelta(hours=1), ReleaseEvent.CPI),))

    caplog.set_level(logging.ERROR)
    assert w.job(releases=releases).run() == 1
    assert read == [w.clock.now]
    assert ("US releases in the next 24 hours" in w.store.rows[0].draft.message) is not broken
    assert ("the release calendar was not read" in caplog.text) is broken


def marked(title: str, at: datetime) -> Marked:
    row = Row(
        1, NewsSource.SEC, "a", 1, title, None, "https://sec.gov/a", at, at, at, True, at,
        (NewsAbout.BITCOIN,), NewsTopic.REGULATION,
    )  # fmt: skip
    return Marked(Headline((row,)), row)


@pytest.mark.parametrize(
    ("last_due", "back"),
    [
        (None, timedelta(hours=24)),
        (timedelta(days=1), timedelta(days=1)),
        (timedelta(days=30), timedelta(days=7)),
    ],
)
def test_a_brief_has_the_news_since_the_last_one(
    last_due: timedelta | None, back: timedelta
) -> None:
    w = World()
    w.member(ANNA)
    # The brief goes out 40 minutes late: its news still ends at its due time.
    due = BAR.replace(hour=7)
    w.clock.now = now = due + timedelta(minutes=40)
    if last_due is not None:
        w.store.brief_due[ANNA] = due - last_due
    asked: list[tuple[datetime, datetime]] = []

    def news(start: datetime, end: datetime) -> list[Marked]:
        asked.append((start, end))
        return [marked("SEC sues <Example>", now - timedelta(hours=1))]

    assert w.job(news=news).run() == 1
    assert asked == [(due - back, due)]
    message = w.store.rows[0].draft.message
    assert "<b>In the news</b>" in message
    assert "SEC sues &lt;Example&gt; · SEC" in message
    # Never to the model that writes the sections.
    assert w.model.requests
    assert "sues" not in str(w.model.requests)


def test_a_brief_goes_out_without_the_news_it_could_not_read(
    caplog: pytest.LogCaptureFixture,
) -> None:
    w = World()
    w.member(ANNA)
    w.clock.now = BAR.replace(hour=7)

    def news(start: datetime, end: datetime) -> list[Marked]:
        raise errors.UndefinedTable("news_headline")

    caplog.set_level(logging.ERROR)
    assert w.job(news=news).run() == 1
    assert "In the news" not in w.store.rows[0].draft.message
    assert "the news was not read: UndefinedTable" in caplog.text


def test_a_refused_brief_is_logged_without_its_text(caplog: pytest.LogCaptureFixture) -> None:
    w = World()
    w.member(ANNA)

    def refused(*args: object, **kw: object) -> object:
        raise errors.CheckViolation("Failing row contains (secret brief text)")

    w.store.commit_brief = refused  # type: ignore[method-assign,assignment]
    w.clock.now = BAR.replace(hour=7)
    caplog.set_level(logging.DEBUG)
    job = w.job()
    _minutes(w, job, 3)
    assert "failed: CheckViolation" in caplog.text
    assert "secret brief text" not in caplog.text


def test_only_members_who_can_receive_get_a_brief() -> None:
    w = World()
    w.member(ANNA)
    w.member(BEN)
    w.member(CARA)
    del w.store.links[ANNA]
    w.store.links[BEN].link = replace(w.store.links[BEN].link, blocked_at=START)
    w.store.one_time.add(CARA)
    w.clock.now = BAR.replace(hour=7)
    assert w.job().run() == 0


def test_markets_follow_the_watchlist() -> None:
    w = World()
    w.member(ANNA, follows=(BYBIT.id,))  # the plan instrument: gets the BTC wave series
    w.member(BEN, follows=())
    w.clock.now = BAR.replace(hour=7)
    assert w.job().run() == 2
    messages = {r.draft.user_id: r.draft.message for r in w.store.rows}
    assert "BTCUSDT · Binance spot" in messages[ANNA]
    assert "CME gaps" not in messages[ANNA]
    assert "Top counts" not in messages[BEN]
    assert "No armed plans." in messages[BEN]


def test_a_cme_follower_has_the_gaps_block() -> None:
    w = World()
    w.member(ANNA, follows=(CME_BTC.id,))
    w.clock.now = BAR.replace(hour=7)
    assert w.job().run() == 1
    assert "None filled." in w.store.rows[0].draft.message


def test_a_stale_feed_does_not_pause_the_brief() -> None:
    w = World()
    w.member(ANNA)
    w.brief.feed(BINANCE, status=FeedState.STALE)
    w.store.stale.add(BINANCE.id)
    w.run_until(datetime(2026, 12, 22, 7, 20, tzinfo=UTC))
    assert len(w.sent(ANNA)) == 1


def test_nothing_is_read_when_no_one_is_due() -> None:
    w = World()
    w.member(ANNA, daily_brief=False)
    w.member(BEN, daily_brief_time="23:00")
    assert w.job(lambda _: pytest.fail("read")).run() == 0
    assert w.settings_reads == 0
    assert w.model.requests == []
    assert w.gaps.list_calls == []


def _minutes(w: World, job: BriefJob, minutes: int) -> None:
    for _ in range(minutes):
        job.run()
        w.clock.now += timedelta(minutes=1)


def _warnings(caplog: pytest.LogCaptureFixture, about: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if about in r.getMessage()]


def test_the_wait_ends_before_quiet_hours_start() -> None:
    w = World()
    w.member(ANNA, daily_brief_time="21:55", quiet_hours=["22:00", "07:00"])
    w.brief.feed(BINANCE, status=FeedState.STALE)
    w.clock.now = BAR.replace(hour=21, minute=55)
    w.run_until(BAR.replace(hour=22, minute=10))
    [(_, at)] = w.briefs()
    assert at == BAR.replace(hour=21, minute=58)
    [message] = w.sent(ANNA)
    assert "The data feed is stale" in message


def test_the_wait_ends_before_the_three_hour_limit() -> None:
    w = World()
    w.member(ANNA)
    w.brief.feed(BINANCE, status=FeedState.STALE)
    w.clock.now = BAR.replace(hour=9, minute=52)
    w.run_until(BAR.replace(hour=10, minute=10))
    [(_, at)] = w.briefs()
    assert at <= BAR.replace(hour=10, minute=0)
    assert "The data feed is stale" in w.sent(ANNA)[0]


def test_a_dropped_brief_is_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    w = World()
    w.member(ANNA, timezone="Europe/Budapest", daily_brief_time="08:00")
    w.clock.now = BAR.replace(hour=11, minute=1)  # due at 07:00 UTC, four hours ago
    caplog.set_level(logging.WARNING)
    _minutes(w, w.job(), 30)
    [line] = _warnings(caplog, "dropped")
    assert str(ANNA) in line
    for private in ("Budapest", "08:00", "07:00"):
        assert private not in line
    assert w.briefs() == []


def test_a_brief_that_keeps_failing_is_logged_as_dropped(
    caplog: pytest.LogCaptureFixture,
) -> None:
    w = World()
    w.member(ANNA)
    w.clock.now = BAR.replace(hour=7)
    caplog.set_level(logging.WARNING)

    def followed(_: UUID) -> list[int]:
        raise RuntimeError("broken")

    _minutes(w, w.job(followed), 200)
    assert len(_warnings(caplog, "dropped")) == 1


def test_settings_that_do_not_validate_are_logged_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    w = World()
    w.member(ANNA, timezone="Mars/Olympus")
    caplog.set_level(logging.WARNING)
    job = w.job()
    _minutes(w, job, 5)
    [line] = _warnings(caplog, "do not validate")
    assert str(ANNA) in line
    assert "Mars" not in line


def _unreadable(*args: object, **kw: object) -> object:
    raise RuntimeError("unreadable")


def test_an_unreadable_plan_costs_no_model_call() -> None:
    w = World()
    w.member(ANNA)
    w.plans.list_plans = _unreadable  # type: ignore[method-assign,assignment]
    w.clock.now = BAR.replace(hour=7)
    _minutes(w, w.job(), 200)
    assert w.model.requests == []


def _rejected(w: World) -> None:
    """Every opening fails the check, the most one can cost: two calls."""
    w.model = FakeModel([text_reply("Up 3%.") for _ in range(100)])
    w.writer = ModelLeadWriter(w.model, CopilotSettings)


def test_a_brief_that_cannot_be_queued_pays_for_one_opening() -> None:
    w = World()
    _rejected(w)
    w.member(ANNA)
    w.store.commit_brief = _unreadable  # type: ignore[method-assign,assignment]
    w.clock.now = BAR.replace(hour=7)
    _minutes(w, w.job(), 200)
    assert len(w.model.requests) == 2


def test_the_worst_case_is_four_calls_a_market() -> None:
    # One market is complete in both bars of the wait, another never is; then queuing fails.
    w = World()
    _rejected(w)
    w.member(ANNA, follows=(BINANCE.id, CME_BTC.id))
    w.settings = lambda: AnalysisSettings.from_overrides(  # type: ignore[method-assign]
        {"waves": {"instruments": [BINANCE.key, CME_BTC.key]}}
    )
    w.brief.feed(CME_BTC, status=FeedState.STALE, last=FAR)
    w.store.commit_brief = _unreadable  # type: ignore[method-assign,assignment]
    w.clock.now = BAR.replace(hour=7, minute=8)
    w.store.settings[ANNA]["alerts"]["daily_brief_time"] = "07:08"
    _minutes(w, w.job(), 200)
    assert len(w.model.requests) == 4


def test_members_in_the_same_bar_share_the_call_across_minutes() -> None:
    w = World()
    w.member(ANNA)
    w.member(BEN, daily_brief_time="07:05")
    w.clock.now = BAR.replace(hour=7)
    _minutes(w, w.job(), 10)
    assert len(w.briefs()) == 2
    assert len(w.model.requests) == 1


def test_a_market_that_cannot_be_read_is_named_after_the_wait() -> None:
    w = World()
    w.member(ANNA)
    w.brief.reader.list_as_of = _unreadable  # type: ignore[method-assign,assignment]
    w.clock.now = BAR.replace(hour=7)
    _minutes(w, w.job(), 15)
    [row] = w.store.rows
    assert "BTCUSDT · Binance spot: not available right now" in row.draft.message


class SlowWriter:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock

    def write(self, facts: CountFacts, now: datetime) -> Lead:
        self.clock.now += timedelta(seconds=40)
        return Lead(BriefLeadStatus.FAILED)


def test_the_message_is_dated_when_it_is_queued() -> None:
    w = World()
    w.writer = SlowWriter(w.clock)
    w.member(ANNA)
    w.clock.now = BAR.replace(hour=7)
    w.job().run()
    [row] = w.store.rows
    assert row.created_at == row.deliver_after == BAR.replace(hour=7, second=40)


def test_the_title_has_the_date_the_brief_was_due() -> None:
    w = World()
    w.member(ANNA, daily_brief_time="23:30")
    w.clock.now = datetime(2026, 12, 23, 0, 10, tzinfo=UTC)
    assert w.job().run() == 1
    assert w.store.rows[0].draft.summary == "Daily brief · 22 Dec"


def test_old_sections_are_removed_and_a_failure_to_do_so_does_not_stop_briefs() -> None:
    w = World()
    w.member(ANNA)
    w.clock.now = BAR.replace(hour=7)
    old = w.brief.builder().counts(BINANCE, BAR - timedelta(days=40), AnalysisSettings(), BAR)
    w.brief.store.save(old)
    w.job().run()
    assert (BINANCE.id, BAR - timedelta(days=40)) not in w.brief.store.rows

    w = World()
    w.member(ANNA)
    w.clock.now = BAR.replace(hour=7)
    w.brief.store.prune = _unreadable  # type: ignore[method-assign,assignment]
    assert w.job().run() == 1


def test_the_brief_says_which_markets_are_late() -> None:
    w = World()
    w.member(ANNA, follows=(CME_BTC.id,))
    w.clock.now = BAR.replace(hour=7)
    market = w.brief.market
    market.record_bar(CME_BTC.id, BAR, timedelta(minutes=15), BAR, timedelta(hours=8))
    assert w.job().run() == 1
    message = w.store.rows[0].draft.message
    assert "BTC · CME continuous: the data arrives about 8 h late" in message
