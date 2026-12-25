# ruff: noqa: S608
# The f-strings below splice in only module constants (column lists); every value goes through
# query parameters.
"""Where headlines are stored (#114; spec: Core tables > news_headline, news_source). Shared data:
one copy for every member.

A stored headline is never changed (the database refuses it): an edit is a new version beside the
first. `save_read` is one transaction under one advisory lock, so two writers cannot store a
headline twice. `MemoryNewsStore` mirrors `PostgresNewsStore` for tests.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from functools import lru_cache
from typing import Any, Protocol

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from swellchart.db import exact_connection, get_pool
from swellchart.domain import ContextSourceError, NewsAbout, NewsSource, NewsTopic
from swellchart.news.grouping import WINDOW, Member
from swellchart.news.intake import first_of_each, listed_when_not_live, new_rows
from swellchart.news.model import (
    FeedItem,
    Labels,
    NewRow,
    Row,
    SourceState,
    Story,
    build_stories,
)

# Any number not used elsewhere: the advisory lock under which a read is saved.
_LOCK = 114


Labeller = Callable[[NewsSource, str], Labels | None]


class NewsStore(Protocol):
    def states(self) -> dict[NewsSource, SourceState]: ...

    def newest(self) -> dict[NewsSource, datetime]:
        """The newest `listed_at` per source."""
        ...

    def save_read(
        self,
        source: NewsSource,
        items: Sequence[FeedItem],
        *,
        received_at: datetime,
        etag: str | None,
        last_modified: str | None,
        next_try_at: datetime,
    ) -> int:
        """Stores a good read; returns how many rows are new."""
        ...

    def save_unchanged(self, source: NewsSource, *, at: datetime, next_try_at: datetime) -> None:
        """A "not modified" answer: the source was read, the conditions stay."""
        ...

    def save_failure(
        self,
        source: NewsSource,
        error: ContextSourceError,
        note: str,
        *,
        at: datetime,
        next_try_at: datetime,
    ) -> None:
        """`read_at` and the conditions stay."""
        ...

    def stories(
        self,
        *,
        limit: int,
        topics: Sequence[NewsTopic] = (),
        sources: Sequence[NewsSource] = (),
        before: tuple[datetime, int] | None = None,
    ) -> list[Story]:
        """Relevant stories, newest listed first; `before` is the last one of the page before.
        A story matches when one of its relevant headlines does, for each filter on its own."""
        ...

    def rows(self, start: datetime | None, end: datetime | None) -> list[Row]:
        """Every stored version received from `start` up to `end`, oldest first."""
        ...

    def relabel(self, labeller: Labeller, *, dry_run: bool) -> int:
        """Puts `labeller`'s labels on every stored row whose labels differ, and returns how many
        that is. Nothing else of a row changes; None keeps a row's labels."""
        ...


def _bounds(items: Sequence[FeedItem], known: Mapping[str, object], received_at: datetime) -> Any:
    """The span of story times the unseen items could join, or None when there are none."""
    unseen = [listed_when_not_live(i, received_at) for i in items if i.key not in known]
    if not unseen:
        return None
    # A live item is listed at `received_at`, so the span ends a window after it.
    return min(unseen) - WINDOW, received_at + WINDOW


# Postgres ---------------------------------------------------------------------------------------

_COLUMNS = (
    "id, source, item_key, version, title, summary, link, published_at, received_at, seen_after, "
    "live, listed_at, about, topic, story_id"
)
_INSERT = (
    "insert into news_headline (source, item_key, version, title, summary, link, published_at, "
    "received_at, seen_after, live, listed_at, about, topic, story_id) "
    "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)


def _row(row: Mapping[str, Any]) -> Row:
    return Row(
        row["id"],
        NewsSource(row["source"]),
        row["item_key"],
        row["version"],
        row["title"],
        row["summary"],
        row["link"],
        row["published_at"],
        row["received_at"],
        row["seen_after"],
        row["live"],
        row["listed_at"],
        tuple(NewsAbout(a) for a in row["about"]),
        NewsTopic(row["topic"]),
        row["story_id"],
    )


def _select(conn: Connection[Any], where: str, params: Any, order: str = "id") -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        found = cur.execute(
            f"select {_COLUMNS} from news_headline where {where} order by {order}", params
        ).fetchall()
    return [_row(r) for r in found]


class PostgresNewsStore:
    """`NewsStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def states(self) -> dict[NewsSource, SourceState]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select source, tried_at, read_at, next_try_at, error, error_note, failures, "
                "etag, last_modified from news_source"
            ).fetchall()
        found = {}
        for source, tried, read, next_try, error, note, failures, etag, modified in rows:
            found[NewsSource(source)] = SourceState(
                NewsSource(source),
                tried,
                read,
                next_try,
                None if error is None else ContextSourceError(error),
                note,
                failures,
                etag,
                modified,
            )
        return found

    def newest(self) -> dict[NewsSource, datetime]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select source, max(listed_at) from news_headline group by source"
            ).fetchall()
        return {NewsSource(source): at for source, at in rows}

    def save_read(
        self,
        source: NewsSource,
        items: Sequence[FeedItem],
        *,
        received_at: datetime,
        etag: str | None,
        last_modified: str | None,
        next_try_at: datetime,
    ) -> int:
        items = first_of_each(items)
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute("select pg_advisory_xact_lock(%s, 0)", [_LOCK])
            row = conn.execute(
                "select read_at from news_source where source = %s", [source.value]
            ).fetchone()
            seen_after = row[0] if row else None
            known: dict[str, list[Row]] = {}
            for stored in _select(
                conn,
                "source = %s and item_key = any(%s)",
                [source.value, [i.key for i in items]],
            ):
                known.setdefault(stored.key, []).append(stored)
            members: list[Member] = []
            if (span := _bounds(items, known, received_at)) is not None:
                found = conn.execute(
                    "select h.id, h.listed_at, m.source, m.title from news_headline h "
                    "join news_headline m on coalesce(m.story_id, m.id) = h.id "
                    "where h.story_id is null and h.listed_at between %s and %s "
                    "order by h.id, m.id",
                    list(span),
                ).fetchall()
                members = [Member(i, at, NewsSource(s), title) for i, at, s, title in found]
            rows = new_rows(
                source,
                items,
                known=known,
                members=members,
                seen_after=seen_after,
                received_at=received_at,
            )
            for new in rows:
                conn.execute(_INSERT, _values(new))
            conn.execute(
                "insert into news_source (source, tried_at, read_at, next_try_at, etag, "
                "last_modified) values (%s, %s, %s, %s, %s, %s) on conflict (source) do update set "
                "tried_at = excluded.tried_at, read_at = excluded.read_at, "
                "next_try_at = excluded.next_try_at, etag = excluded.etag, "
                "last_modified = excluded.last_modified, error = null, error_note = null, "
                "failures = 0",
                [source.value, received_at, received_at, next_try_at, etag, last_modified],
            )
        return len(rows)

    def save_unchanged(self, source: NewsSource, *, at: datetime, next_try_at: datetime) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into news_source (source, tried_at, read_at, next_try_at) "
                "values (%s, %s, %s, %s) on conflict (source) do update set "
                "tried_at = excluded.tried_at, read_at = excluded.read_at, "
                "next_try_at = excluded.next_try_at, error = null, error_note = null, "
                "failures = 0",
                [source.value, at, at, next_try_at],
            )

    def save_failure(
        self,
        source: NewsSource,
        error: ContextSourceError,
        note: str,
        *,
        at: datetime,
        next_try_at: datetime,
    ) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into news_source (source, tried_at, next_try_at, error, error_note, "
                "failures) values (%s, %s, %s, %s, %s, 1) on conflict (source) do update set "
                "tried_at = excluded.tried_at, next_try_at = excluded.next_try_at, "
                "error = excluded.error, error_note = excluded.error_note, "
                "failures = news_source.failures + 1",
                [source.value, at, next_try_at, error.value, note[:200] or None],
            )

    def stories(
        self,
        *,
        limit: int,
        topics: Sequence[NewsTopic] = (),
        sources: Sequence[NewsSource] = (),
        before: tuple[datetime, int] | None = None,
    ) -> list[Story]:
        params = {
            "at": None if before is None else before[0],
            "id": None if before is None else before[1],
            "topics": [t.value for t in topics] or None,
            "sources": [s.value for s in sources] or None,
            "limit": limit,
        }
        with exact_connection(self._pool()) as conn:
            ids = [
                r[0]
                for r in conn.execute(
                    "select h.id from news_headline h where h.story_id is null "
                    "and (%(at)s::timestamptz is null "
                    "or (h.listed_at, h.id) < (%(at)s, %(id)s::bigint)) "
                    "and exists (select 1 from news_headline m "
                    "where coalesce(m.story_id, m.id) = h.id and cardinality(m.about) > 0 "
                    "and (%(topics)s::text[] is null or m.topic = any(%(topics)s)) "
                    "and (%(sources)s::text[] is null or m.source = any(%(sources)s))) "
                    "order by h.listed_at desc, h.id desc limit %(limit)s",
                    params,
                ).fetchall()
            ]
            if not ids:
                return []
            rows = _select(conn, "coalesce(story_id, id) = any(%s)", [ids])
        return build_stories(rows)

    def rows(self, start: datetime | None, end: datetime | None) -> list[Row]:
        with exact_connection(self._pool()) as conn:
            conn.execute("set transaction read only")
            return _select(
                conn,
                "(%(start)s::timestamptz is null or received_at >= %(start)s) "
                "and (%(end)s::timestamptz is null or received_at < %(end)s)",
                {"start": start, "end": end},
                "received_at, id",
            )

    def relabel(self, labeller: Labeller, *, dry_run: bool) -> int:
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute("select pg_advisory_xact_lock(%s, 0)", [_LOCK])
            changes = _relabelled(_select(conn, "true", []), labeller)
            if not dry_run:
                for row in changes:
                    conn.execute(
                        "update news_headline set about = %s, topic = %s where id = %s",
                        [[a.value for a in row.about], row.topic.value, row.id],
                    )
        return len(changes)


def _values(new: NewRow) -> list[Any]:
    item = new.item
    return [
        new.source.value,
        item.key,
        new.version,
        item.title,
        item.summary,
        item.link,
        item.published_at,
        new.received_at,
        new.seen_after,
        new.live,
        new.listed_at,
        [a.value for a in new.labels.about],
        new.labels.topic.value,
        new.story_id,
    ]


def _relabelled(rows: Sequence[Row], labeller: Labeller) -> list[Row]:
    """The rows whose labels change, with the new ones."""
    found = []
    for row in rows:
        labels = labeller(row.source, row.title)
        if labels is not None and (labels.about, labels.topic) != (row.about, row.topic):
            found.append(replace(row, about=labels.about, topic=labels.topic))
    return found


# Memory -----------------------------------------------------------------------------------------


class MemoryNewsStore:
    """`NewsStore` in memory, for tests."""

    def __init__(self) -> None:
        self.headlines: list[Row] = []
        self.sources: dict[NewsSource, SourceState] = {}
        self._lock = threading.Lock()

    def states(self) -> dict[NewsSource, SourceState]:
        return dict(self.sources)

    def newest(self) -> dict[NewsSource, datetime]:
        found: dict[NewsSource, datetime] = {}
        for row in self.headlines:
            found[row.source] = max(row.listed_at, found.get(row.source, row.listed_at))
        return found

    def save_read(
        self,
        source: NewsSource,
        items: Sequence[FeedItem],
        *,
        received_at: datetime,
        etag: str | None,
        last_modified: str | None,
        next_try_at: datetime,
    ) -> int:
        items = first_of_each(items)
        with self._lock:
            state = self.sources.get(source)
            known: dict[str, list[Row]] = {}
            for row in self.headlines:
                if row.source is source and any(i.key == row.key for i in items):
                    known.setdefault(row.key, []).append(row)
            members: list[Member] = []
            if (span := _bounds(items, known, received_at)) is not None:
                roots = {
                    r.id: r.listed_at
                    for r in self.headlines
                    if r.story_id is None and span[0] <= r.listed_at <= span[1]
                }
                members = [
                    Member(r.story_id or r.id, roots[r.story_id or r.id], r.source, r.title)
                    for r in sorted(self.headlines, key=lambda r: (r.story_id or r.id, r.id))
                    if (r.story_id or r.id) in roots
                ]
            rows = new_rows(
                source,
                items,
                known=known,
                members=members,
                seen_after=None if state is None else state.read_at,
                received_at=received_at,
            )
            for new in rows:
                item = new.item
                self.headlines.append(
                    Row(
                        max((r.id for r in self.headlines), default=0) + 1,
                        source,
                        item.key,
                        new.version,
                        item.title,
                        item.summary,
                        item.link,
                        item.published_at,
                        new.received_at,
                        new.seen_after,
                        new.live,
                        new.listed_at,
                        new.labels.about,
                        new.labels.topic,
                        new.story_id,
                    )
                )
            self.sources[source] = SourceState(
                source,
                received_at,
                received_at,
                next_try_at,
                etag=etag,
                last_modified=last_modified,
            )
        return len(rows)

    def save_unchanged(self, source: NewsSource, *, at: datetime, next_try_at: datetime) -> None:
        state = self.sources.get(source) or SourceState(source, at, at, next_try_at)
        self.sources[source] = replace(
            state,
            tried_at=at,
            read_at=at,
            next_try_at=next_try_at,
            error=None,
            error_note=None,
            failures=0,
        )

    def save_failure(
        self,
        source: NewsSource,
        error: ContextSourceError,
        note: str,
        *,
        at: datetime,
        next_try_at: datetime,
    ) -> None:
        state = self.sources.get(source) or SourceState(source, at, None, next_try_at)
        self.sources[source] = replace(
            state,
            tried_at=at,
            next_try_at=next_try_at,
            error=error,
            error_note=note[:200] or None,
            failures=state.failures + 1,
        )

    def stories(
        self,
        *,
        limit: int,
        topics: Sequence[NewsTopic] = (),
        sources: Sequence[NewsSource] = (),
        before: tuple[datetime, int] | None = None,
    ) -> list[Story]:
        def matches(story: Story) -> bool:
            relevant = [r for h in story.headlines for r in h.versions if r.about]
            return any(
                (not topics or r.topic in topics) and (not sources or r.source in sources)
                for r in relevant
            )

        found = [
            s
            for s in build_stories(self.headlines)
            if matches(s) and (before is None or (s.listed_at, s.id) < before)
        ]
        return found[:limit]

    def rows(self, start: datetime | None, end: datetime | None) -> list[Row]:
        return sorted(
            (
                r
                for r in self.headlines
                if (start is None or r.received_at >= start)
                and (end is None or r.received_at < end)
            ),
            key=lambda r: (r.received_at, r.id),
        )

    def relabel(self, labeller: Labeller, *, dry_run: bool) -> int:
        with self._lock:
            changes = {r.id: r for r in _relabelled(self.headlines, labeller)}
            if not dry_run:
                self.headlines = [changes.get(r.id, r) for r in self.headlines]
        return len(changes)


@lru_cache
def get_news_store() -> NewsStore:
    return PostgresNewsStore()
