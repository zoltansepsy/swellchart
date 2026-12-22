"""GET /scenarios and GET /scenarios/{id}."""

from __future__ import annotations

from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.data.store import get_market_reader
from swellchart.gaps.read_store import get_gap_reader
from swellchart.waves.store import MemoryScenarioStore, get_scenario_store
from tests.conftest import Headers
from tests.data_fakes import BINANCE, MemoryCandleStore
from tests.gap_read_fakes import MemoryGapReader
from tests.test_waves_lifecycle import IMPULSE, Harness
from tests.wave_fakes import ALL_FAMILIES


@pytest.fixture
def harness(client: TestClient) -> Harness:
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_market_reader] = lambda: MemoryCandleStore()
    h = Harness()
    store: MemoryScenarioStore = h.store
    app.dependency_overrides[get_gap_reader] = lambda: MemoryGapReader()
    app.dependency_overrides[get_scenario_store] = lambda: store
    return h


def get(
    client: TestClient, headers: Headers, path: str = "/scenarios", **params: object
) -> tuple[int, dict[str, Any]]:
    if path == "/scenarios":
        params.setdefault("instrument", BINANCE.key)
    response = client.get(path, params=cast(dict[str, str], params), headers=headers)
    return response.status_code, response.json()


def test_it_needs_sign_in(client: TestClient, harness: Harness) -> None:
    assert client.get("/scenarios?instrument=x").status_code == 401
    assert client.get("/scenarios/x").status_code == 401


def test_bad_requests(client: TestClient, harness: Harness, trader: Headers) -> None:
    assert get(client, trader, instrument="NOPE@x-spot")[0] == 404
    assert get(client, trader, tf="1m")[0] == 422
    assert get(client, trader, status="nonsense")[0] == 422
    assert get(client, trader, limit=0)[0] == 422
    assert get(client, trader, "/scenarios/NOPE-1")[0] == 404


def test_the_current_set_is_ranked(client: TestClient, harness: Harness, trader: Headers) -> None:
    harness.run(IMPULSE)
    code, body = get(client, trader, tf="4h")
    assert code == 200
    assert body["instrument"] == BINANCE.key
    scenarios = body["scenarios"]
    assert scenarios
    assert [s["rank"] for s in scenarios] == list(range(1, len(scenarios) + 1))
    assert all(s["status"] for s in scenarios)


def test_the_status_filter_lists_the_latest_snapshots(
    client: TestClient, harness: Harness, trader: Headers
) -> None:
    harness.run(IMPULSE)
    wanted = get(client, trader, tf="4h")[1]["scenarios"][0]["status"]
    code, body = get(client, trader, tf="4h", status=wanted)
    assert code == 200
    assert body["scenarios"]
    assert all(s["status"] == wanted for s in body["scenarios"])
    assert get(client, trader, tf="4h", status="invalidated")[1]["scenarios"] == []


def test_a_scenario_with_its_history_and_events(
    client: TestClient, harness: Harness, trader: Headers
) -> None:
    harness.run(IMPULSE)
    top = get(client, trader, tf="4h")[1]["scenarios"][0]
    code, body = get(client, trader, f"/scenarios/{top['scenario_id']}")
    assert code == 200
    assert body["scenario"]["scenario_id"] == top["scenario_id"]
    assert [h["scenario_id"] for h in body["history"]] == [top["scenario_id"]]
    assert body["history_has_more"] is False
    assert body["events"][0]["type"] == "created"
    code, body = get(client, trader, f"/scenarios/{top['scenario_id']}", history_limit=0)
    assert code == 422


def test_a_scenario_that_left_the_set_is_not_current_and_has_no_rank(
    client: TestClient, harness: Harness, trader: Headers
) -> None:
    harness.run(IMPULSE)
    before = {s["scenario_id"] for s in get(client, trader, tf="4h")[1]["scenarios"]}
    assert all(s["current"] is True for s in get(client, trader, tf="4h")[1]["scenarios"])
    harness.settings = ALL_FAMILIES.model_copy(update={"stored_per_timeframe": 2})
    harness.run(IMPULSE)
    stored = get(client, trader, tf="4h")[1]["scenarios"]
    assert len(stored) == 2
    assert all(s["current"] is True and s["rank"] is not None for s in stored)
    gone = before - {s["scenario_id"] for s in stored}
    assert gone
    for sid in gone:
        code, body = get(client, trader, f"/scenarios/{sid}")
        assert code == 200
        assert body["scenario"]["current"] is False
        assert body["scenario"]["rank"] is None
        assert body["scenario"]["status"] not in ("invalidated", "superseded")
        assert body["scenario"]["left_as_of"] is not None
        # Each history row keeps the rank it had when written.
        assert all(h["current"] is True and h["rank"] is not None for h in body["history"])
        assert all(h["left_as_of"] is None for h in body["history"])
    # The non-terminal status lists only hold the stored set.
    for status in ("active", "candidate", "target_hit", "completed"):
        listed = get(client, trader, tf="4h", status=status)[1]["scenarios"]
        assert all(s["current"] is True for s in listed)
        assert gone.isdisjoint(s["scenario_id"] for s in listed)
