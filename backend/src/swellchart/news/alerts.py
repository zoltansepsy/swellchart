"""What leaves the news store for a member: the Telegram alerts of the topics they asked for, and
the headlines of the daily brief. What counts, and from when, is `marking_version`, through
`NewsStore.marks`: the feeds, and Tree News in the alerts of a member who asked for it (the brief
has the feeds alone). Alert text never reaches the log."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from psycopg import Error as DatabaseError

from swellchart.alerts.messages import screen_link, with_link
from swellchart.alerts.model import AlertDraft, BriefMember
from swellchart.alerts.quiet import in_quiet_hours
from swellchart.alerts.store import AlertStore
from swellchart.db import why
from swellchart.domain import AlertType, NewsSource, NewsTopic
from swellchart.news.model import IMPORTANT, Marked
from swellchart.news.sources import FEEDS, OFFICIAL
from swellchart.news.store import NewsStore
from swellchart.news.text import alert
from swellchart.settings import AlertSettings

log = logging.getLogger("swellchart.worker")

# How long after a headline was received it can still be sent.
WINDOW = timedelta(minutes=10)
HOUR = timedelta(hours=1)
# An edit is sent only this soon after its article came out.
FRESH_EDIT = timedelta(hours=1)
BRIEF_SHOWN = 5
_READ = 500  # far more than either looks back over


def brief_news(store: NewsStore, start: datetime, end: datetime) -> tuple[Marked, ...]:
    """The headlines of the daily brief, received from `start` up to before `end`: official
    sources first, then by topic, then the newest."""
    found = [
        m for m in store.marks(limit=_READ, since=start) if m.version.received_at < end
    ]  # newest first, which the stable sort keeps
    found.sort(key=lambda m: (m.version.source not in OFFICIAL, IMPORTANT.index(m.version.topic)))
    return tuple(found[:BRIEF_SHOWN])


def _fresh(m: Marked) -> bool:
    """A first version is limited in age by `live`. An edit is live however old its article is, so
    it counts here only soon after the article came out."""
    if m.version.version == 1:
        return True
    first = m.headline.first
    return m.version.received_at - (first.published_at or first.received_at) < FRESH_EDIT


def wanted_topics(s: AlertSettings) -> frozenset[NewsTopic]:
    switches = {
        NewsTopic.HACK_OUTAGE: s.news_hack_outage,
        NewsTopic.ETF: s.news_etf,
        NewsTopic.REGULATION: s.news_regulation,
        NewsTopic.MACRO: s.news_macro,
        NewsTopic.EXCHANGE: s.news_exchange,
    }
    return frozenset(topic for topic, on in switches.items() if on)


def _key(m: Marked) -> str:
    # By item: a later edit of it sends nothing new.
    return f"news:{m.headline.first.id}"


class NewsAlertJob:
    def __init__(
        self,
        alerts: AlertStore,
        news: NewsStore,
        *,
        web_url: str | None,
        clock: Callable[[], datetime],
    ) -> None:
        self._alerts = alerts
        self._news = news
        self._web_url = web_url
        self._clock = clock

    def run(self) -> int:
        """The number of alerts queued."""
        now = self._clock()
        since = now - WINDOW
        sources = (*FEEDS, NewsSource.TREE)  # who gets Tree's is decided per member
        # The same rule as the marks', one topic at a time: a member with one topic on hears of
        # an item that was first on another one.
        found = sorted(
            (
                m
                for topic in (*IMPORTANT, NewsTopic.EXCHANGE)
                for m in self._news.marks(
                    limit=_READ, since=since, sources=sources, topics=(topic,)
                )
                if _fresh(m)
            ),
            key=lambda m: m.version.version,  # of two topics of one item, the earlier version
        )
        if not found:
            return 0
        queued = 0
        for member in self._alerts.brief_members():
            try:
                queued += self._member(member, found, now)
            except DatabaseError as exc:  # its message can quote the alert's text
                log.error("news alerts: user %s failed: %s", member.user_id, why(exc))
            except Exception as exc:
                log.error("news alerts: user %s failed: %s", member.user_id, type(exc).__name__)
        return queued

    def _member(self, member: BriefMember, found: Sequence[Marked], now: datetime) -> int:
        s = member.settings
        topics = wanted_topics(s)
        if not member.valid or not topics:
            return 0
        tz = ZoneInfo(s.timezone)
        if in_quiet_hours(now, s.quiet_hours, tz):
            return 0
        mine: dict[str, Marked] = {}
        for m in found:
            # What arrived in quiet hours is not sent after them either. The brief has it,
            # exchange news excepted.
            if (
                m.version.topic in topics
                and (s.news_tree or m.version.source is not NewsSource.TREE)
                and not in_quiet_hours(m.version.received_at, s.quiet_hours, tz)
            ):
                mine.setdefault(_key(m), m)
        if not mine:
            return 0
        sent, this_hour = self._alerts.news_alerts(member.user_id, mine.keys(), now - HOUR)
        room = s.news_per_hour - this_hour
        fresh = sorted(
            (m for key, m in mine.items() if key not in sent),
            key=lambda m: (
                m.version.source not in OFFICIAL,
                m.version.received_at,
                m.version.id,
            ),
        )
        if room <= 0 or not fresh:
            return 0
        chosen = fresh[:room]
        drafts = [self._draft(member, m, now, tz, last=i == room - 1) for i, m in enumerate(chosen)]
        return self._alerts.commit_news_alerts(drafts, now)

    def _draft(
        self, member: BriefMember, m: Marked, now: datetime, tz: ZoneInfo, *, last: bool
    ) -> AlertDraft:
        text = alert(m, now, tz, last=last)
        link = screen_link(self._web_url, "/news")
        return AlertDraft(
            user_id=member.user_id,
            type=AlertType.NEWS,
            dedupe_key=_key(m),
            dedupe_window=timedelta(0),
            summary=text.summary,
            message=with_link(text.body, link),
            link=link,
            ref_id=None,
            event_id=None,
            feeds=(),
            deliver_after=now,
            held=False,
        )
