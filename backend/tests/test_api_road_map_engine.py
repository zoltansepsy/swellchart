"""/road-maps/{id}/agreement and /zone-measure (#105)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.api.gaps import get_now
from swellchart.data.store import get_market_reader
from swellchart.domain import (
    Degree,
    Direction,
    GapKind,
    GapStatus,
    Pattern,
    PivotKind,
    Sensitivity,
    Timeframe,
)
from swellchart.gaps.read_store import get_gap_reader
from swellchart.roadmap.model import MinuteBar
from swellchart.roadmap.store import MemoryRoadMapStore, get_road_map_store
from swellchart.swings.model import Pivot
from swellchart.swings.store import MemoryPivotStore, get_pivot_store
from swellchart.waves.nest_store import MemoryNestReader, get_nest_reader
from swellchart.waves.position import Zone, zones_reached
from swellchart.waves.store import MemoryScenarioStore, get_scenario_store
from tests.conftest import ADMIN_ID, Headers, MemoryAnalysisSettingsStore
from tests.data_fakes import BINANCE, BYBIT, CME_BTC, CME_ES, MemoryCandleStore, minute_bars
from tests.gap_read_fakes import MemoryGapReader, gap_row
from tests.nest_fakes import seed_set, snap

NOW = datetime(2026, 12, 25, 12, 30, tzinfo=UTC)
AS_OF = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
KEY = BINANCE.key
# A zigzag down in wave C, hours after wave_fakes.T0.
FALL = [(0, 70_000), (240, 45_000), (480, 58_000), (720, 40_000)]


def zone(low: float, high: float) -> tuple[Zone, ...]:
    return (Zone(low, high, ("C = 1 × A",)),)


@pytest.fixture
def market() -> MemoryCandleStore:
    store = MemoryCandleStore()
    with store.session() as s:
        for instrument, price in ((BINANCE, 40_000.0), (BYBIT, 40_010.0), (CME_BTC, 40_400.0)):
            s.upsert(
                instrument.id,
                Timeframe.M1,
                minute_bars(NOW - timedelta(minutes=3), [(price,) * 4] * 3),
            )
    return store


@pytest.fixture
def maps(client: TestClient, market: MemoryCandleStore) -> MemoryRoadMapStore:
    store = MemoryRoadMapStore(
        {i.id: (i.key, i.tick_size) for i in (BINANCE, BYBIT, CME_ES, CME_BTC)}
    )
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_road_map_store] = lambda: store
    app.dependency_overrides[get_market_reader] = lambda: market
    app.dependency_overrides[get_now] = lambda: NOW
    return store


@pytest.fixture
def scenarios(client: TestClient) -> MemoryScenarioStore:
    store = MemoryScenarioStore()
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_scenario_store] = lambda: store
    app.dependency_overrides[get_nest_reader] = lambda: MemoryNestReader(store)
    return store


@pytest.fixture
def pivot_store(client: TestClient) -> MemoryPivotStore:
    store = MemoryPivotStore()
    cast(FastAPI, client.app).dependency_overrides[get_pivot_store] = lambda: store
    return store


@pytest.fixture
def gaps(client: TestClient) -> MemoryGapReader:
    reader = MemoryGapReader()
    cast(FastAPI, client.app).dependency_overrides[get_gap_reader] = lambda: reader
    return reader


@pytest.fixture
def world(
    maps: MemoryRoadMapStore,
    scenarios: MemoryScenarioStore,
    pivot_store: MemoryPivotStore,
    gaps: MemoryGapReader,
) -> None:
    seed_set(
        scenarios,
        Timeframe.D1,
        [
            snap(
                "c1",
                Timeframe.D1,
                Degree.INTERMEDIATE,
                [(0, 20_000), (240, 45_000), (480, 30_000), (720, 50_000)],
                confidence=0.5,
            ),
            snap(
                "c2",
                Timeframe.D1,
                Degree.INTERMEDIATE,
                FALL,
                pattern=Pattern.ZIGZAG,
                direction=Direction.DOWN,
                rank=2,
                confidence=0.3,
                targets=zone(32_000, 32_500),
            ),
        ],
        AS_OF - timedelta(hours=12),
    )


def make(
    client: TestClient,
    headers: Headers,
    instrument: str = KEY,
    zone: tuple[float, float] = (31_000, 33_000),
) -> int:
    body = {
        "name": "Crash",
        "instrument": instrument,
        "stages": [{"direction": "down", "low": zone[0], "high": zone[1]}],
    }
    response = client.post(f"/road-maps?key={uuid4()}", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return cast(int, response.json()["id"])


def agreement(client: TestClient, headers: Headers, road_map_id: int) -> dict[str, Any]:
    response = client.get(f"/road-maps/{road_map_id}/agreement", headers=headers)
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def timeframe(answer: dict[str, Any], tf: str) -> dict[str, Any]:
    return cast(dict[str, Any], next(t for t in answer["timeframes"] if t["timeframe"] == tf))


def test_the_counts_of_each_timeframe_against_the_active_stage(
    client: TestClient, admin: Headers, world: None
) -> None:
    got = agreement(client, admin, make(client, admin))

    assert got["stage"] == {"number": 1, "direction": "down", "low": 31_000.0, "high": 33_000.0}
    assert got["counts_instrument"] == KEY
    assert got["price"]["price"] == 40_000.0
    d1 = timeframe(got, "1d")
    assert d1["counts"] == 2
    [agreeing] = d1["agreeing"]
    assert agreeing["scenario_id"] == "c2"
    assert agreeing["target"] == {
        "low": 32_000.0,
        "high": 32_500.0,
        "basis": ["(C) = 1 × (A)"],
        "log_scale": False,
    }
    assert d1["agreeing_likelihood"] == pytest.approx(0.3)
    assert d1["leading"]["scenario_id"] == "c1"
    assert d1["leading"]["verdict"] == "disagrees"
    assert d1["stale"] is False


def test_a_timeframe_without_counts_is_listed_and_empty(
    client: TestClient, admin: Headers, world: None
) -> None:
    got = agreement(client, admin, make(client, admin))

    w1 = timeframe(got, "1w")
    assert (w1["counts"], w1["agreeing"], w1["leading"], w1["as_of"]) == (0, [], None, None)
    assert [t["timeframe"] for t in got["timeframes"]] == ["1w", "1d", "4h", "1h", "15m"]


def test_old_analysis_is_marked_with_its_time(
    client: TestClient, admin: Headers, maps: MemoryRoadMapStore, scenarios: MemoryScenarioStore
) -> None:
    then = NOW - timedelta(days=5)
    seed_set(scenarios, Timeframe.D1, [snap("c1", Timeframe.D1, Degree.MINOR, FALL)], then)

    d1 = timeframe(agreement(client, admin, make(client, admin)), "1d")

    assert d1["stale"] is True
    assert d1["as_of"].startswith("2026-12-20T12:30:00")


def test_the_plan_instrument_is_read_through_the_wave_series(
    client: TestClient, admin: Headers, world: None
) -> None:
    got = agreement(client, admin, make(client, admin, BYBIT.key))

    assert (got["instrument"], got["counts_instrument"]) == (BYBIT.key, KEY)
    assert got["price"]["price"] == 40_000.0  # the counts' own series
    assert timeframe(got, "1d")["counts"] == 2


def test_an_instrument_that_is_not_analysed(
    client: TestClient, admin: Headers, world: None
) -> None:
    got = agreement(client, admin, make(client, admin, CME_ES.key))

    assert got["counts_instrument"] is None
    assert got["timeframes"] == []
    assert got["stage"] is not None


def test_a_cancelled_map_compares_nothing(
    client: TestClient, admin: Headers, maps: MemoryRoadMapStore, world: None
) -> None:
    body = {
        "name": "Crash",
        "instrument": KEY,
        "stages": [{"direction": "down", "low": 31_000, "high": 33_000, "cancel_above": 45_000}],
    }
    made = client.post(f"/road-maps?key={uuid4()}", json=body, headers=admin).json()
    minute = NOW + timedelta(minutes=1)
    maps.advance(ADMIN_ID, made["id"], [MinuteBar(minute, 46_000, 46_000, 46_000)], minute)

    got = agreement(client, admin, made["id"])

    assert (got["status"], got["stage"], got["timeframes"]) == ("cancelled", None, [])


def test_a_finished_map_compares_nothing(client: TestClient, admin: Headers, world: None) -> None:
    done = make(client, admin)
    client.put(f"/road-maps/{done}/stage", json={"stage": 2}, headers=admin)
    got = agreement(client, admin, done)
    assert (got["status"], got["stage"], got["timeframes"]) == ("done", None, [])


def test_another_members_road_map_is_not_found(
    client: TestClient, admin: Headers, trader: Headers, world: None
) -> None:
    mine = make(client, admin)

    assert client.get(f"/road-maps/{mine}/agreement", headers=trader).status_code == 404
    assert client.get(f"/road-maps/{mine}/agreement").status_code == 401
    assert client.get("/road-maps/999/agreement", headers=admin).status_code == 404


def measure(client: TestClient, headers: Headers, **query: Any) -> dict[str, Any]:
    response = client.get("/zone-measure", params=query, headers=headers)
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def seed_pivots(store: MemoryPivotStore) -> None:
    low, high = datetime(2022, 11, 21, tzinfo=UTC), datetime(2025, 10, 6, tzinfo=UTC)
    later = datetime(2026, 1, 1, tzinfo=UTC)
    store.pivots[(BINANCE.id, Timeframe.W1, Sensitivity.COARSE)] = {
        low: Pivot(low, 15_000.0, PivotKind.LOW, low),
        high: Pivot(high, 126_000.0, PivotKind.HIGH, high),
        # Not confirmed yet: never measured.
        later: Pivot(later, 40_000.0, PivotKind.LOW, None),
    }


def test_targets_gaps_and_retracements_inside_the_zone(
    client: TestClient,
    admin: Headers,
    world: None,
    pivot_store: MemoryPivotStore,
    gaps: MemoryGapReader,
) -> None:
    seed_pivots(pivot_store)
    gaps.rows = [
        gap_row(1, fill_target=32_800.0, zone_low=32_800, zone_high=33_000),
        gap_row(2, fill_target=32_900.0, status=GapStatus.FILLED),
        gap_row(3, fill_target=32_950.0, tracked=False),
        gap_row(4, fill_target=32_960.0, hidden=True),
        gap_row(5, kind=GapKind.FVG, fill_target=32_970.0),
    ]

    got = measure(client, admin, instrument=KEY, low=31_000, high=33_000)

    by_source = {f["source"]: f for f in got["inside"]}
    assert set(by_source) == {"target", "gap"}
    assert [f["source"] for f in got["inside"]].count("gap") == 1  # not the untracked one
    assert by_source["target"]["text"] == "(C) = 1 × (A) (1d count 2, zigzag down)"
    # 40,400 on CME against 40,000 spot: a basis of 400.
    assert by_source["gap"]["low"] == 32_400.0
    assert by_source["gap"]["text"] == (
        "open CME gap of 14 Dec 2026, at 32,800 on CME, as a spot price (approximate)"
    )
    assert got["above"]["source"] == "retracement"
    assert got["above"]["distance_pct"] == pytest.approx(got["above"]["low"] / 33_000 - 1)
    assert got["notes"] == [
        "An open CME gap in this zone is left out: its fill state is not tracked yet"
    ]


def test_the_cme_instrument_keeps_its_own_gap_prices(
    client: TestClient, admin: Headers, world: None, gaps: MemoryGapReader
) -> None:
    gaps.rows = [gap_row(1, fill_target=32_800.0)]

    got = measure(client, admin, instrument=CME_BTC.key, low=31_000, high=33_000)

    [gap] = got["inside"]
    assert (gap["low"], gap["text"]) == (32_800.0, "open CME gap of 14 Dec 2026")
    assert "No wave targets: this instrument is not analysed" in got["notes"]


def test_nothing_in_the_zone(client: TestClient, admin: Headers, world: None) -> None:
    got = measure(client, admin, instrument=KEY, low=1, high=2)

    assert got["inside"] == []
    assert got["below"] is None
    assert got["above"]["source"] == "target"
    assert got["notes"] == ["No weekly or daily swings are stored for this instrument"]


def test_old_counts_are_named_with_their_time(
    client: TestClient,
    admin: Headers,
    maps: MemoryRoadMapStore,
    scenarios: MemoryScenarioStore,
    pivot_store: MemoryPivotStore,
    gaps: MemoryGapReader,
) -> None:
    seed_set(
        scenarios,
        Timeframe.D1,
        [snap("c1", Timeframe.D1, Degree.MINOR, FALL)],
        NOW - timedelta(days=5),
    )

    got = measure(client, admin, instrument=KEY, low=1)

    assert [s["timeframe"] for s in got["stale"]] == ["1d"]


@pytest.mark.parametrize(
    ("query", "status"),
    [
        ({"instrument": KEY}, 422),
        ({"instrument": KEY, "low": 2, "high": 1}, 422),
        ({"instrument": KEY, "low": "nan"}, 422),
        ({"instrument": KEY, "low": 0}, 422),
        ({"instrument": "NOPE", "low": 1}, 404),
    ],
)
def test_zone_measure_refuses_what_it_cannot_read(
    client: TestClient, admin: Headers, world: None, query: dict[str, Any], status: int
) -> None:
    assert client.get("/zone-measure", params=query, headers=admin).status_code == status


def test_zone_measure_needs_sign_in(client: TestClient, world: None) -> None:
    assert client.get("/zone-measure", params={"instrument": KEY, "low": 1}).status_code == 401


def test_an_untracked_gap_outside_the_zone_needs_no_note(
    client: TestClient, admin: Headers, world: None, gaps: MemoryGapReader
) -> None:
    gaps.rows = [gap_row(1, fill_target=50_000.0, tracked=False)]

    got = measure(client, admin, instrument=CME_BTC.key, low=31_000, high=33_000)

    assert got["notes"] == [
        "No wave targets: this instrument is not analysed",
        "No weekly or daily swings are stored for this instrument",
    ]


def test_a_reached_target_holding_the_price_is_measured_and_agrees(
    client: TestClient,
    admin: Headers,
    market: MemoryCandleStore,
    maps: MemoryRoadMapStore,
    scenarios: MemoryScenarioStore,
    pivot_store: MemoryPivotStore,
    gaps: MemoryGapReader,
) -> None:
    targets = zone(39_900, 40_100)  # the price is 40,000
    count = snap(
        "c1",
        Timeframe.D1,
        Degree.MINOR,
        FALL,
        pattern=Pattern.ZIGZAG,
        direction=Direction.DOWN,
        targets=targets,
    )
    hit = zones_reached(targets, 40_000, up=False)
    assert hit == 1
    seed_set(scenarios, Timeframe.D1, [replace(count, targets_hit=hit)], AS_OF)

    measured = measure(client, admin, instrument=KEY, low=39_000, high=41_000)
    road_map_id = make(client, admin, zone=(39_000, 41_000))

    assert [f["source"] for f in measured["inside"]] == ["target"]
    assert timeframe(agreement(client, admin, road_map_id), "1d")["agreeing"][0]["target"]


@pytest.mark.parametrize(("key", "stale"), [(CME_BTC.key, False), (KEY, True)])
def test_a_closed_market_does_not_age_its_counts(
    client: TestClient,
    admin: Headers,
    market: MemoryCandleStore,
    maps: MemoryRoadMapStore,
    scenarios: MemoryScenarioStore,
    analysis_store: MemoryAnalysisSettingsStore,
    key: str,
    stale: bool,
) -> None:
    instrument = next(i for i in (BINANCE, CME_BTC) if i.key == key)
    analysis_store.save_overrides({"waves": {"instruments": [key]}})
    road_map_id = make(client, admin, key)
    closed = NOW + timedelta(days=2)  # no bar since the last one
    cast(FastAPI, client.app).dependency_overrides[get_now] = lambda: closed
    count = snap("c1", Timeframe.H1, Degree.MINOR, FALL, instrument=instrument)
    seed_set(scenarios, Timeframe.H1, [count], AS_OF, instrument_id=instrument.id)

    h1 = timeframe(agreement(client, admin, road_map_id), "1h")

    assert h1["stale"] is stale
