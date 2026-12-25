"""One round of reading the sources that are due (#114). Each source on its own: one that fails
never stops the others. The log gets counts and reasons, no headline text."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
from psycopg import Error as DatabaseError

from swellchart import db
from swellchart.domain import ContextSourceError
from swellchart.news.clean import clean_item
from swellchart.news.feeds import FeedUnreadableError, parse_feed
from swellchart.news.fetch import SourceProblem, read_feed
from swellchart.news.model import FeedItem, SourceState
from swellchart.news.sources import SOURCES, SourceSpec, next_try
from swellchart.news.store import NewsStore

log = logging.getLogger("swellchart.worker")

# Without it a 5-minute source, asked on a minute tick, drifts to 6 minutes.
SLACK = timedelta(seconds=20)


@dataclass
class NewsReport:
    asked: int = 0
    new: int = 0
    failed: int = 0


def usable_items(body: bytes, spec: SourceSpec) -> list[FeedItem]:
    """The feed's clean items. Raises `SourceProblem` when it cannot be read or holds none."""
    try:
        raw = parse_feed(body)
    except FeedUnreadableError as exc:
        raise SourceProblem(ContextSourceError.CHANGED, str(exc)) from exc
    items = [item for r in raw if (item := clean_item(r, spec)) is not None]
    if not items:
        raise SourceProblem(ContextSourceError.CHANGED, "no usable item")
    return items


class NewsJob:
    def __init__(
        self,
        store: NewsStore,
        *,
        client: httpx.Client,
        clock: Callable[[], datetime],
        sources: Sequence[SourceSpec] = SOURCES,
    ) -> None:
        self._store = store
        self._client = client
        self._clock = clock
        self._sources = sources

    def run(self) -> NewsReport:
        report = NewsReport()
        now = self._clock()
        states = self._store.states()
        for spec in self._sources:
            state = states.get(spec.key)
            if state is not None and state.next_try_at - SLACK > now:
                continue
            report.asked += 1
            try:
                self._ask(spec, state, report)
            except DatabaseError as exc:
                report.failed += 1
                log.error("news: %s: %s", spec.key.value, db.why(exc))
        return report

    def _ask(self, spec: SourceSpec, state: SourceState | None, report: NewsReport) -> None:
        try:
            self._read(spec, state, report)
        except SourceProblem as problem:
            self._failed(spec, state, report, problem)
            return
        except DatabaseError:
            raise
        except Exception:
            # Counted as a failure, so that a bug does not ask the site every minute.
            log.exception("news: %s: unexpected error", spec.key.value)
            unexpected = SourceProblem(ContextSourceError.CHANGED, "unexpected error")
            self._failed(spec, state, report, unexpected)
            return
        if state is not None and state.error is not None:
            log.info("news: %s is read again", spec.key.value)

    def _read(self, spec: SourceSpec, state: SourceState | None, report: NewsReport) -> None:
        fetched = read_feed(
            self._client,
            spec,
            etag=None if state is None else state.etag,
            last_modified=None if state is None else state.last_modified,
        )
        received_at = self._clock()  # once per answer, as soon as it is all here
        next_try_at = next_try(spec, received_at)
        if fetched is None:
            self._store.save_unchanged(spec.key, at=received_at, next_try_at=next_try_at)
            return
        new = self._store.save_read(
            spec.key,
            usable_items(fetched.body, spec),
            received_at=received_at,
            etag=fetched.etag,
            last_modified=fetched.last_modified,
            next_try_at=next_try_at,
        )
        report.new += new
        log.debug("news: %s: %d new", spec.key.value, new)

    def _failed(
        self,
        spec: SourceSpec,
        state: SourceState | None,
        report: NewsReport,
        problem: SourceProblem,
    ) -> None:
        report.failed += 1
        now = self._clock()
        next_try_at = next_try(
            spec,
            now,
            error=problem.error,
            failures=(0 if state is None else state.failures) + 1,
            retry_after=problem.retry_after,
        )
        self._store.save_failure(
            spec.key, problem.error, problem.note, at=now, next_try_at=next_try_at
        )
        changed = state is None or state.error is not problem.error
        log.log(
            logging.WARNING if changed else logging.DEBUG,
            "news: %s could not be read (%s: %s); next try %s",
            spec.key.value,
            problem.error.value,
            problem.note,
            f"{next_try_at:%H:%M}",
        )
