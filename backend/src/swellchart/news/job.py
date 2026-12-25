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
from swellchart.domain import ContextSourceError, NewsSource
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
    left_out: int = 0  # items without a title or a link of the source's own


@dataclass(frozen=True, slots=True)
class Usable:
    items: list[FeedItem]
    left_out: int


def usable_items(body: bytes, spec: SourceSpec) -> Usable:
    """The feed's clean items. Raises `SourceProblem` when it cannot be read or holds none."""
    try:
        raw = parse_feed(body)
    except FeedUnreadableError as exc:
        raise SourceProblem(ContextSourceError.CHANGED, str(exc)) from exc
    items = [item for r in raw if (item := clean_item(r, spec)) is not None]
    if not items:
        raise SourceProblem(ContextSourceError.CHANGED, "no usable item")
    return Usable(items, len(raw) - len(items))


class NewsJob:
    def __init__(
        self,
        store: NewsStore,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], datetime],
        sources: Sequence[SourceSpec] = SOURCES,
    ) -> None:
        self._store = store
        self._transport = transport
        self._clock = clock
        self._sources = sources
        # After a database error, which no stored state can record: (tries in a row, next one).
        self._held: dict[NewsSource, tuple[int, datetime]] = {}
        # Items left out at the last read, of how many: the warning is for a change.
        self._left: dict[NewsSource, tuple[int, int]] = {}

    def run(self) -> NewsReport:
        report = NewsReport()
        now = self._clock()
        states = self._store.states()
        for spec in self._sources:
            state = states.get(spec.key)
            held = self._held.get(spec.key)
            if (state is not None and state.next_try_at - SLACK > now) or (
                held is not None and held[1] - SLACK > now
            ):
                continue
            report.asked += 1
            try:
                self._ask(spec, state, report)
                self._held.pop(spec.key, None)
            except DatabaseError as exc:
                report.failed += 1
                log.error("news: %s: %s", spec.key.value, db.why(exc))
                tries = 1 if held is None else held[0] + 1
                wait = next_try(spec, now, error=ContextSourceError.UNREACHABLE, failures=tries)
                self._held[spec.key] = (tries, wait)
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
            spec,
            etag=None if state is None else state.etag,
            last_modified=None if state is None else state.last_modified,
            transport=self._transport,
        )
        received_at = self._clock()  # once per answer, as soon as it is all here
        next_try_at = next_try(spec, received_at)
        if fetched is None:
            self._store.save_unchanged(spec.key, at=received_at, next_try_at=next_try_at)
            return
        usable = usable_items(fetched.body, spec)
        self._note_left_out(spec, usable, report)
        new = self._store.save_read(
            spec.key,
            usable.items,
            received_at=received_at,
            etag=fetched.etag,
            last_modified=fetched.last_modified,
            next_try_at=next_try_at,
        )
        report.new += new
        log.debug("news: %s: %d new", spec.key.value, new)

    def _note_left_out(self, spec: SourceSpec, usable: Usable, report: NewsReport) -> None:
        total = usable.left_out + len(usable.items)
        share = (usable.left_out, total)
        changed = self._left.get(spec.key) != share
        self._left[spec.key] = share
        if not usable.left_out:
            return
        report.left_out += usable.left_out
        log.log(
            logging.WARNING if changed and 3 * usable.left_out > total else logging.INFO,
            "news: %s: %d of %d items left out (no title, or no link of its own site)",
            spec.key.value,
            usable.left_out,
            total,
        )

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
