"""The source `tree` in the test database (#140): its rows reach nothing that does not name it.
The rows are invented. Also: a source that this version does not know is skipped. Set
SWELLCHART_TEST_DATABASE_URL (see the README) or these are skipped."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, cast

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import connect, errors
from psycopg_pool import ConnectionPool

from swellchart.api.gaps import get_now
from swellchart.data_cli import main
from swellchart.domain import ContextSourceError, NewsSource, NewsTopic
from swellchart.news.alerts import NewsAlertJob, brief_news
from swellchart.news.cli import NewsCliDeps
from swellchart.news.model import Labels
from swellchart.news.sources import FEEDS
from swellchart.news.store import PostgresNewsStore, get_news_store
from swellchart.news.tree import parse
from swellchart.news.tree.intake import Inbox, Writer, pushed
from swellchart.news.tree.state import connected_since
from tests.alert_fakes import WEB, MemoryAlertStore
from tests.conftest import TRADER_ID, Headers
from tests.news_fakes import NOW, Clock, all_fixtures
from tests.test_news_store_pg import URL, _empty
from tests.tree_fakes import article, quoting

pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

MINUTE = timedelta(minutes=1)


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=1, timeout=5, open=True) as found:
        _empty(found)
        yield found
        _empty(found)


def add(
    pool: ConnectionPool,
    source: str,
    key: str,
    *,
    at: datetime = NOW,
    link: str | None = "https://example.com/a",
) -> None:
    """A row that passes for any list, mark, alert and brief: live, relevant and important."""
    with pool.connection() as conn:
        conn.execute(
            "insert into news_headline (source, item_key, title, link, received_at, seen_after, "
            "live, listed_at, about, topic) values (%s, %s, %s, %s, %s, %s, true, %s, "
            "'{bitcoin}', 'etf')",
            [source, key, f"Invented {key}", link, at, at - MINUTE, at],
        )


@pytest.fixture
def store(pool: ConnectionPool) -> PostgresNewsStore:
    """One Tree row, stored first, then one of a feed."""
    add(pool, "tree", "tree-item", at=NOW - 2 * MINUTE, link=None)
    add(pool, "coindesk", "feed-item")
    return PostgresNewsStore(pool)


@pytest.fixture
def api(client: TestClient, store: PostgresNewsStore) -> TestClient:
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_news_store] = lambda: store
    app.dependency_overrides[get_now] = lambda: NOW + MINUTE
    return client


def get(client: TestClient, headers: Headers, path: str) -> dict[str, Any]:
    response = client.get(path, headers=headers)
    assert response.status_code == 200, response.text
    return cast("dict[str, Any]", response.json())


def titles(found: list[dict[str, Any]]) -> list[str]:
    return [h["title"] for h in found]


def test_the_list_gives_tree_items_only_when_asked(api: TestClient, trader: Headers) -> None:
    found = get(api, trader, "/news")
    assert titles(found["headlines"]) == ["Invented feed-item"]
    assert [s["source"] for s in found["sources"]] == [s.value for s in FEEDS]
    [tree] = get(api, trader, "/news?source=tree")["headlines"]
    assert (tree["title"], tree["name"], tree["link"]) == ("Invented tree-item", "Tree News", None)
    both = get(api, trader, "/news?source=tree&source=coindesk")["headlines"]
    assert titles(both) == ["Invented feed-item", "Invented tree-item"]
    # The new parameters give no Tree row to a request that does not ask for it.
    assert titles(get(api, trader, "/news?posts=without")["headlines"]) == ["Invented feed-item"]
    assert get(api, trader, "/news?posts=only")["headlines"] == []
    every = get(api, trader, "/news?all_sources=true&posts=without")["headlines"]
    assert titles(every) == ["Invented feed-item", "Invented tree-item"]
    assert [(h["kind"], h["handle"]) for h in every] == [("article", None), ("article", None)]


@pytest.mark.parametrize("tf", ["15m", "1h", "4h", "1d"])
def test_no_chart_marks_and_no_start_of_them(
    api: TestClient,
    trader: Headers,
    pool: ConnectionPool,
    tf: str,
) -> None:
    add(pool, "sec", "official")
    found = get(api, trader, f"/news/marks?tf={tf}")
    wanted = {"Invented official"} | (set() if tf in ("4h", "1d") else {"Invented feed-item"})
    assert set(titles(found["marks"])) == wanted
    # The Tree row is older than both, and does not say from when the marks are complete.
    assert datetime.fromisoformat(found["since"]) == NOW


def test_no_topic_alert(store: PostgresNewsStore) -> None:
    alerts = MemoryAlertStore()
    alerts.link(TRADER_ID)
    alerts.settings[TRADER_ID] = {"alerts": {"news_etf": True}}
    assert NewsAlertJob(alerts, store, web_url=WEB, clock=lambda: NOW + MINUTE).run() == 1
    [row] = alerts.rows
    assert "Invented feed-item" in row.draft.message


def test_not_in_the_daily_brief(store: PostgresNewsStore) -> None:
    found = brief_news(store, NOW - timedelta(hours=1), NOW + MINUTE)
    assert [m.headline.latest.title for m in found] == ["Invented feed-item"]


def test_not_in_the_export(store: PostgresNewsStore, tmp_path: Path) -> None:
    out = tmp_path / "news.parquet"
    deps = NewsCliDeps(lambda: store, all_fixtures().transport, Clock())
    assert main(["news", "export", "--out", str(out)], news_deps=lambda: deps) == 0
    assert pl.read_parquet(out)["source"].to_list() == ["coindesk"]


def test_relabel_leaves_tree_rows(
    store: PostgresNewsStore, capsys: pytest.CaptureFixture[str]
) -> None:
    deps = NewsCliDeps(lambda: store, all_fixtures().transport, Clock())
    assert main(["news", "relabel"], news_deps=lambda: deps) == 0
    assert "1 headline versions with new labels" in capsys.readouterr().out
    [tree] = store.rows(None, None, sources=[NewsSource.TREE])
    assert tree.topic is NewsTopic.ETF


@pytest.fixture
def newer(pool: ConnectionPool) -> Iterator[None]:
    """The database of a newer version: it has a source that this code has no name for."""
    checks = {"news_source": "news_source_known", "news_headline": "news_headline_source_known"}
    with pool.connection() as conn:
        kept = {}
        for table, name in checks.items():
            row = conn.execute(
                "select pg_get_constraintdef(oid) from pg_constraint "
                "where conrelid = %s::regclass and conname = %s",
                [table, name],
            ).fetchone()
            assert row is not None
            kept[table] = row[0]
            conn.execute(f"alter table {table} drop constraint {name}")
    try:
        yield
    finally:
        with pool.connection() as conn:
            for table, name in checks.items():
                conn.execute(f"delete from {table} where source = 'later'")  # noqa: S608
                conn.execute(f"alter table {table} add constraint {name} {kept[table]}")


def test_an_unknown_source_is_left_out(
    newer: None,
    api: TestClient,
    trader: Headers,
    store: PostgresNewsStore,
    pool: ConnectionPool,
) -> None:
    add(pool, "later", "later-item")
    with pool.connection() as conn:
        conn.execute(
            "insert into news_source (source, tried_at, read_at, next_try_at) "
            "values ('later', %s, %s, %s)",
            [NOW, NOW, NOW],
        )
    assert titles(get(api, trader, "/news")["headlines"]) == ["Invented feed-item"]
    assert titles(get(api, trader, "/news/marks?tf=1h")["marks"]) == ["Invented feed-item"]
    assert store.states() == {}
    assert set(store.newest()) == {NewsSource.COINDESK}
    assert [r.source for r in store.rows(None, None)] == [NewsSource.COINDESK]
    changed = store.relabel(lambda _source, _title: Labels((), NewsTopic.OTHER), dry_run=False)
    assert {old.source for old, _ in changed} == {NewsSource.COINDESK, NewsSource.TREE}


def test_the_start_of_the_connection_is_stored_without_items(pool: ConnectionPool) -> None:
    """The writer keeps it where a feed keeps its ETag; a failure leaves it there."""
    store = PostgresNewsStore(pool)
    inbox, clock = Inbox(), Clock()
    writer = Writer(inbox, store, clock=clock)
    inbox.heard = NOW
    writer.tick()
    inbox.heard = clock.forward(minutes=1)
    writer.tick()
    state = store.states()[NewsSource.TREE]
    assert (connected_since(state), state.read_at, state.error) == (NOW, NOW + MINUTE, None)
    store.save_failure(
        NewsSource.TREE,
        ContextSourceError.UNREACHABLE,
        "tree: closed",
        at=clock(),
        next_try_at=clock(),
    )
    assert connected_since(store.states()[NewsSource.TREE]) == NOW


def test_the_links_of_the_articles(pool: ConnectionPool) -> None:
    store = PostgresNewsStore(pool)
    item = parse.read(article("Invented bitcoin", "https://news.example.com/a"))
    assert isinstance(item, parse.Parsed)
    store.save_pushed([pushed(item, received_at=NOW, seen_after=None, live=False)])
    assert store.article_links(NOW) == ["https://news.example.com/a"]
    assert store.article_links(NOW + MINUTE) == []


def test_an_item_is_named_after_the_site_of_its_link(
    api: TestClient, trader: Headers, pool: ConnectionPool
) -> None:
    add(pool, "tree", "article", link="https://www.coindesk.com/a")
    found = get(api, trader, "/news?source=tree")["headlines"]
    assert [h["name"] for h in found] == ["CoinDesk", "Tree News"]
    assert api.get("/news?source=tree").status_code == 401  # members only


def test_a_repeat_that_tree_marks_and_the_note_of_a_quote(pool: ConnectionPool) -> None:
    store = PostgresNewsStore(pool)

    def save(message: dict[str, Any]) -> None:
        item = parse.read(message)
        assert isinstance(item, parse.Parsed)
        store.save_pushed([pushed(item, received_at=NOW, seen_after=None, live=False)])

    save(article("Good morning", "https://news.example.com/a", ident="a"))
    for n in ("b", "c"):
        message = article(f"Bitcoin {n}", f"https://news.example.com/{n}", ident=n)
        save(message | {"repeatOf": "a"})
    save(article("Bitcoin d", "https://news.example.com/d", ident="d") | {"repeatOf": "b"})
    save(quoting("Bitcoin indeed", "invented words of someone else"))
    with pool.connection() as conn:
        found = conn.execute(
            "select title, held_back, summary from news_headline order by id"
        ).fetchall()
    assert [(title, held) for title, held, _ in found] == [
        ("Good morning", "words"),
        ("Bitcoin b", None),
        ("Bitcoin c", "repeat"),
        ("Bitcoin d", "repeat"),
        ("Bitcoin indeed", None),
    ]
    assert found[-1][2] == "Quotes a post by @invented_other"
    [shown] = [h for h in store.headlines(limit=9, sources=[NewsSource.TREE]) if h.first.author]
    assert (shown.latest.author, shown.latest.summary) == ("WuBlockchain", found[-1][2])


def test_the_code_runs_before_the_migration_of_the_switch(pool: ConnectionPool) -> None:
    """The migration is applied by hand, a few minutes after the code is deployed."""
    migration = (
        Path(__file__).parents[2] / "supabase/migrations/20261227000700_tree_switched_off.sql"
    )
    store = PostgresNewsStore(pool)
    applied = False
    with pool.connection() as conn:
        conn.execute(
            "alter table news_source drop constraint news_source_read_or_failed, "
            "drop column switched_off, "
            "add constraint news_source_read_or_failed "
            "check (read_at is not null or error is not null)"
        )
    try:
        with pytest.raises(errors.UndefinedColumn):
            store.switch_tree(off=True, at=NOW)
        store.forget()
        assert store.states() == {}
        store.save_read(
            NewsSource.TREE, [], received_at=NOW, etag=None, last_modified=None, next_try_at=NOW
        )
        # More than psycopg's threshold, so that the statement is prepared on the connection. After
        # the failure above: a rollback makes psycopg forget what it prepared.
        for _ in range(8):
            assert store.states()[NewsSource.TREE].switched_off is False
        # Applied by another connection; the warm one goes on reading.
        assert URL is not None
        with connect(URL) as other:
            other.execute(migration.read_bytes())
        applied = True
        assert store.states()[NewsSource.TREE].switched_off is False
        store.switch_tree(off=True, at=NOW)
        assert store.states()[NewsSource.TREE].switched_off is True
    finally:
        if not applied:
            with pool.connection() as conn:
                conn.execute(migration.read_bytes())
