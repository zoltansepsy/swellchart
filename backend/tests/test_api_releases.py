"""GET /releases."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.api.gaps import get_now
from swellchart.domain import ReleaseEvent
from swellchart.releases.model import Release
from swellchart.releases.store import MemoryReleaseStore, get_release_store
from tests.conftest import Headers, MemoryAnalysisSettingsStore

NOW = datetime(2026, 12, 21, 15, 0, tzinfo=UTC)
CPI, FED = ReleaseEvent.CPI, ReleaseEvent.FOMC_STATEMENT


@pytest.fixture
def releases(client: TestClient) -> Iterator[MemoryReleaseStore]:
    store = MemoryReleaseStore()
    app = client.app
    assert isinstance(app, FastAPI)
    app.dependency_overrides[get_release_store] = lambda: store
    app.dependency_overrides[get_now] = lambda: NOW
    yield store


def test_it_needs_sign_in(client: TestClient, releases: MemoryReleaseStore) -> None:
    assert client.get("/releases").status_code == 401


def test_an_empty_calendar(
    client: TestClient, releases: MemoryReleaseStore, trader: Headers
) -> None:
    body = client.get("/releases", headers=trader).json()
    assert body["releases"] == []
    assert body["as_of"] == "2026-12-21T15:00:00Z"
    assert (body["warn_before_minutes"], body["warn_after_minutes"]) == (120, 60)
    assert body["sources"] == [
        {"event": e.value, "read_at": None, "out_of_date": "never_read"} for e in ReleaseEvent
    ]


def test_the_releases_and_the_settings(
    client: TestClient,
    releases: MemoryReleaseStore,
    analysis_store: MemoryAnalysisSettingsStore,
    trader: Headers,
) -> None:
    too_old = Release(NOW - timedelta(days=401), CPI)
    past = Release(NOW - timedelta(days=30), CPI)
    coming = Release(NOW + timedelta(days=20), CPI)
    statement = Release(NOW + timedelta(days=10), FED)
    releases.save_read(CPI, [coming, too_old, past], NOW)
    releases.save_read(FED, [statement], NOW)
    analysis_store.overrides = {"context": {"warn_before_minutes": 30}}
    body = client.get("/releases", headers=trader).json()
    assert [(r["event"], r["ts"]) for r in body["releases"]] == [
        ("cpi", "2026-11-21T15:00:00Z"),
        ("fomc_statement", "2026-12-31T15:00:00Z"),
        ("cpi", "2027-01-10T15:00:00Z"),
    ]
    assert body["warn_before_minutes"] == 30
    assert [s["out_of_date"] for s in body["sources"]] == [None, None, "never_read"]
