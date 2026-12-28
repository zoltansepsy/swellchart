# ruff: noqa: S608
# The f-strings below splice in only module constants (column lists); every value goes through
# query parameters.
"""Where headlines are stored (#114; spec: Core tables > news_headline, news_source). Shared data:
one copy for every member.

What a stored headline said, and when, is never changed (the database refuses it): an edit is a new
version beside the first. Only the labels may be recomputed (`relabel`). Whatever reads headlines
without naming sources gets the feeds (`FEEDS`), and a source stored by a newer version, which this
one does not know, is skipped, so that a release can be taken back. `save_read` is one
transaction under one advisory lock, so two writers cannot store a headline twice.
`MemoryNewsStore` mirrors `PostgresNewsStore` for tests.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Protocol

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from swellchart.db import exact_connection, get_pool
from swellchart.domain import (
    ContextSourceError,
    NewsAbout,
    NewsHeldBack,
    NewsKind,
    NewsSource,
    NewsTopic,
)
from swellchart.news.intake import MAX_VERSIONS, first_of_each, new_rows
from swellchart.news.model import (
    IMPORTANT,
    FeedItem,
    Headline,
    Labels,
    Marked,
    NewRow,
    PushedItem,
    Row,
    SourceState,
    build_headlines,
    marking_version,
)
from swellchart.news.sources import FEEDS

log = logging.getLogger("swellchart.worker")

# Any number not used elsewhere: the advisory lock under which a read is saved.
_LOCK = 114
_BATCH = 500  # rows per transaction of `relabel`
_KNOWN = [s.value for s in NewsSource]
REPEAT_WITHIN = timedelta(hours=24)  # the same text within this is shown once (`tree`)


Labeller = Callable[[NewsSource, str], Labels | None]


class NewsStore(Protocol):
    def states(self) -> dict[NewsSource, SourceState]: ...

    def newest(self, sources: Sequence[NewsSource] = ()) -> dict[NewsSource, datetime]:
        """The newest `listed_at` per source of `sources` (none named: per feed)."""
        ...

    def save_pushed(self, items: Sequence[PushedItem]) -> int:
        """Stores items of `tree` in the order given; returns how many rows are new. An item
        with the title of its latest version adds nothing. A new item with exactly the text of
        another that was shown within a day is held back and points to it."""
        ...

    def prune_held_back(self, before: datetime, *, limit: int) -> int:
        """Deletes, whole, up to `limit` items of `tree` of which every version is held back and
        the last arrived before `before`; returns how many."""
        ...

    def switch_tree(self, *, off: bool, at: datetime) -> None:
        """Notes whether the worker runs with the connection to Tree News."""
        ...

    def forget(self) -> int:
        """Deletes every row of `tree` and its state, but not that it is switched off; returns the
        number of headline rows."""
        ...

    def beside(
        self,
        unmatched_from: Sequence[str],
        *,
        between: tuple[datetime, datetime],
        read_until: datetime,
    ) -> list[Headline]:
        """What may stand beside a price move (#140): the items of any source that are shown, and
        posts of `unmatched_from` (handles in lower case) held back only because no word matched.
        Of those, the ones listed in `between` (both ends included), or published in it and listed
        no later than `read_until`."""
        ...

    def items(self, ids: Sequence[int]) -> list[Headline]:
        """The items whose first versions have these ids."""
        ...

    def authors(self, since: datetime) -> set[str]:
        """The handles of the stored posts received since."""
        ...

    def article_links(self, since: datetime) -> list[str]:
        """The links of the articles of `tree` received since, one for each, shown or not."""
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
        """Stores a good read; returns how many rows are new. Nothing is stored of an answer
        received before the last good one that was saved."""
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

    def headlines(
        self,
        *,
        limit: int,
        topics: Sequence[NewsTopic] = (),
        sources: Sequence[NewsSource] = (),
        before: tuple[datetime, int] | None = None,
        posts: bool | None = None,
    ) -> list[Headline]:
        """The relevant headlines of `sources` (none named: of the feeds), newest listed first;
        `posts`: only the posts (True) or all but them (False).
        `before` is the time and id of the last one of the page before. Relevance and topic are
        those of the latest version."""
        ...

    def marks(
        self,
        *,
        limit: int,
        since: datetime | None = None,
        sources: Sequence[NewsSource] = (),
        topics: Sequence[NewsTopic] = IMPORTANT,
    ) -> list[Marked]:
        """The headlines that count on `topics` (`marking_version`; by default those that get a
        chart mark), the newest first; `since` is by the time the marking version was received.
        No `sources` named: the feeds."""
        ...

    def collecting_since(self, sources: Sequence[NewsSource] = ()) -> datetime | None:
        """When the first stored headline of these sources (none named: the feeds) was received;
        None: nothing is stored."""
        ...

    def rows(
        self,
        start: datetime | None,
        end: datetime | None,
        *,
        sources: Sequence[NewsSource] = (),
    ) -> list[Row]:
        """Every stored version of `sources` (none named: of the feeds) received from `start` up
        to `end`, oldest first."""
        ...

    def relabel(self, labeller: Labeller, *, dry_run: bool) -> list[tuple[Row, Row]]:
        """Puts `labeller`'s labels on every stored row whose labels differ, and returns those rows
        as they were and as they become. Nothing else of a row changes; None keeps a row's
        labels. Works through the rows in batches, each saved before the next is read."""
        ...


# Postgres ---------------------------------------------------------------------------------------

_COLUMNS = (
    "id, source, item_key, version, title, summary, link, published_at, received_at, seen_after, "
    "live, listed_at, about, topic, author, kind"
)
_INSERT = (
    "insert into news_headline (source, item_key, version, title, summary, link, published_at, "
    "received_at, seen_after, live, listed_at, about, topic) "
    "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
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
        row["author"],
        None if row["kind"] is None else NewsKind(row["kind"]),
    )


# The first version of each item (its place in lists) beside its latest (what it says now).
_ITEMS = (
    "select f.source, f.item_key from news_headline f "
    "cross join lateral (select about, topic from news_headline l "
    "where l.source = f.source and l.item_key = f.item_key "
    "order by l.version desc limit 1) latest "
    "where f.version = 1 and cardinality(latest.about) > 0 "
)
_NEWEST_FIRST = "order by f.listed_at desc, f.id desc limit %(limit)s"


# The items that may stand beside a price move. `listed_at` is bounded on both sides, so that the
# index on it serves.
_BESIDE = (
    "select f.source, f.item_key from news_headline f "
    "cross join lateral (select about, held_back, kind, author from news_headline l "
    "where l.source = f.source and l.item_key = f.item_key "
    "order by l.version desc limit 1) latest "
    "where f.version = 1 and f.source = any(%(sources)s) "
    "and f.listed_at between %(since)s and %(read_until)s "
    "and (f.listed_at <= %(until)s or f.published_at between %(since)s and %(until)s) "
    "and (cardinality(latest.about) > 0 or (f.source = 'tree' and latest.held_back = 'words' "
    "and latest.kind = 'post' and lower(latest.author) = any(%(authors)s)))"
)
_BY_ID = "select source, item_key from news_headline where version = 1 and id = any(%(ids)s)"


# The marking version of each item: relevant and important, with no such version before it.
_MARKS = (
    "select m.source, m.item_key, m.version from news_headline m "
    "where m.live and cardinality(m.about) > 0 and m.topic = any(%(topics)s) "
    "and (%(since)s::timestamptz is null or m.received_at >= %(since)s) "
    "and m.source = any(%(sources)s) "
    "and not exists (select 1 from news_headline e where e.source = m.source "
    "and e.item_key = m.item_key and e.version < m.version "
    "and cardinality(e.about) > 0 and e.topic = any(%(topics)s)) "
    "order by m.received_at desc, m.id desc limit %(limit)s"
)


def _versions(conn: Connection[Any], items: Sequence[tuple[str, str]]) -> list[Headline]:
    """These items, by source and key, with all their versions."""
    rows = _select(
        conn,
        "(source, item_key) in (select * from unnest(%s::text[], %s::text[]))",
        [[s for s, _ in items], [k for _, k in items]],
    )
    return build_headlines(rows)


def _entries(conn: Connection[Any], query: str, params: Mapping[str, Any]) -> list[Headline]:
    """The items `query` finds, with all their versions."""
    found = conn.execute(query, params).fetchall()
    return _versions(conn, found) if found else []


def _named(sources: Sequence[NewsSource]) -> list[str]:
    """What a query filters `source` by: the sources asked for, else the feeds."""
    return [s.value for s in sources or FEEDS]


def _select(conn: Connection[Any], where: str, params: Any, order: str = "id") -> list[Row]:
    with conn.cursor(row_factory=dict_row) as cur:
        found = cur.execute(
            f"select {_COLUMNS} from news_headline where {where} order by {order}", params
        ).fetchall()
    return [_row(r) for r in found]


_REMEMBERED = 2000


class _Repeats:
    """Tree names what an item repeats. When that one was never shown, the first of its repeats
    is, and the later ones are held back: which they were is kept in memory only."""

    def __init__(self) -> None:
        self._first: dict[str, int] = {}

    def get(self, key: str) -> int | None:
        return self._first.get(key)

    def add(self, key: str, number: int) -> None:
        self._first.setdefault(key, number)
        while len(self._first) > _REMEMBERED:
            del self._first[next(iter(self._first))]

    def clear(self) -> None:
        self._first.clear()


class PostgresNewsStore:
    """`NewsStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool
        self._repeats = _Repeats()

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def states(self) -> dict[NewsSource, SourceState]:
        with (
            exact_connection(self._pool()) as conn,
            conn.cursor(row_factory=dict_row) as cur,
        ):
            # Through jsonb: `switched_off` is missing until its migration is applied. Never
            # `select *`: a statement prepared before the migration would fail after it.
            rows = cur.execute(
                "select source, tried_at, read_at, next_try_at, error, error_note, failures, "
                "etag, last_modified, "
                "coalesce((to_jsonb(news_source) ->> 'switched_off')::boolean, false) "
                "as switched_off from news_source where source = any(%s)",
                [_KNOWN],
            ).fetchall()
        found = {}
        for r in rows:
            found[NewsSource(r["source"])] = SourceState(
                NewsSource(r["source"]),
                r["tried_at"],
                r["read_at"],
                r["next_try_at"],
                None if r["error"] is None else ContextSourceError(r["error"]),
                r["error_note"],
                r["failures"],
                r["etag"],
                r["last_modified"],
                r["switched_off"],
            )
        return found

    def newest(self, sources: Sequence[NewsSource] = ()) -> dict[NewsSource, datetime]:
        with exact_connection(self._pool()) as conn:
            # One look into the index on (source, listed_at) per feed, however large the table is.
            rows = conn.execute(
                "select s, (select max(listed_at) from news_headline where source = s) "
                "from unnest(%s::text[]) s",
                [_named(sources)],
            ).fetchall()
        return {NewsSource(source): at for source, at in rows if at is not None}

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
            # An older answer that is saved late, by a second worker, would read as an edit.
            if seen_after is not None and received_at < seen_after:
                _dropped(source)
                return 0
            known: dict[str, list[Row]] = {}
            for stored in _select(
                conn,
                "source = %s and item_key = any(%s)",
                [source.value, [i.key for i in items]],
            ):
                known.setdefault(stored.key, []).append(stored)
            rows = new_rows(
                source,
                items,
                known=known,
                seen_after=seen_after,
                received_at=received_at,
            )
            for new in rows:
                conn.execute(_INSERT, _values(new))
            conn.execute(
                "insert into news_source (source, tried_at, read_at, next_try_at, etag, "
                "last_modified) values (%s, %s, %s, %s, %s, %s) on conflict (source) do update set "
                "tried_at = excluded.tried_at, "
                # A "not modified" answer takes no lock and may have been saved since.
                "read_at = greatest(news_source.read_at, excluded.read_at), "
                "next_try_at = excluded.next_try_at, etag = excluded.etag, "
                "last_modified = excluded.last_modified, error = null, error_note = null, "
                "failures = 0",
                [source.value, received_at, received_at, next_try_at, etag, last_modified],
            )
        return len(rows)

    def save_pushed(self, items: Sequence[PushedItem]) -> int:
        stored = 0
        shown: list[tuple[str, int]] = []  # repeats shown now, remembered once committed
        repeated = dict[str, int]()
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute("select pg_advisory_xact_lock(%s, 0)", [_LOCK])
            for item in items:
                latest = conn.execute(
                    "select version, title from news_headline where source = 'tree' "
                    "and item_key = %s order by version desc limit 1",
                    [item.key],
                ).fetchone()
                version = 1
                if latest is not None:
                    if latest[1] == item.title or latest[0] >= MAX_VERSIONS:
                        continue
                    version = latest[0] + 1
                repeat_of = None
                if version == 1 and item.held_back is None:
                    # `listed_at` is at most `received_at`, and is what the index is on.
                    found = conn.execute(
                        "select id from news_headline where source = 'tree' and title = %s "
                        "and held_back is null and item_key <> %s and listed_at >= %s "
                        "order by id limit 1",
                        [item.title, item.key, item.received_at - REPEAT_WITHIN],
                    ).fetchone()
                    repeat_of = None if found is None else found[0]
                    if repeat_of is None and item.repeats and item.repeats != item.key:
                        found = conn.execute(
                            "select coalesce(repeat_of, id) from news_headline where "
                            "source = 'tree' and item_key = %s and (held_back is null or "
                            "repeat_of is not null) order by version limit 1",
                            [item.repeats],
                        ).fetchone()
                        repeat_of = found[0] if found else None
                        repeat_of = repeat_of or repeated.get(item.repeats)
                        repeat_of = repeat_of or self._repeats.get(item.repeats)
                held = NewsHeldBack.REPEAT if repeat_of is not None else item.held_back
                number = conn.execute(
                    "insert into news_headline (source, item_key, version, title, summary, link, "
                    "published_at, received_at, seen_after, live, listed_at, about, topic, kind, "
                    "author, relayed_at, held_back, repeat_of) values ('tree', %s, %s, %s, %s, %s, "
                    "%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
                    [
                        item.key,
                        version,
                        item.title,
                        item.note,
                        item.link,
                        item.published_at,
                        item.received_at,
                        item.seen_after,
                        item.live,
                        item.listed_at,
                        [] if held else [a.value for a in item.labels.about],
                        item.labels.topic.value,
                        item.kind.value,
                        item.author,
                        item.relayed_at,
                        None if held is None else held.value,
                        repeat_of,
                    ],
                ).fetchone()
                stored += 1
                if number and item.repeats and version == 1 and held is None:
                    repeated.setdefault(item.repeats, number[0])
                    shown.append((item.repeats, number[0]))
        for key, number_shown in shown:
            self._repeats.add(key, number_shown)
        return stored

    def prune_held_back(self, before: datetime, *, limit: int) -> int:
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute("select pg_advisory_xact_lock(%s, 0)", [_LOCK])
            found = conn.execute(
                "with old as (select item_key from news_headline where source = 'tree' "
                "group by item_key "
                # By item: with one version shown, the whole item stays.
                "having bool_and(held_back is not null) and max(received_at) < %s "
                # What stands beside a price move is kept for good (#140).
                "and not bool_or(exists (select 1 from price_move_headline p "
                "where p.headline_id = news_headline.id)) "
                "limit %s), "
                "gone as (delete from news_headline where source = 'tree' "
                "and item_key in (select item_key from old)) "
                "select count(*) from old",
                [before, limit],
            ).fetchone()
        return found[0] if found else 0

    def forget(self) -> int:
        self._repeats.clear()
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute("select pg_advisory_xact_lock(%s, 0)", [_LOCK])
            _blank_tree_alerts(conn)  # first: it reads the rows that go
            count = conn.execute("delete from news_headline where source = 'tree'").rowcount
            # "Switched off" stays. Read through jsonb: the column may not be there yet.
            off = "coalesce((to_jsonb(news_source) ->> 'switched_off')::boolean, false)"
            conn.execute(f"delete from news_source where source = 'tree' and not {off}")
            conn.execute(
                "update news_source set read_at = null, error = null, error_note = null, "
                f"failures = 0, etag = null where source = 'tree' and {off}"
            )
        return count

    def switch_tree(self, *, off: bool, at: datetime) -> None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            if off:
                conn.execute(
                    "insert into news_source (source, tried_at, next_try_at, switched_off) "
                    "values ('tree', %s, %s, true) "
                    "on conflict (source) do update set switched_off = true",
                    [at, at],
                )
                return
            # A row that only said "switched off" goes: it was never read, and never failed.
            conn.execute(
                "delete from news_source where source = 'tree' and switched_off "
                "and read_at is null and error is null"
            )
            conn.execute("update news_source set switched_off = false where source = 'tree'")

    def beside(
        self,
        unmatched_from: Sequence[str],
        *,
        between: tuple[datetime, datetime],
        read_until: datetime,
    ) -> list[Headline]:
        since, until = between
        params = {
            "sources": _KNOWN,
            "since": since,
            "until": until,
            "read_until": read_until,
            "authors": list(unmatched_from),
        }
        with exact_connection(self._pool()) as conn:
            return _entries(conn, _BESIDE, params)

    def items(self, ids: Sequence[int]) -> list[Headline]:
        with exact_connection(self._pool()) as conn:
            return _entries(conn, _BY_ID, {"ids": list(ids)})

    def authors(self, since: datetime) -> set[str]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select distinct author from news_headline where source = 'tree' "
                "and author is not null and listed_at >= %s",
                [since],
            ).fetchall()
        return {author for (author,) in rows}

    def article_links(self, since: datetime) -> list[str]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select link from news_headline where source = 'tree' and kind = 'article' "
                "and version = 1 and link is not null and received_at >= %s",
                [since],
            ).fetchall()
        return [link for (link,) in rows]

    def save_unchanged(self, source: NewsSource, *, at: datetime, next_try_at: datetime) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into news_source (source, tried_at, read_at, next_try_at) "
                "values (%s, %s, %s, %s) on conflict (source) do update set "
                "tried_at = excluded.tried_at, read_at = excluded.read_at, "
                "next_try_at = excluded.next_try_at, error = null, error_note = null, "
                "failures = 0 "
                "where news_source.read_at is null or news_source.read_at <= excluded.read_at",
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

    def headlines(
        self,
        *,
        limit: int,
        topics: Sequence[NewsTopic] = (),
        sources: Sequence[NewsSource] = (),
        before: tuple[datetime, int] | None = None,
        posts: bool | None = None,
    ) -> list[Headline]:
        if posts and NewsSource.TREE not in sources:
            return []  # no feed has posts, and finding that out would read every row
        params = {
            "at": None if before is None else before[0],
            "id": None if before is None else before[1],
            "topics": [t.value for t in topics] or None,
            "sources": _named(sources),
            "posts": posts,
            "limit": limit,
        }
        with exact_connection(self._pool()) as conn:
            return _entries(
                conn,
                _ITEMS + "and (%(at)s::timestamptz is null "
                "or (f.listed_at, f.id) < (%(at)s, %(id)s::bigint)) "
                "and (%(topics)s::text[] is null or latest.topic = any(%(topics)s)) "
                "and f.source = any(%(sources)s) "
                # Only `tree` has posts: a feed's row has no kind.
                "and (%(posts)s::boolean is null "
                "or (f.kind is not distinct from 'post') = %(posts)s) " + _NEWEST_FIRST,
                params,
            )

    def marks(
        self,
        *,
        limit: int,
        since: datetime | None = None,
        sources: Sequence[NewsSource] = (),
        topics: Sequence[NewsTopic] = IMPORTANT,
    ) -> list[Marked]:
        params = {
            "since": since,
            "topics": [t.value for t in topics],
            "sources": _named(sources),
            "limit": limit,
        }
        with exact_connection(self._pool()) as conn:
            found = conn.execute(_MARKS, params).fetchall()
            if not found:
                return []
            headlines = _versions(conn, [(source, key) for source, key, _ in found])
        of = {(h.first.source.value, h.first.key): h for h in headlines}
        marked = []
        for source, key, version in found:  # in the query's order: by the marking version
            if headline := of.get((source, key)):  # not one whose first version is gone
                row = next(r for r in headline.versions if r.version == version)
                marked.append(Marked(headline, row))
        return marked

    def collecting_since(self, sources: Sequence[NewsSource] = ()) -> datetime | None:
        with exact_connection(self._pool()) as conn:
            # Ids follow arrival, so this needs no index on `received_at`.
            row = conn.execute(
                "select received_at from news_headline where source = any(%s) order by id limit 1",
                [_named(sources)],
            ).fetchone()
        return row[0] if row else None

    def rows(
        self,
        start: datetime | None,
        end: datetime | None,
        *,
        sources: Sequence[NewsSource] = (),
    ) -> list[Row]:
        with exact_connection(self._pool()) as conn:
            conn.execute("set transaction read only")
            return _select(
                conn,
                "source = any(%(sources)s) "
                "and (%(start)s::timestamptz is null or received_at >= %(start)s) "
                "and (%(end)s::timestamptz is null or received_at < %(end)s)",
                {"sources": _named(sources), "start": start, "end": end},
                "received_at, id",
            )

    def relabel(self, labeller: Labeller, *, dry_run: bool) -> list[tuple[Row, Row]]:
        # Without the saving lock: a read only adds rows, and this only changes their labels.
        changes: list[tuple[Row, Row]] = []
        after = 0  # the last id of the batch before
        while True:
            # A transaction per batch, so no row stays locked and no run holds the whole table.
            with exact_connection(self._pool()) as conn:
                batch = _select(
                    conn,
                    "source = any(%s) and id > %s",
                    [_KNOWN, after, _BATCH],
                    "id limit %s",
                )
                found = _relabelled(batch, labeller)
                if found and not dry_run:
                    with conn.cursor() as cur:
                        cur.executemany(
                            "update news_headline set about = %s, topic = %s where id = %s",
                            [[[a.value for a in n.about], n.topic.value, n.id] for _, n in found],
                        )
            changes += found
            if len(batch) < _BATCH:
                return changes
            after = batch[-1].id


# A news alert of a Tree item is known by the item's number; a message about a move by the items
# linked to the move, shown in it or not.
_TREE_NEWS = (
    "type = 'news' and dedupe_key in "
    "(select 'news:' || id from news_headline where source = 'tree')"
)
_TREE_MOVES = (
    "type = 'price_move' and dedupe_key in "
    "(select 'price_move:' || l.move_id from price_move_headline l "
    "join news_headline h on h.id = l.headline_id where h.source = 'tree')"
)
REMOVED = "A Tree News headline, removed"


def _blank_tree_alerts(conn: Connection[Any]) -> None:
    """Takes Tree News text out of the alerts already made and out of their events. What Telegram
    delivered stays in the chats."""
    news = conn.execute(
        "update alert set summary = %(removed)s, message = %(removed)s, "
        "payload = payload - 'title' - 'link', "
        "status = case when status = 'pending' then 'expired' else status end, "
        "reason = case when status = 'pending' then 'outdated' else reason end "
        f"where {_TREE_NEWS} returning id",
        {"removed": REMOVED},
    ).fetchall()
    # The summary of such a message is its own first sentence, which quotes nothing.
    conn.execute(f"update alert set message = summary where {_TREE_MOVES}")
    # An event of one sent alert quotes its summary; one of several only counts them.
    conn.execute(
        "update event set payload = jsonb_set(payload, '{summary}', to_jsonb(%s::text)) "
        "where type = 'alert' and payload ->> 'kind' = 'sent' and payload ->> 'count' = '1' "
        "and (payload -> 'alert_ids' ->> 0)::bigint = any(%s::bigint[])",
        [f"Sent to Telegram: {REMOVED}", [r[0] for r in news]],
    )


def _dropped(source: NewsSource) -> None:
    log.info("news: %s: an answer older than the last saved read was not stored", source.value)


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
    ]


def _relabelled(rows: Sequence[Row], labeller: Labeller) -> list[tuple[Row, Row]]:
    """The rows whose labels change, before and after."""
    found = []
    for row in rows:
        labels = labeller(row.source, row.title)
        if labels is not None and (labels.about, labels.topic) != (row.about, row.topic):
            found.append((row, replace(row, about=labels.about, topic=labels.topic)))
    return found


# Memory -----------------------------------------------------------------------------------------


class MemoryNewsStore:
    """`NewsStore` in memory, for tests."""

    def __init__(self) -> None:
        self.stored: list[Row] = []
        self.sources: dict[NewsSource, SourceState] = {}
        self.pushed: dict[int, tuple[PushedItem, NewsHeldBack | None, int | None]] = {}  # by id
        self._repeats = _Repeats()
        self._lock = threading.Lock()
        self.of_moves: set[int] = set()  # headline ids beside a price move: never pruned

    def states(self) -> dict[NewsSource, SourceState]:
        return dict(self.sources)

    def newest(self, sources: Sequence[NewsSource] = ()) -> dict[NewsSource, datetime]:
        found: dict[NewsSource, datetime] = {}
        for row in self.stored:
            if row.source in (sources or FEEDS):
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
            seen_after = None if state is None else state.read_at
            if seen_after is not None and received_at < seen_after:
                _dropped(source)
                return 0
            known: dict[str, list[Row]] = {}
            for row in self.stored:
                if row.source is source and any(i.key == row.key for i in items):
                    known.setdefault(row.key, []).append(row)
            rows = new_rows(
                source,
                items,
                known=known,
                seen_after=seen_after,
                received_at=received_at,
            )
            for new in rows:
                item = new.item
                self.stored.append(
                    Row(
                        max((r.id for r in self.stored), default=0) + 1,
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
                    )
                )
            # As in Postgres: a "not modified" answer takes no lock and may have been saved since.
            current = self.sources.get(source)
            latest = None if current is None else current.read_at
            self.sources[source] = SourceState(
                source,
                received_at,
                max(received_at, latest or received_at),
                next_try_at,
                etag=etag,
                last_modified=last_modified,
                switched_off=current is not None and current.switched_off,
            )
        return len(rows)

    def save_pushed(self, items: Sequence[PushedItem]) -> int:
        stored = 0
        with self._lock:
            for item in items:
                known = [
                    r for r in self.stored if r.source is NewsSource.TREE and r.key == item.key
                ]
                version = 1
                if known:
                    latest = max(known, key=lambda r: r.version)
                    if latest.title == item.title or latest.version >= MAX_VERSIONS:
                        continue
                    version = latest.version + 1
                repeat_of = None
                if version == 1 and item.held_back is None:
                    repeat_of = next(
                        (
                            r.id
                            for r in sorted(self.stored, key=lambda r: r.id)
                            if r.source is NewsSource.TREE
                            and r.title == item.title
                            and r.key != item.key
                            and self.pushed[r.id][1] is None
                            and r.listed_at >= item.received_at - REPEAT_WITHIN
                        ),
                        None,
                    )
                    if repeat_of is None and item.repeats and item.repeats != item.key:
                        repeat_of = next(
                            (
                                self.pushed[r.id][2] or r.id
                                for r in sorted(self.stored, key=lambda r: r.id)
                                if r.source is NewsSource.TREE
                                and r.key == item.repeats
                                and (
                                    self.pushed[r.id][1] is None or self.pushed[r.id][2] is not None
                                )
                            ),
                            self._repeats.get(item.repeats),
                        )
                held = NewsHeldBack.REPEAT if repeat_of is not None else item.held_back
                number = max((r.id for r in self.stored), default=0) + 1
                self.stored.append(
                    Row(
                        number,
                        NewsSource.TREE,
                        item.key,
                        version,
                        item.title,
                        item.note,
                        item.link,
                        item.published_at,
                        item.received_at,
                        item.seen_after,
                        item.live,
                        item.listed_at,
                        () if held else item.labels.about,
                        item.labels.topic,
                        item.author,
                        item.kind,
                    )
                )
                self.pushed[number] = (item, held, repeat_of)
                if item.repeats and version == 1 and held is None:
                    self._repeats.add(item.repeats, number)
                stored += 1
        return stored

    def prune_held_back(self, before: datetime, *, limit: int) -> int:
        with self._lock:
            items: dict[str, list[Row]] = {}
            for row in self.stored:
                if row.source is NewsSource.TREE:
                    items.setdefault(row.key, []).append(row)
            old = [
                rows
                for rows in items.values()
                if all(self.pushed[r.id][1] is not None for r in rows)
                and not any(r.id in self.of_moves for r in rows)
                and max(r.received_at for r in rows) < before
            ][:limit]
            gone = {r.id for rows in old for r in rows}
            self.stored = [r for r in self.stored if r.id not in gone]
        return len(old)

    def forget(self) -> int:
        self._repeats.clear()
        with self._lock:
            kept = [r for r in self.stored if r.source is not NewsSource.TREE]
            count, self.stored = len(self.stored) - len(kept), kept
            state = self.sources.pop(NewsSource.TREE, None)
            if state is not None and state.switched_off:
                self.sources[NewsSource.TREE] = SourceState(
                    NewsSource.TREE, state.tried_at, None, state.next_try_at, switched_off=True
                )
        return count

    def switch_tree(self, *, off: bool, at: datetime) -> None:
        with self._lock:
            state = self.sources.get(NewsSource.TREE)
            if off:
                self.sources[NewsSource.TREE] = (
                    SourceState(NewsSource.TREE, at, None, at, switched_off=True)
                    if state is None
                    else replace(state, switched_off=True)
                )
            elif state is not None and state.switched_off:
                if state.read_at is None and state.error is None:
                    del self.sources[NewsSource.TREE]
                else:
                    self.sources[NewsSource.TREE] = replace(state, switched_off=False)

    def beside(
        self,
        unmatched_from: Sequence[str],
        *,
        between: tuple[datetime, datetime],
        read_until: datetime,
    ) -> list[Headline]:
        since, until = between

        def unmatched(row: Row) -> bool:
            if row.id not in self.pushed:
                return False
            item, held, _ = self.pushed[row.id]
            return (
                held is NewsHeldBack.WORDS
                and item.kind is NewsKind.POST
                and (item.author or "").lower() in unmatched_from
            )

        return [
            h
            for h in build_headlines(self.stored)
            if since <= h.first.listed_at <= read_until
            and (
                h.first.listed_at <= until
                or (h.first.published_at is not None and since <= h.first.published_at <= until)
            )
            and (h.latest.about or unmatched(h.latest))
        ]

    def items(self, ids: Sequence[int]) -> list[Headline]:
        return [h for h in build_headlines(self.stored) if h.first.id in ids]

    def article_links(self, since: datetime) -> list[str]:
        with self._lock:
            return [
                row.link
                for row in self.stored
                if row.id in self.pushed
                and self.pushed[row.id][0].kind is NewsKind.ARTICLE
                and row.version == 1
                and row.link
                and row.received_at >= since
            ]

    def authors(self, since: datetime) -> set[str]:
        return {
            item.author
            for row in self.stored
            if row.id in self.pushed
            and row.listed_at >= since
            and (item := self.pushed[row.id][0]).author
        }

    def save_unchanged(self, source: NewsSource, *, at: datetime, next_try_at: datetime) -> None:
        state = self.sources.get(source) or SourceState(source, at, at, next_try_at)
        if state.read_at is not None and at < state.read_at:
            return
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

    def headlines(
        self,
        *,
        limit: int,
        topics: Sequence[NewsTopic] = (),
        sources: Sequence[NewsSource] = (),
        before: tuple[datetime, int] | None = None,
        posts: bool | None = None,
    ) -> list[Headline]:
        found = [
            h
            for h in build_headlines(self.stored)
            if h.latest.about
            and (not topics or h.latest.topic in topics)
            and h.first.source in (sources or FEEDS)
            and (posts is None or (h.first.kind is NewsKind.POST) == posts)
            and (before is None or (h.first.listed_at, h.first.id) < before)
        ]
        return found[:limit]

    def marks(
        self,
        *,
        limit: int,
        since: datetime | None = None,
        sources: Sequence[NewsSource] = (),
        topics: Sequence[NewsTopic] = IMPORTANT,
    ) -> list[Marked]:
        found = [
            Marked(h, row)
            for h in build_headlines(self.stored)
            if (row := marking_version(h, topics))
            and (since is None or row.received_at >= since)
            and row.source in (sources or FEEDS)
        ]
        found.sort(key=lambda m: (m.version.received_at, m.version.id), reverse=True)
        return found[:limit]

    def collecting_since(self, sources: Sequence[NewsSource] = ()) -> datetime | None:
        held = [r for r in self.stored if r.source in (sources or FEEDS)]
        return min(held, key=lambda r: r.id).received_at if held else None

    def rows(
        self,
        start: datetime | None,
        end: datetime | None,
        *,
        sources: Sequence[NewsSource] = (),
    ) -> list[Row]:
        return sorted(
            (
                r
                for r in self.stored
                if r.source in (sources or FEEDS)
                and (start is None or r.received_at >= start)
                and (end is None or r.received_at < end)
            ),
            key=lambda r: (r.received_at, r.id),
        )

    def relabel(self, labeller: Labeller, *, dry_run: bool) -> list[tuple[Row, Row]]:
        with self._lock:
            changes = _relabelled(self.stored, labeller)
            if not dry_run:
                new = {row.id: row for _, row in changes}
                self.stored = [new.get(r.id, r) for r in self.stored]
        return changes


@lru_cache
def get_news_store() -> NewsStore:
    return PostgresNewsStore()
