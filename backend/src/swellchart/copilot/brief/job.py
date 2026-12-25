"""One run of the daily brief: the members whose brief is due, each one's message, and its place
in the alert outbox.

What is personal (followed markets, armed plans, settings) goes only into the member's own
message. It is never passed to the section builder, the model or the section store.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg import Error as DatabaseError

from swellchart.alerts.messages import instrument_name, screen_link, with_link
from swellchart.alerts.model import AlertDraft, BriefMember
from swellchart.alerts.quiet import in_quiet_hours
from swellchart.alerts.sources import PlanBrief, brief_of
from swellchart.alerts.store import AlertStore
from swellchart.copilot.brief.facts import GapFills, Section
from swellchart.copilot.brief.schedule import GRACE, brief_due, brief_missed
from swellchart.copilot.brief.sections import SectionBuilder, gap_fills
from swellchart.copilot.brief.store import SectionStore
from swellchart.copilot.brief.text import BriefView, render_brief
from swellchart.data.frame import Instrument
from swellchart.data.health import delay_text
from swellchart.data.store import MarketReader
from swellchart.data.timeframes import bucket_start
from swellchart.db import why
from swellchart.domain import AlertType, InstrumentKind, PlanStatus, Timeframe
from swellchart.gaps.read_store import GapReader
from swellchart.news.model import Marked
from swellchart.planner.store import PlanStore
from swellchart.releases.model import BriefReleases
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)

WAIT = timedelta(minutes=10)  # for the counts of the latest bars
KEEP_SECTIONS = timedelta(days=30)
_PRUNE_EVERY = timedelta(days=1)
_PLANS_READ = 50
# A run comes every minute and a slow one can make the scheduler skip the next.
_NEXT_RUN = timedelta(minutes=2)
# The headlines since the member's last brief, at most this far back; without one, a day.
NEWS_BACK = timedelta(days=7)
NEWS_FIRST = timedelta(hours=24)

_Key = tuple[UUID, datetime]  # a member and when the brief was due


@dataclass
class _Run:
    """What one run reads once and shares between members."""

    now: datetime
    bar_close: datetime
    settings: AnalysisSettings
    instruments: list[Instrument]
    gaps: dict[int, GapFills] = field(default_factory=dict)
    late: dict[int, str] = field(default_factory=dict)  # instrument id -> "about 8 h"
    releases: BriefReleases = field(default_factory=BriefReleases)


class BriefJob:
    def __init__(
        self,
        store: AlertStore,
        sections: SectionBuilder,
        gaps: GapReader,
        market: MarketReader,
        plans: PlanStore,
        followed: Callable[[UUID], list[int]],
        settings: Callable[[], AnalysisSettings],
        section_store: SectionStore,
        *,
        web_url: str | None,
        clock: Callable[[], datetime],
        releases: Callable[[datetime], BriefReleases] | None = None,
        news: Callable[[datetime, datetime], Sequence[Marked]] | None = None,
    ) -> None:
        self._store = store
        self._sections = sections
        self._gaps = gaps
        self._market = market
        self._plans = plans
        self._followed = followed
        self._settings = settings
        self._section_store = section_store
        self._web_url = web_url
        self._clock = clock
        self._releases = releases
        self._news = news
        self._seen: dict[_Key, datetime] = {}  # when a run first found it due
        self._failed: set[_Key] = set()  # logged once, and given no new opening
        self._missed: set[_Key] = set()  # dropped briefs already logged
        self._invalid: set[UUID] = set()  # members already logged for their settings
        self._pruned_at: datetime | None = None

    def run(self) -> int:
        """The number of briefs queued."""
        now = self._clock()
        members = self._store.brief_members()
        self._prune(now)
        self._report(now, members)
        due = [
            (m, at)
            for m in members
            if m.settings.daily_brief
            and (at := brief_due(now, m.settings, m.last_due_at)) is not None
        ]
        # Kept while the brief can still go out: quiet hours can take it off the due list and
        # bring it back.
        self._seen = {k: v for k, v in self._seen.items() if now - k[1] <= GRACE}
        self._failed = {k for k in self._failed if now - k[1] <= GRACE}
        if not due:
            return 0
        run = _Run(
            now,
            bucket_start(now, Timeframe.M15),
            self._settings(),
            self._market.instruments(),
            late={
                i: late
                for i, feed in self._market.feed_states().items()
                if (late := delay_text(feed.source_delay))
            },
            releases=self._read_releases(now),
        )
        queued = 0
        for member, at in due:
            key = (member.user_id, at)
            try:
                queued += self._brief(run, member, at)
            except Exception as exc:
                level = logging.DEBUG if key in self._failed else logging.ERROR
                self._failed.add(key)
                if isinstance(exc, DatabaseError):  # its message can quote the brief's text
                    log.log(level, "daily brief: user %s failed: %s", member.user_id, why(exc))
                else:
                    log.log(level, "daily brief: user %s failed", member.user_id, exc_info=True)
        return queued

    def _read_releases(self, now: datetime) -> BriefReleases:
        """A brief goes out without its releases rather than not at all."""
        if self._releases is None:
            return BriefReleases()
        try:
            return self._releases(now)
        except DatabaseError as exc:
            log.error("daily brief: the release calendar was not read: %s", why(exc))
        except Exception:
            log.exception("daily brief: the release calendar was not read")
        return BriefReleases()

    def _read_news(self, due: datetime, last_due_at: datetime | None) -> tuple[Marked, ...]:
        """From one brief's due time to the next's, so that a late brief repeats nothing. For the
        message only: never for the sections or the model. A brief goes out without its headlines
        rather than not at all."""
        if self._news is None:
            return ()
        start = due - NEWS_FIRST if last_due_at is None else max(last_due_at, due - NEWS_BACK)
        try:
            return tuple(self._news(start, due))
        except DatabaseError as exc:
            log.error("daily brief: the news was not read: %s", why(exc))
        except Exception:
            log.exception("daily brief: the news was not read")
        return ()

    def _report(self, now: datetime, members: list[BriefMember]) -> None:
        """One warning for each brief that will not be sent, also one that fell due while the
        worker was down. The log holds the user id and nothing of their settings."""
        invalid = {m.user_id for m in members if not m.valid}
        for user_id in sorted(invalid - self._invalid):
            log.warning(
                "daily brief: the settings of user %s do not validate, no brief for them", user_id
            )
        self._invalid = invalid
        missed = {
            (m.user_id, at)
            for m in members
            if m.settings.daily_brief
            and (at := brief_missed(now, m.settings, m.last_due_at)) is not None
        }
        for user_id, _ in sorted(missed - self._missed):
            log.warning(
                "daily brief: a brief for user %s was due too long ago and is dropped", user_id
            )
        self._missed = missed

    def _prune(self, now: datetime) -> None:
        if self._pruned_at is not None and now - self._pruned_at < _PRUNE_EVERY:
            return
        self._pruned_at = now
        try:
            self._section_store.prune(now - KEEP_SECTIONS)
        except Exception:
            log.exception("daily brief: old sections could not be removed")

    def _brief(self, run: _Run, member: BriefMember, at: datetime) -> bool:
        key = (member.user_id, at)
        first = self._seen.setdefault(key, run.now)
        tz = ZoneInfo(member.settings.timezone)
        following = run.now + _NEXT_RUN
        # Wait for complete counts only while a later run could still send the brief.
        patient = (
            run.now < first + WAIT
            and following - at <= GRACE
            and not in_quiet_hours(following, member.settings.quiet_hours, tz)
        )
        followed = set(self._followed(member.user_id))
        # What can fail for one member is read before anything is paid for.
        plans = self._armed_plans(run, member.user_id)
        gaps = [
            self._gap_fills(run, i)
            for i in run.instruments
            if i.id in followed and i.kind is InstrumentKind.CONTINUOUS
        ]
        sections: list[Section] = []
        unavailable: list[str] = []
        for instrument in self._count_markets(run, followed):
            try:
                section = self._sections.counts(
                    instrument,
                    run.bar_close,
                    run.settings,
                    run.now,
                    write=key not in self._failed,
                )
            except Exception:
                if patient:
                    raise
                log.warning("daily brief: %s is not available", instrument.key, exc_info=True)
                unavailable.append(instrument_name(instrument))
                continue
            if patient and not section.complete:
                return False  # the next run tries again
            sections.append(section)
        text = render_brief(
            BriefView(
                late=run.late,
                now=run.now,
                due=at,
                tz=tz,
                sections=tuple(sections),
                unavailable=tuple(unavailable),
                gaps=tuple(gaps),
                plans=plans,
                releases=run.releases,
                news=self._read_news(at, member.last_due_at),
            )
        )
        committed = self._clock()  # a slow model call must not date the message
        link = screen_link(self._web_url, "/scenarios")
        draft = AlertDraft(
            user_id=member.user_id,
            type=AlertType.DAILY_BRIEF,
            dedupe_key=f"brief:{at.isoformat()}",
            dedupe_window=timedelta(0),
            summary=text.summary,
            message=with_link(text.body, link),
            link=link,
            ref_id=None,
            event_id=None,
            feeds=(),  # a stale feed is mentioned, it does not pause the brief
            deliver_after=committed,
            held=False,
        )
        return self._store.commit_brief(member.user_id, member.last_due_at, at, draft, committed)

    def _count_markets(self, run: _Run, followed: set[int]) -> list[Instrument]:
        """The analysed markets the member follows; the BTC wave series also for followers of
        the plan instrument, as in `alerts.rules.audience`."""
        data = run.settings.data
        by_key = {i.key: i for i in run.instruments}
        plan = by_key.get(data.plan_instrument)
        out: list[Instrument] = []
        for key in dict.fromkeys(run.settings.waves.instruments):
            instrument = by_key.get(key)
            if instrument is None:
                continue
            if instrument.id in followed or (
                key == data.wave_series_btc and plan is not None and plan.id in followed
            ):
                out.append(instrument)
        return out

    def _gap_fills(self, run: _Run, instrument: Instrument) -> GapFills:
        found = run.gaps.get(instrument.id)
        if found is None:
            found = gap_fills(self._gaps, self._market, instrument, run.bar_close)
            run.gaps[instrument.id] = found
        return found

    def _armed_plans(self, run: _Run, user_id: UUID) -> tuple[tuple[Instrument, PlanBrief], ...]:
        stored = self._plans.list_plans(
            user_id,
            statuses=[PlanStatus.ARMED],
            instrument_id=None,
            tf=None,
            limit=_PLANS_READ,
        )
        by_id = {i.id: i for i in run.instruments}
        briefs = [brief_of(p) for p in stored]
        return tuple((by_id[p.instrument_id], p) for p in briefs if p.instrument_id in by_id)
