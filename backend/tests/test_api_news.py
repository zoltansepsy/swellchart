"""GET /news."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.api.gaps import get_now
from swellchart.domain import ContextSourceError, NewsSource
from swellchart.news.clean import clean_item
from swellchart.news.feeds import parse_feed
from swellchart.news.store import MemoryNewsStore, get_news_store
from tests.conftest import Headers
from tests.news_fakes import NOW, feed_bytes, item, spec
from tests.test_news_store import AGAIN, CD, DF, TELLING, save

HOUR = timedelta(hours=1)


@pytest.fixture
def store(client: TestClient) -> MemoryNewsStore:
    found = MemoryNewsStore()
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_news_store] = lambda: found
    app.dependency_overrides[get_now] = lambda: NOW + 2 * HOUR
    return found


def get(client: TestClient, headers: Headers, query: str = "") -> dict[str, Any]:
    response = client.get(f"/news{query}", headers=headers)
    assert response.status_code == 200, response.text
    return cast("dict[str, Any]", response.json())


def test_sign_in_is_needed(client: TestClient, store: MemoryNewsStore) -> None:
    assert client.get("/news").status_code == 401


def test_nothing_stored(client: TestClient, store: MemoryNewsStore, trader: Headers) -> None:
    found = get(client, trader)
    assert (found["stories"], found["next"]) == ([], None)
    assert [s["source"] for s in found["sources"]] == [s.value for s in NewsSource]
    assert {s["trouble"] for s in found["sources"]} == {"never_read"}


def test_a_grouped_and_edited_story(
    client: TestClient, store: MemoryNewsStore, trader: Headers
) -> None:
    for source in (CD, DF):  # so that the next reads are live
        save(store, source, item("z", "Nothing to see here"), after=-HOUR)
    save(store, CD, item("a", "Old words about bitcoin trading at Alphabank"))
    save(store, CD, item("a", TELLING), after=HOUR)
    save(store, DF, item("b", AGAIN, link="https://thedefiant.io/b"), after=2 * HOUR)
    found = get(client, trader)
    [story] = found["stories"]
    assert (story["live"], story["about"], story["topics"]) == (True, ["bitcoin"], ["other"])
    first, second = story["headlines"]
    assert (first["source"], first["name"], first["title"]) == ("coindesk", "CoinDesk", TELLING)
    assert first["received_at"] == "2026-12-25T12:00:00Z"
    assert (first["edited_at"], second["edited_at"]) == ("2026-12-25T13:00:00Z", None)
    assert first["earlier"] == [
        {
            "title": "Old words about bitcoin trading at Alphabank",
            "received_at": "2026-12-25T12:00:00Z",
        }
    ]
    assert (second["name"], second["earlier"]) == ("The Defiant", [])
    assert found["as_of"] == "2026-12-25T14:00:00Z"


def test_sources_and_their_trouble(
    client: TestClient, store: MemoryNewsStore, trader: Headers
) -> None:
    save(store, CD, item("a"), after=2 * HOUR)
    store.save_failure(
        NewsSource.SEC,
        ContextSourceError.REFUSED,
        "HTTP 403",
        at=NOW,
        next_try_at=NOW + HOUR,
    )
    sources = {s["source"]: s for s in get(client, trader)["sources"]}
    assert sources["coindesk"]["trouble"] is None
    assert sources["coindesk"]["newest_at"] == "2026-12-25T12:00:00Z"
    assert (sources["sec"]["trouble"], sources["sec"]["error"]) == ("never_read", "refused")


def test_filters_and_paging(client: TestClient, store: MemoryNewsStore, trader: Headers) -> None:
    for n in range(3):
        save(store, CD, item(str(n), f"Bitcoin story {n}"), after=n * HOUR)
    save(store, DF, item("e", "Ether ETF inflows rise"), after=3 * HOUR)
    assert len(get(client, trader, "?topic=etf")["stories"]) == 1
    assert len(get(client, trader, "?topic=etf&topic=other")["stories"]) == 4
    assert len(get(client, trader, "?source=coindesk")["stories"]) == 3
    seen: list[int] = []
    cursor = ""
    for _ in range(4):
        page = get(client, trader, f"?limit=2{cursor}")
        seen += [s["id"] for s in page["stories"]]
        if page["next"] is None:
            break
        cursor = f"&before={page['next']}"
    # The Defiant's first read lists its story at the published time, level with the oldest one.
    assert seen == [3, 2, 4, 1]


@pytest.mark.parametrize(
    "query",
    [
        "?before=nonsense",
        "?before=2026-12-25T12:00:00~1",
        "?before=2026-12-25T12:00:00Z~x",
        f"?before=2026-12-25T12:00:00Z~{'9' * 30}",
        "?before=2026-12-25T12:00:00Z~-1",
        "?topic=gossip",
        "?source=nobody",
        "?limit=0",
        "?limit=101",
    ],
)
def test_bad_queries(
    client: TestClient, store: MemoryNewsStore, trader: Headers, query: str
) -> None:
    assert client.get(f"/news{query}", headers=trader).status_code == 422


def test_the_hostile_feed_comes_out_clean(
    client: TestClient, store: MemoryNewsStore, trader: Headers
) -> None:
    source = spec(CD)
    items = [
        c for r in parse_feed(feed_bytes("hostile")) if (c := clean_item(r, source)) is not None
    ]
    save(store, CD, *items)
    found = get(client, trader)
    assert found["stories"]
    for story in found["stories"]:
        for headline in story["headlines"]:
            assert headline["link"].startswith("https://coindesk.com/") or headline[
                "link"
            ].startswith("https://www.coindesk.com/")
            assert "<" not in headline["title"]
            assert len(headline["title"]) <= 300
