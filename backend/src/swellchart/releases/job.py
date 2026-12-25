"""The worker's work on the release calendar (#113): reading the schedule pages, and what the
alerts and the daily brief ask of the stored dates."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
from psycopg import Error as DatabaseError

from swellchart.db import why
from swellchart.domain import ContextSourceError, ReleaseEvent
from swellchart.releases.fetch import SOURCES, Source, read_page
from swellchart.releases.model import CalendarError, Release
from swellchart.releases.rules import in_window, should_read
from swellchart.releases.store import ReadResult, ReleaseStore
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)

BRIEF_AHEAD = timedelta(hours=24)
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
        result = self._store.save_read(event, releases, self._clock())
        log.info(
            "release calendar: %s read, %d new, %d removed",
            event.value,
            len(result.added),
            len(result.removed),
        )
        if result.removed:
            log.info(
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


@dataclass(frozen=True, slots=True)
class BriefReleases:
    coming: tuple[Release, ...] = ()
    missing: tuple[ReleaseEvent, ...] = ()  # no future release is stored


def brief_releases(store: ReleaseStore, now: datetime) -> BriefReleases:
    """The releases of the 24 hours from now, and the events with no date ahead."""
    ahead = store.releases(now)
    listed = {r.event for r in ahead}
    return BriefReleases(
        tuple(r for r in ahead if r.ts < now + BRIEF_AHEAD),
        tuple(e for e in ReleaseEvent if e not in listed),
    )
