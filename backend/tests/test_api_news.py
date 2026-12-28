"""GET /news."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.api.gaps import get_now
from swellchart.domain import ContextSourceError, NewsKind, NewsSource
from swellchart.news.clean import clean_item
from swellchart.news.feeds import parse_feed
from swellchart.news.model import PushedItem, SourceState
from swellchart.news.sources import FEEDS
from swellchart.news.store import MemoryNewsStore, get_news_store
from tests.conftest import Headers
from tests.news_fakes import NOW, feed_bytes, item, spec
from tests.test_news_store import CD, DF, SEC, pushed, save

MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)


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
    assert (found["headlines"], found["next"]) == ([], None)
    assert [s["source"] for s in found["sources"]] == [s.value for s in FEEDS]
    assert {s["trouble"] for s in found["sources"]} == {"never_read"}


def test_an_edited_headline(client: TestClient, store: MemoryNewsStore, trader: Headers) -> None:
    save(store, CD, item("z", "Nothing to see here"), after=-5 * MINUTE)  # so the next is live
    save(store, CD, item("a", "Old words about bitcoin"))
    save(store, CD, item("a", "Alphabank rolls out bitcoin trading"), after=HOUR)
    [found] = get(client, trader)["headlines"]
    assert found == {
        "id": 2,
        "source": "coindesk",
        "name": "CoinDesk",
        "title": "Alphabank rolls out bitcoin trading",
        "summary": None,
        "link": "https://coindesk.com/a",
        "published_at": "2026-12-25T12:00:00Z",
        "about": ["bitcoin"],
        "topic": "other",
        "received_at": "2026-12-25T12:00:00Z",
        "listed_at": "2026-12-25T12:00:00Z",
        "live": True,
        "edited_at": "2026-12-25T13:00:00Z",
        "versions": 2,
        "kind": "article",
        "handle": None,
        "official": False,
    }
    assert get(client, trader)["as_of"] == "2026-12-25T14:00:00Z"


def test_an_edit_does_not_move_the_published_time(
    client: TestClient, store: MemoryNewsStore, trader: Headers
) -> None:
    before = NOW - 3 * HOUR
    save(store, CD, item("a", "Old words about bitcoin", published=before))
    # A feed that moves its time with an edit (a status page does).
    moved = item("a", "New words about bitcoin", published=NOW + 4 * MINUTE)
    save(store, CD, moved, after=5 * MINUTE)
    [found] = get(client, trader)["headlines"]
    assert (found["title"], found["versions"]) == ("New words about bitcoin", 2)
    assert (found["published_at"], found["listed_at"]) == (("2026-12-25T09:00:00Z",) * 2)
    assert found["received_at"] == "2026-12-25T12:00:00Z"
    assert found["edited_at"] == "2026-12-25T12:05:00Z"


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
        save(
            store, CD, item(str(n), f"Bitcoin story {n}", published=NOW + n * HOUR), after=n * HOUR
        )
    save(store, DF, item("e", "Ether ETF inflows rise"), after=3 * HOUR)
    assert len(get(client, trader, "?topic=etf")["headlines"]) == 1
    assert len(get(client, trader, "?topic=etf&topic=other")["headlines"]) == 4
    assert len(get(client, trader, "?source=coindesk")["headlines"]) == 3
    seen: list[int] = []
    cursor = ""
    for _ in range(4):
        page = get(client, trader, f"?limit=2{cursor}")
        seen += [h["id"] for h in page["headlines"]]
        if page["next"] is None:
            break
        cursor = f"&before={page['next']}"
    # The Defiant's first read lists its headline at the published time, level with the oldest one.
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
    source = spec(NewsSource.COINDESK)
    items = [
        c for r in parse_feed(feed_bytes("hostile")) if (c := clean_item(r, source)) is not None
    ]
    save(store, CD, *items)
    found = get(client, trader)
    assert found["headlines"]
    for headline in found["headlines"]:
        assert headline["link"].startswith(("https://coindesk.com/", "https://www.coindesk.com/"))
        assert "<" not in headline["title"]
        assert len(headline["title"]) <= 300


def test_marks_need_a_sign_in_and_a_timeframe(
    client: TestClient, store: MemoryNewsStore, trader: Headers
) -> None:
    assert client.get("/news/marks?tf=1h").status_code == 401
    for query in ("", "?tf=1w", "?tf=1m"):
        assert client.get(f"/news/marks{query}", headers=trader).status_code == 422


def test_marks_of_nothing(client: TestClient, store: MemoryNewsStore, trader: Headers) -> None:
    found = client.get("/news/marks?tf=1h", headers=trader).json()
    assert found == {
        "as_of": "2026-12-25T14:00:00Z",
        "since": None,
        "official_only": False,
        "marks": [],
    }


def test_marks_by_timeframe(client: TestClient, store: MemoryNewsStore, trader: Headers) -> None:
    save(store, CD, item("z", "Nothing to see here"))
    save(store, SEC, item("y", "Nothing to see here"))
    later = NOW + 5 * MINUTE
    save(store, CD, item("a", "Ether ETF inflows rise", published=later), after=5 * MINUTE)
    save(store, SEC, item("b", "SEC Sues Example Crypto Firm", published=later), after=10 * MINUTE)

    def marks(tf: str) -> dict[str, Any]:
        response = client.get(f"/news/marks?tf={tf}", headers=trader)
        assert response.status_code == 200, response.text
        return cast("dict[str, Any]", response.json())

    for tf in ("15m", "1h"):
        found = marks(tf)
        assert [m["source"] for m in found["marks"]] == ["sec", "coindesk"]
        assert (found["official_only"], found["since"]) == (False, "2026-12-25T12:00:00Z")
    for tf in ("4h", "1d"):
        found = marks(tf)
        assert [m["source"] for m in found["marks"]] == ["sec"]
        assert found["official_only"] is True
    assert marks("1h")["marks"][1] == {
        "id": 3,
        "source": "coindesk",
        "name": "CoinDesk",
        "topic": "etf",
        "title": "Ether ETF inflows rise",
        "link": "https://coindesk.com/a",
        "at": "2026-12-25T12:05:00Z",
        "edited_at": None,
    }


def test_15m_marks_go_back_14_days(
    client: TestClient, store: MemoryNewsStore, trader: Headers
) -> None:
    save(store, CD, item("z", "Nothing to see here"))
    later = NOW + 5 * MINUTE
    save(store, CD, item("a", "Ether ETF inflows rise", published=later), after=5 * MINUTE)
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_now] = lambda: later + timedelta(days=14, seconds=1)
    short = client.get("/news/marks?tf=15m", headers=trader).json()
    assert (short["marks"], short["since"]) == ([], "2026-12-25T12:05:01Z")  # now less 14 days
    long = client.get("/news/marks?tf=1h", headers=trader).json()
    assert len(long["marks"]) == 1


def test_no_more_than_the_newest_marks(
    client: TestClient,
    store: MemoryNewsStore,
    trader: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("swellchart.api.news.MAX_MARKS", 2)
    save(store, CD, item("z", "Nothing to see here"))
    for n in range(1, 4):
        at = n * 5 * MINUTE
        save(store, CD, item(str(n), "Ether ETF inflows rise", published=NOW + at), after=at)
    found = client.get("/news/marks?tf=1h", headers=trader).json()
    assert [m["at"] for m in found["marks"]] == ["2026-12-25T12:15:00Z", "2026-12-25T12:10:00Z"]
    # Complete only from the oldest one that is given.
    assert found["since"] == "2026-12-25T12:10:00Z"


def test_marks_cut_in_the_middle_of_a_read_are_left_out(
    client: TestClient,
    store: MemoryNewsStore,
    trader: Headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("swellchart.api.news.MAX_MARKS", 2)
    save(store, CD, item("z", "Nothing to see here"))
    one, two = NOW + 5 * MINUTE, NOW + 10 * MINUTE
    save(
        store,
        CD,
        *[item(k, "Ether ETF inflows rise", published=one) for k in "ab"],
        after=5 * MINUTE,
    )
    save(store, CD, item("c", "Ether ETF inflows rise", published=two), after=10 * MINUTE)
    found = client.get("/news/marks?tf=1h", headers=trader).json()
    assert [m["at"] for m in found["marks"]] == ["2026-12-25T12:10:00Z"]
    assert found["since"] == "2026-12-25T12:10:00Z"


def test_an_item_edited_into_a_hack_is_marked_at_the_edit(
    client: TestClient, store: MemoryNewsStore, trader: Headers
) -> None:
    save(store, CD, item("z", "Nothing to see here"))
    save(
        store, CD, item("a", "Bitcoin does something", published=NOW + 4 * MINUTE), after=5 * MINUTE
    )
    month = timedelta(days=20)
    save(store, CD, item("z", "Nothing to see here"), after=month)  # read again: no longer a gap
    save(store, CD, item("a", "Bitcoin exchange hack reported"), after=month + 5 * MINUTE)
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_now] = lambda: NOW + month + HOUR
    for tf in ("15m", "1h"):
        [mark] = client.get(f"/news/marks?tf={tf}", headers=trader).json()["marks"]
        assert (mark["at"], mark["topic"]) == ("2027-01-14T12:05:00Z", "hack_outage")
        assert mark["edited_at"] is None
    save(store, CD, item("a", "Bitcoin does nothing after all"), after=month + 10 * MINUTE)
    [mark] = client.get("/news/marks?tf=1h", headers=trader).json()["marks"]
    assert (mark["at"], mark["topic"]) == ("2027-01-14T12:05:00Z", "hack_outage")
    assert (mark["title"], mark["edited_at"]) == (
        "Bitcoin does nothing after all",
        "2027-01-14T12:10:00Z",
    )


def test_official_marks_are_complete_from_the_first_official_read(
    client: TestClient, store: MemoryNewsStore, trader: Headers
) -> None:
    save(store, CD, item("z", "Nothing to see here"))
    save(store, SEC, item("y", "Nothing to see here"), after=HOUR)
    since = {
        tf: client.get(f"/news/marks?tf={tf}", headers=trader).json()["since"]
        for tf in ("1h", "1d")
    }
    assert since == {"1h": "2026-12-25T12:00:00Z", "1d": "2026-12-25T13:00:00Z"}


def test_the_kind_of_what_the_feeds_hold(
    client: TestClient, store: MemoryNewsStore, trader: Headers
) -> None:
    for source in FEEDS:
        save(store, source, item(source.value, f"Bitcoin from {source.value}"))
    found = get(client, trader)["headlines"]
    assert {h["source"]: h["kind"] for h in found} == {
        "coindesk": "article",
        "defiant": "article",
        "fed": "government",
        "bea": "government",
        "sec": "government",
        "cftc": "government",
        "coinbase_status": "notice",
    }
    assert {(h["handle"], h["official"]) for h in found} == {(None, False)}


def post(key: str, minute: int, *, author: str | None = "example", link: str | None = None,
         kind: NewsKind = NewsKind.POST) -> PushedItem:  # fmt: skip
    made = pushed(key, f"Bitcoin {key}", after=minute * MINUTE, author=author)
    return replace(made, kind=kind, link=link)


def shown(found: dict[str, Any]) -> list[str]:
    return [h["title"].removeprefix("Bitcoin ") for h in found["headlines"]]


def test_old_requests_hold_no_tree_item(
    client: TestClient, store: MemoryNewsStore, trader: Headers
) -> None:
    save(store, CD, item("feed", "Bitcoin feed"))
    store.save_pushed([post("p", 1), post("a", 2, kind=NewsKind.ARTICLE)])
    for query in ("", "?topic=other&topic=etf", "?source=coindesk", "?limit=100",
                  "?posts=all", "?posts=without", "?all_sources=false"):  # fmt: skip
        assert shown(get(client, trader, query)) == ["feed"], query
    # A feed has no posts.
    assert shown(get(client, trader, "?posts=only")) == []


def test_all_sources_and_the_posts_filter(
    client: TestClient, store: MemoryNewsStore, trader: Headers
) -> None:
    save(store, CD, item("feed", "Bitcoin feed"))
    store.save_pushed([post("p", 1), post("a", 2, kind=NewsKind.ARTICLE), post("q", 3)])
    assert shown(get(client, trader, "?all_sources=true")) == ["q", "a", "p", "feed"]
    assert shown(get(client, trader, "?all_sources=true&posts=only")) == ["q", "p"]
    assert shown(get(client, trader, "?all_sources=true&posts=without")) == ["a", "feed"]
    assert shown(get(client, trader, "?source=tree&posts=without")) == ["a"]
    # Named sources count, whatever `all_sources` says.
    assert shown(get(client, trader, "?all_sources=true&source=coindesk")) == ["feed"]
    assert shown(get(client, trader, "?all_sources=true&topic=etf")) == ["q", "a", "p"]
    first = get(client, trader, "?all_sources=true&posts=only&limit=1")
    assert (shown(first), first["continues_with_post"]) == (["q"], True)
    rest = get(client, trader, f"?all_sources=true&posts=only&limit=1&before={first['next']}")
    assert (shown(rest), rest["next"], rest["continues_with_post"]) == (["p"], None, False)
    first = get(client, trader, "?all_sources=true&limit=1")
    assert first["continues_with_post"] is False  # the article comes next
    assert get(client, trader, "?all_sources=true&limit=2")["continues_with_post"] is True


@pytest.mark.parametrize("query", ["?posts=none", "?all_sources=maybe"])
def test_bad_new_queries(
    client: TestClient, store: MemoryNewsStore, trader: Headers, query: str
) -> None:
    assert client.get(f"/news{query}", headers=trader).status_code == 422
    assert client.get("/news?all_sources=true").status_code == 401


def test_whose_post_it_is(client: TestClient, store: MemoryNewsStore, trader: Headers) -> None:
    store.save_pushed(
        [
            post("official", 1, author="secgov", link="https://x.com/SECGov/status/1"),
            post("www", 2, author="CFTC", link="https://www.x.com/CFTC/status/1"),
            post("elsewhere", 3, author="SECGov", link="https://truthsocial.com/@SECGov/1"),
            post("nowhere", 4, author="SECGov"),
            post("desk", 5, author="DeItaone", link="https://x.com/DeItaone/status/1"),
            post("article", 6, author="SECGov", kind=NewsKind.ARTICLE,
                 link="https://x.com/SECGov/status/2"),
        ]
    )  # fmt: skip
    found = get(client, trader, "?source=tree")["headlines"]
    assert [(h["kind"], h["handle"], h["official"]) for h in reversed(found)] == [
        ("post", "secgov", True),
        ("post", "CFTC", True),
        ("post", "SECGov", False),
        ("post", "SECGov", False),
        ("post", "DeItaone", False),
        ("article", None, False),
    ]


AT = NOW + 2 * HOUR  # what the list takes for now


def heard(ago: timedelta, began: timedelta, **over: Any) -> SourceState:
    state = SourceState(NewsSource.TREE, AT, AT - ago, AT, etag=(AT - began).isoformat())
    return replace(state, **over)


@pytest.mark.parametrize(
    ("state", "found", "since"),
    [
        (None, "never_connected", None),
        (SourceState(NewsSource.TREE, AT, None, AT, ContextSourceError.UNREACHABLE),
         "never_connected", None),
        (SourceState(NewsSource.TREE, AT, None, AT, ContextSourceError.REFUSED),
         "not_allowed", None),
        (heard(HOUR, 3 * HOUR, error=ContextSourceError.REFUSED),
         "not_allowed", "2026-12-25T13:00:00Z"),
        (heard(10 * MINUTE, HOUR), "lost", "2026-12-25T13:50:00Z"),
        (heard(timedelta(), HOUR), "connected", "2026-12-25T13:00:00Z"),
        # A time ahead of now: within the slack it counts, further ahead the clock was wrong.
        (heard(-4 * MINUTE, HOUR), "connected", "2026-12-25T13:00:00Z"),
        (heard(-HOUR, HOUR), "lost", None),
        (heard(timedelta(), -HOUR), "connected", None),
        (heard(timedelta(), 4 * HOUR), "silent", "2026-12-25T10:00:00Z"),
        (heard(timedelta(), HOUR, switched_off=True), "not_in_use", None),
        (SourceState(NewsSource.TREE, AT, None, AT, switched_off=True), "not_in_use", None),
    ],
)  # fmt: skip
def test_the_state_of_the_fast_source(
    client: TestClient,
    store: MemoryNewsStore,
    trader: Headers,
    state: SourceState | None,
    found: str,
    since: str | None,
) -> None:
    if state is not None:
        store.sources[NewsSource.TREE] = state
    answer = get(client, trader)
    assert answer["fast_news"] == {"state": found, "since": since}
    assert [s["source"] for s in answer["sources"]] == [s.value for s in FEEDS]
