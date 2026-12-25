"""Where the release calendar is stored (#113; spec: Core tables > release_event,
release_source). Shared: no method takes a member.

A page that was read replaces the future dates of the years it lists, so a moved or cancelled
release goes; past ones, and years the page does not mention, stay. A failed read changes
nothing but the source's state. `MemoryReleaseStore` mirrors `PostgresReleaseStore` for tests.
"""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from psycopg_pool import ConnectionPool

from swellchart.db import exact_connection, get_pool
from swellchart.domain import ContextSourceError, ReleaseEvent
from swellchart.releases.model import Release, RemovalsRefusedError, SourceState
from swellchart.releases.pages import NEW_YORK


@dataclass(frozen=True, slots=True)
class ReadResult:
    added: tuple[Release, ...]
    removed: tuple[Release, ...]


class ReleaseStore(Protocol):
    def releases(self, start: datetime, end: datetime | None = None) -> list[Release]:
        """start <= ts < end, by time."""
        ...

    def sources(self) -> dict[ReleaseEvent, SourceState]: ...

    def save_read(
        self,
        event: ReleaseEvent,
        releases: Sequence[Release],
        at: datetime,
        *,
        by_hand: bool = False,
        allow_removals: bool = False,
    ) -> ReadResult:
        """Raises `RemovalsRefusedError`, with nothing stored, unless `allow_removals`."""
        ...

    def save_failure(
        self, event: ReleaseEvent, error: ContextSourceError, at: datetime
    ) -> None: ...


def _check_removals(added: Sequence[Release], removed: Sequence[Release], at: datetime) -> None:
    """In total or in any one year (New York's): a page that adds a year must not hide what another
    one lost."""
    ahead = tuple(sorted(r for r in added if r.ts > at))
    gained, lost = (Counter(r.ts.astimezone(NEW_YORK).year for r in rs) for rs in (ahead, removed))
    if len(removed) - len(ahead) >= 2 or any(lost[year] - gained[year] >= 2 for year in lost):
        raise RemovalsRefusedError(ahead, tuple(sorted(removed)))


def _years(releases: Sequence[Release]) -> set[int]:
    """The calendar years a page lists, as New York has them."""
    return {r.ts.astimezone(NEW_YORK).year for r in releases}


class PostgresReleaseStore:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def releases(self, start: datetime, end: datetime | None = None) -> list[Release]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select ts, event from release_event where ts >= %s "
                "and (%s::timestamptz is null or ts < %s) order by ts, event",
                [start, end, end],
            ).fetchall()
        return [Release(ts, ReleaseEvent(event)) for ts, event in rows]

    def sources(self) -> dict[ReleaseEvent, SourceState]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select event, tried_at, read_at, error, by_hand from release_source"
            ).fetchall()
        return {
            ReleaseEvent(event): SourceState(
                ReleaseEvent(event),
                tried_at,
                read_at,
                None if error is None else ContextSourceError(error),
                by_hand,
            )
            for event, tried_at, read_at, error, by_hand in rows
        }

    def save_read(
        self,
        event: ReleaseEvent,
        releases: Sequence[Release],
        at: datetime,
        *,
        by_hand: bool = False,
        allow_removals: bool = False,
    ) -> ReadResult:
        times = sorted({r.ts for r in releases})
        with exact_connection(self._pool()) as conn, conn.transaction():
            # Also the lock: the worker and a hand load of the same page take turns.
            conn.execute(
                "insert into release_source (event, tried_at, read_at, by_hand) "
                "values (%s, %s, %s, %s) on conflict (event) do update "
                "set tried_at = excluded.tried_at, read_at = excluded.read_at, error = null, "
                "by_hand = excluded.by_hand",
                [event.value, at, at, by_hand],
            )
            added = conn.execute(
                "insert into release_event (event, ts) "
                "select %s, t from unnest(%s::timestamptz[]) as t "
                "on conflict do nothing returning ts",
                [event.value, times],
            ).fetchall()
            removed = conn.execute(
                "delete from release_event where event = %s and ts > %s "
                "and extract(year from ts at time zone 'America/New_York')::int = any(%s::int[]) "
                "and not ts = any(%s::timestamptz[]) returning ts",
                [event.value, at, sorted(_years(releases)), times],
            ).fetchall()
            result = ReadResult(
                tuple(sorted(Release(r[0], event) for r in added)),
                tuple(sorted(Release(r[0], event) for r in removed)),
            )
            if not allow_removals:  # raising rolls the transaction back
                _check_removals(result.added, result.removed, at)
        return result

    def save_failure(self, event: ReleaseEvent, error: ContextSourceError, at: datetime) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into release_source (event, tried_at, error) values (%s, %s, %s) "
                "on conflict (event) do update "
                "set tried_at = excluded.tried_at, error = excluded.error",
                [event.value, at, error.value],
            )


class MemoryReleaseStore:
    def __init__(self) -> None:
        self._releases: set[Release] = set()
        self._sources: dict[ReleaseEvent, SourceState] = {}
        self._lock = threading.Lock()

    def releases(self, start: datetime, end: datetime | None = None) -> list[Release]:
        with self._lock:
            return sorted(
                r for r in self._releases if r.ts >= start and (end is None or r.ts < end)
            )

    def sources(self) -> dict[ReleaseEvent, SourceState]:
        with self._lock:
            return dict(self._sources)

    def save_read(
        self,
        event: ReleaseEvent,
        releases: Sequence[Release],
        at: datetime,
        *,
        by_hand: bool = False,
        allow_removals: bool = False,
    ) -> ReadResult:
        page = {Release(r.ts, event) for r in releases}
        years = _years(releases)
        with self._lock:
            added = page - self._releases
            removed = {
                r
                for r in self._releases - page
                if r.event is event and r.ts > at and r.ts.astimezone(NEW_YORK).year in years
            }
            if not allow_removals:
                _check_removals(tuple(added), tuple(removed), at)
            self._releases = (self._releases | added) - removed
            self._sources[event] = SourceState(event, at, at, None, by_hand)
        return ReadResult(tuple(sorted(added)), tuple(sorted(removed)))

    def save_failure(self, event: ReleaseEvent, error: ContextSourceError, at: datetime) -> None:
        with self._lock:
            before = self._sources.get(event)
            read_at = None if before is None else before.read_at
            by_hand = before is not None and before.by_hand
            self._sources[event] = SourceState(event, at, read_at, error, by_hand)


def get_release_store() -> ReleaseStore:
    return PostgresReleaseStore()
