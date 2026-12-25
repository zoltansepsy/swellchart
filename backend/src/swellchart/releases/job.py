"""The worker's work on the release calendar (#113): reading the schedule pages, and what the
alerts and the daily brief ask of the stored dates."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from psycopg import Error as DatabaseError

from swellchart.alerts.messages import screen_link, with_link
from swellchart.alerts.model import AlertDraft
from swellchart.alerts.quiet import in_quiet_hours
from swellchart.alerts.store import AlertStore
from swellchart.db import why
from swellchart.domain import AlertType, ContextSourceError, ReleaseEvent
from swellchart.releases.fetch import SOURCES, Source, read_page
from swellchart.releases.model import BriefReleases, CalendarError, Release, RemovalsRefusedError
from swellchart.releases.rules import heads_up_due, in_window, should_read
from swellchart.releases.store import ReadResult, ReleaseStore
from swellchart.releases.text import heads_up
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)

BRIEF_AHEAD = timedelta(hours=24)
# The most `alerts.release_heads_up_minutes` can be.
_LONGEST_LEAD = timedelta(hours=24)
_MICRO = timedelta(microseconds=1)


class CalendarRefreshJob:
    def __init__(
        self,
        store: ReleaseStore,
        *,
        client: httpx.Client,
        clock: Callable[[], datetime],
        contact: str | None,
        sources: Sequence[Source] = SOURCES,
    ) -> None:
        self._store = store
        self._client = client
        self._clock = clock
        self._contact = contact
        self._sources = tuple(sources)

    def run(
        self, *, force: bool = False, only: ReleaseEvent | None = None
    ) -> dict[ReleaseEvent, ReadResult | CalendarError]:
        """What came of each page that was asked for. A page read or tried lately is not asked
        again (`rules.should_read`) unless `force`. One failing page does not stop the others."""
        states = self._store.sources()
        out: dict[ReleaseEvent, ReadResult | CalendarError] = {}
        for source in self._sources:
            if only is not None and source.event is not only:
                continue
            if force or should_read(states.get(source.event), self._clock()):
                try:
                    out[source.event] = self._read(source)
                except DatabaseError as exc:
                    log.error(
                        "release calendar: %s was not stored: %s", source.event.value, why(exc)
                    )
        return out

    def _read(self, source: Source) -> ReadResult | CalendarError:
        event = source.event
        try:
            page = read_page(self._client, source.url, self._contact)
            releases = source.parse(page, self._clock())
        except CalendarError as exc:
            return self._failed(event, exc)
        except Exception as exc:  # a page that trips the parser
            log.exception("release calendar: %s could not be parsed", event.value)
            return self._failed(
                event, CalendarError(ContextSourceError.CHANGED, type(exc).__name__)
            )
        try:
            result = self._store.save_read(event, releases, self._clock())
        except RemovalsRefusedError as exc:
            return self._failed(event, exc)
        for near in source.unread(page):
            log.warning("release calendar: %s has a row not understood: %r", event.value, near)
        for near in source.undated(page):
            log.warning("release calendar: %s has a date without a time: %r", event.value, near)
        log.info(
            "release calendar: %s read, %d new, %d removed",
            event.value,
            len(result.added),
            len(result.removed),
        )
        if result.removed:
            log.warning(
                "release calendar: %s no longer lists %s",
                event.value,
                ", ".join(r.ts.isoformat() for r in result.removed),
            )
        return result

    def _failed(self, event: ReleaseEvent, error: CalendarError) -> CalendarError:
        log.warning(
            "release calendar: %s could not be read (%s: %s); the stored dates stay. A saved page "
            'can be loaded with "swellchart-data releases load %s FILE"',
            event.value,
            error.kind.value,
            error.detail,
            event.value,
        )
        self._store.save_failure(event, error.kind, self._clock())
        return error


class ReleaseHeadsUpJob:
    """The message a member asked for, a set time before each release. None in quiet hours: it
    goes at the first run after they end, if the release is still ahead."""

    def __init__(
        self,
        alerts: AlertStore,
        releases: ReleaseStore,
        *,
        web_url: str | None,
        clock: Callable[[], datetime],
    ) -> None:
        self._alerts = alerts
        self._releases = releases
        self._web_url = web_url
        self._clock = clock

    def run(self) -> int:
        """The number of alerts queued."""
        now = self._clock()
        ahead = self._releases.releases(now, now + _LONGEST_LEAD + _MICRO)
        if not ahead:
            return 0
        queued = 0
        for member in self._alerts.brief_members():
            s = member.settings
            if not member.valid or not s.release_heads_up:
                continue
            due = heads_up_due(ahead, now, timedelta(minutes=s.release_heads_up_minutes))
            tz = ZoneInfo(s.timezone)
            if not due or in_quiet_hours(now, s.quiet_hours, tz):
                continue
            drafts = [self._draft(member.user_id, r, now, tz) for r in due]
            try:
                queued += self._alerts.commit_release_alerts(drafts, now)
            except DatabaseError as exc:  # its message can quote the alert's text
                log.error("release heads-up: user %s failed: %s", member.user_id, why(exc))
        return queued

    def _draft(self, user_id: UUID, r: Release, now: datetime, tz: ZoneInfo) -> AlertDraft:
        text = heads_up(r, now, tz)
        link = screen_link(self._web_url, "/chart")
        return AlertDraft(
            user_id=user_id,
            type=AlertType.RELEASE_HEADS_UP,
            # A moved release has a new key and is announced again.
            dedupe_key=f"release:{r.event.value}:{r.ts.isoformat()}",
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


def releases_now(
    store: ReleaseStore, settings: Callable[[], AnalysisSettings]
) -> Callable[[datetime], Sequence[Release]]:
    """The releases whose warning window holds a given time. It never raises: an alert goes out
    without its extra line rather than not at all."""

    def near(now: datetime) -> Sequence[Release]:
        try:
            context = settings().context
            before = timedelta(minutes=context.warn_before_minutes)
            after = timedelta(minutes=context.warn_after_minutes)
            found = store.releases(now - after, now + before + _MICRO)
            return in_window(found, now, before, after)
        except DatabaseError as exc:
            log.error("release calendar: not read for an alert: %s", why(exc))
        except Exception:
            log.exception("release calendar: not read for an alert")
        return ()

    return near


def brief_releases(store: ReleaseStore, now: datetime) -> BriefReleases:
    """The releases of the 24 hours from now, and the events with no date ahead."""
    ahead = store.releases(now)
    listed = {r.event for r in ahead}
    return BriefReleases(
        tuple(r for r in ahead if r.ts < now + BRIEF_AHEAD),
        tuple(e for e in ReleaseEvent if e not in listed),
    )
