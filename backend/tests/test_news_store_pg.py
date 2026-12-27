"""The same cases on Postgres, and what only a database can show. Set
SWELLCHART_TEST_DATABASE_URL (see the README) or these are skipped. The news tables are shared:
they are emptied before and after, so use a database that holds nothing you want."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from enum import StrEnum
from threading import Barrier

import pytest
from psycopg import errors
from psycopg_pool import ConnectionPool

from swellchart.domain import (
    ContextSourceError,
    NewsHeldBack,
    NewsKind,
    NewsSource,
    NewsTopic,
)
from swellchart.news.model import Labels
from swellchart.news.store import NewsStore, PostgresNewsStore
from tests.news_fakes import item
from tests.test_news_store import CD, CHECKS, HOUR, everything, pushed, save

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")


def _empty(pool: ConnectionPool) -> None:
    with pool.connection() as conn:
        conn.execute("delete from news_headline")
        conn.execute("delete from news_source")


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    # Two: one check saves a "not modified" answer while a read is being saved.
    with ConnectionPool(URL, min_size=1, max_size=2, timeout=5, open=True) as pool:
        _empty(pool)
        yield pool
        _empty(pool)


@pytest.fixture
def store(pool: ConnectionPool) -> NewsStore:
    return PostgresNewsStore(pool)


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_postgres_store(store: NewsStore, check: Callable[[NewsStore], None]) -> None:
    check(store)


def test_an_update_is_refused(store: NewsStore, pool: ConnectionPool) -> None:
    save(store, CD, item("a"))
    with pytest.raises(errors.RestrictViolation), pool.connection() as conn:
        conn.execute("update news_headline set received_at = now()")


def test_two_savers_at_once_store_each_headline_once(store: NewsStore) -> None:
    assert URL is not None
    items = [item(str(n), f"Bitcoin story {n}") for n in range(20)]
    together = Barrier(2)
    with ConnectionPool(URL, min_size=2, max_size=2, timeout=5, open=True) as two:
        other = PostgresNewsStore(two)

        def run() -> int:
            together.wait()
            return save(other, CD, *items)

        with ThreadPoolExecutor(2) as threads:
            found = [f.result() for f in [threads.submit(run) for _ in range(2)]]
    assert sorted(found) == [0, 20]
    assert len(everything(store)) == 20


@pytest.mark.parametrize(
    ("table", "name", "enum"),
    [
        ("news_source", "news_source_known", NewsSource),
        ("news_source", "news_source_error_known", ContextSourceError),
        ("news_headline", "news_headline_source_known", NewsSource),
        ("news_headline", "news_headline_topic_known", NewsTopic),
        ("news_headline", "news_headline_kind_known", NewsKind),
        ("news_headline", "news_headline_held_back_known", NewsHeldBack),
    ],
)
def test_the_database_checks_name_the_same_values(
    pool: ConnectionPool, table: str, name: str, enum: type[StrEnum]
) -> None:
    with pool.connection() as conn:
        row = conn.execute(
            "select pg_get_constraintdef(oid) from pg_constraint "
            "where conrelid = %s::regclass and conname = %s",
            [table, name],
        ).fetchone()
    assert row is not None
    assert all(f"'{value.value}'" in row[0] for value in enum)
    assert row[0].count("'::text") == len(enum)


def test_relabel_writes_more_than_one_batch(
    store: NewsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("swellchart.news.store._BATCH", 2)
    save(store, CD, *[item(str(n), f"Bitcoin story {n}") for n in range(5)])

    def labeller(source: NewsSource, title: str) -> Labels:
        return Labels((), NewsTopic.ETF)

    assert len(store.relabel(labeller, dry_run=False)) == 5
    assert {(r.about, r.topic) for r in everything(store)} == {((), NewsTopic.ETF)}


def test_relabel_keeps_the_batches_saved_before_a_failure(
    store: NewsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("swellchart.news.store._BATCH", 2)
    save(store, CD, *[item(str(n), f"Bitcoin story {n}") for n in range(4)])
    before = sorted(everything(store), key=lambda r: r.id)
    third = before[2].title

    def labeller(source: NewsSource, title: str) -> Labels:
        if title == third:
            raise RuntimeError("the rules broke")
        return Labels((), NewsTopic.ETF)

    with pytest.raises(RuntimeError):
        store.relabel(labeller, dry_run=False)
    after = sorted(everything(store), key=lambda r: r.id)
    assert [(r.about, r.topic) for r in after[:2]] == [((), NewsTopic.ETF)] * 2
    assert after[2:] == before[2:]


def test_the_new_columns_of_a_pushed_item(store: NewsStore, pool: ConnectionPool) -> None:
    store.save_pushed([pushed("a"), pushed("b", after=HOUR), pushed("c", held=NewsHeldBack.WORDS)])
    with pool.connection() as conn:
        rows = conn.execute(
            "select item_key, kind, author, relayed_at is not null, held_back, repeat_of, id, "
            "about from news_headline order by item_key"
        ).fetchall()
    first = rows[0][6]
    assert [(*r[:6], r[7]) for r in rows] == [
        ("a", "post", "example", True, None, None, ["bitcoin"]),
        ("b", "post", "example", True, "repeat", first, []),
        ("c", "post", "example", True, "words", None, []),
    ]
