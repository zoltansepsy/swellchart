"""`swellchart-data news`."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import polars as pl
import pytest

from swellchart.data_cli import main
from swellchart.domain import ContextSourceError, NewsSource
from swellchart.news.cli import NewsCliDeps
from swellchart.news.store import MemoryNewsStore, NewsStore
from tests.news_fakes import NOW, Clock, Site, all_fixtures, answer, item
from tests.test_news_store import CD, save

HOUR = timedelta(hours=1)


def run(argv: list[str], store: NewsStore | None = None, site: Site | None = None) -> int:
    def the_store() -> NewsStore:
        assert store is not None, "this command must not need a database"
        return store

    deps = NewsCliDeps(the_store, (site or all_fixtures()).client, Clock())
    return main(["news", *argv], news_deps=lambda: deps)


def test_check(capsys: pytest.CaptureFixture[str]) -> None:
    site = all_fixtures()
    assert run(["check", "--titles"], site=site) == 0
    out = capsys.readouterr().out
    assert "coindesk: 2 items, newest 2026-12-25 11:40Z" in out
    assert "[bitcoin | other] Live updates: Bitcoin slips back to $47,000" in out
    assert len(site.requests) == 7


def test_check_one_source_that_refuses(capsys: pytest.CaptureFixture[str]) -> None:
    site = Site()
    site.give(NewsSource.SEC, answer(403))
    assert run(["check", "sec"], site=site) == 1
    assert capsys.readouterr().out == "sec: FAILED: refused: HTTP 403\n"
    assert run(["check", "nobody"]) == 2


def test_status(capsys: pytest.CaptureFixture[str]) -> None:
    store = MemoryNewsStore()
    save(store, CD, item("a"))
    store.save_failure(
        NewsSource.SEC, ContextSourceError.REFUSED, "HTTP 403", at=NOW, next_try_at=NOW + HOUR
    )
    assert run(["status"], store) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == (
        "coindesk: last read 2026-12-25 12:00Z; newest headline 2026-12-25 12:00Z; ok; "
        "next try 2026-12-25 12:05Z"
    )
    sec = next(line for line in lines if line.startswith("sec:"))
    assert "never_read; refused: HTTP 403 (1 in a row); next try 2026-12-25 13:00Z" in sec
    assert len(lines) == 7


@pytest.mark.parametrize("ending", ["parquet", "csv"])
def test_export(tmp_path: Path, ending: str) -> None:
    store = MemoryNewsStore()
    save(store, CD, item("a", "Nothing to see here"), item("b", "Bitcoin and Ether move"))
    save(store, CD, item("b", "Bitcoin and Ether move again"), after=HOUR)
    out = tmp_path / f"news.{ending}"
    assert run(["export", "--out", str(out)], store) == 0
    frame = pl.read_parquet(out) if ending == "parquet" else pl.read_csv(out)
    assert frame.height == 3
    assert frame.columns[:4] == ["id", "source", "item_key", "version"]
    assert {"published_at", "received_at", "seen_after", "listed_at"} <= set(frame.columns)
    by_title = {r["title"]: r for r in frame.iter_rows(named=True)}
    assert by_title["Nothing to see here"]["about"] in ("", None)
    edited = by_title["Bitcoin and Ether move again"]
    assert (edited["about"], edited["version"]) == ("bitcoin|ether", 2)
    assert edited["story_id"] == by_title["Bitcoin and Ether move"]["story_id"]
    assert all(r["story_id"] for r in by_title.values())


def test_export_range_and_an_empty_one(tmp_path: Path) -> None:
    store = MemoryNewsStore()
    save(store, CD, item("a", "Bitcoin one"))
    save(store, CD, item("b", "Bitcoin two"), after=HOUR)
    out = tmp_path / "one.csv"
    argv = ["export", "--out", str(out), "--start", "2026-12-25T13:00", "--end", "2026-12-26"]
    assert run(argv, store) == 0
    assert pl.read_csv(out)["item_key"].to_list() == ["b"]
    empty = tmp_path / "empty.parquet"
    assert run(["export", "--out", str(empty), "--start", "2027-01-01"], store) == 0
    assert pl.read_parquet(empty).height == 0


def test_export_refuses(tmp_path: Path) -> None:
    taken = tmp_path / "taken.csv"
    taken.write_text("mine")
    assert run(["export", "--out", str(taken)], MemoryNewsStore()) == 2
    assert taken.read_text() == "mine"
    assert run(["export", "--out", str(tmp_path / "news.json")], MemoryNewsStore()) == 2
