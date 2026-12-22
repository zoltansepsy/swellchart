"""GET /analysis/summary with as_of (replay), focus and focus_tf."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.data.store import get_market_reader
from swellchart.domain import Degree, Timeframe
from swellchart.gaps.read_store import get_gap_reader
from swellchart.waves.as_of import MemoryAsOfReader, get_as_of_reader
from swellchart.waves.nest_store import MemoryNestReader, get_nest_reader
from swellchart.waves.store import MemoryScenarioStore, get_scenario_store
from tests.conftest import Headers
from tests.data_fakes import BINANCE, BYBIT, MemoryCandleStore, minute_bars
from tests.gap_read_fakes import MemoryGapReader
from tests.nest_fakes import seed_set, snap
from tests.wave_fakes import T0

D1, H4, H1 = Timeframe.D1, Timeframe.H4, Timeframe.H1
UP = [(0, 100), (240, 120), (480, 110), (720, 140)]  # wave 3 in progress: up
DOWN = [(0, 100), (240, 120), (480, 110), (720, 140), (760, 130)]  # wave 4 in progress: down
AS_OF = T0 + timedelta(days=60)
EARLY = AS_OF - timedelta(hours=2)  # the 1h set does not exist yet; 4h still has b1 on top


def iso(ts: datetime) -> str:
    return quote(ts.isoformat())


@pytest.fixture
def store(client: TestClient) -> MemoryScenarioStore:
    app = cast(FastAPI, client.app)
    candles = MemoryCandleStore()
    with candles.session() as s:
        for end, px in ((AS_OF, 130), (EARLY, 120)):
            s.upsert(
                BINANCE.id,
                Timeframe.M1,
                minute_bars(end - timedelta(minutes=3), [(px, px + 1, px - 1, px)] * 3),
            )
    app.dependency_overrides[get_market_reader] = lambda: candles
    app.dependency_overrides[get_gap_reader] = lambda: MemoryGapReader([])
    mem = MemoryScenarioStore()
    app.dependency_overrides[get_scenario_store] = lambda: mem
    app.dependency_overrides[get_nest_reader] = lambda: MemoryNestReader(mem)
    app.dependency_overrides[get_as_of_reader] = lambda: MemoryAsOfReader(mem)
    return mem


def seed(store: MemoryScenarioStore) -> None:
    a = snap("btc-1d-000001", D1, Degree.PRIMARY, UP, rank=1, score=0.8)
    b1 = snap("btc-4h-000001", H4, Degree.INTERMEDIATE, DOWN, rank=1, score=0.4)
    b2 = snap(
        "btc-4h-000002", H4, Degree.INTERMEDIATE, UP, rank=2, score=0.75, parent_id=a.id
    )  # fmt: skip
    c = snap("btc-1h-000001", H1, Degree.MINOR, UP, rank=1, score=0.7, parent_id=b2.id)
    seed_set(store, D1, [a], AS_OF - timedelta(days=1))
    seed_set(store, H4, [b1, b2], AS_OF - timedelta(hours=4))
    # an hour before AS_OF the 4h set re-ranks: b2 (inside the 1d tree) takes the top
    seed_set(
        store,
        H4,
        [replace(b2, rank=1), replace(b1, rank=2)],
        AS_OF - timedelta(hours=1),
    )
    seed_set(store, H1, [c], AS_OF)


def get(client: TestClient, headers: Headers, query: str) -> dict[str, Any]:
    response = client.get(
        f"/analysis/summary?instrument={quote(BINANCE.key)}{query}", headers=headers
    )
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def by_tf(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {t["timeframe"]: t for t in body["timeframes"]}


def test_without_the_new_parameters_the_response_is_the_same_plus_a_null_focus(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    body = get(client, trader, "")
    assert body["focus"] is None
    assert body["price"]["price"] == 130.0
    assert body["conflicts"] == []  # the 4h top count is inside the 1d tree
    assert datetime.fromisoformat(by_tf(body)["4h"]["as_of"]) > EARLY


def test_as_of_cuts_counts_timeframes_price_and_conflicts_at_t(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    body = get(client, trader, f"&as_of={iso(EARLY)}")
    frames = by_tf(body)
    assert frames["1h"]["scenarios"] == []  # not stored yet
    assert [s["scenario_id"] for s in frames["4h"]["scenarios"]] == [
        "btc-4h-000001",
        "btc-4h-000002",
    ]
    for tf in frames.values():
        assert all(datetime.fromisoformat(s["as_of"]) <= EARLY for s in tf["scenarios"]), tf[
            "timeframe"
        ]
        if tf["as_of"] is not None:
            assert datetime.fromisoformat(tf["as_of"]) <= EARLY
    assert datetime.fromisoformat(body["as_of"]) <= EARLY
    assert body["price"]["price"] == 120.0
    assert datetime.fromisoformat(body["price"]["at"]) <= EARLY
    # the conflict that stood at T (top 4h count down, not in the 1d tree) is gone now
    assert [(c["higher_timeframe"], c["lower_timeframe"]) for c in body["conflicts"]] == [
        ("1d", "4h")
    ]


def test_a_time_is_floored_to_the_minute_and_clamped_per_timeframe(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    t = EARLY + timedelta(seconds=45)
    body = get(client, trader, f"&as_of={iso(t)}")
    assert datetime.fromisoformat(body["as_of"]) <= EARLY
    assert datetime.fromisoformat(by_tf(body)["4h"]["as_of"]) <= EARLY


def test_focus_returns_the_tree_through_a_count_stored_at_t(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    body = get(client, trader, f"&focus=btc-4h-000002&as_of={iso(AS_OF)}")
    focus = body["focus"]
    assert focus["requested"] is True
    assert focus["scenario_id"] == "btc-4h-000002"
    assert [s["scenario_id"] for s in focus["scenarios"]] == [
        "btc-1d-000001",
        "btc-4h-000002",
        "btc-1h-000001",
    ]
    assert focus["tree"] is not None
    assert [n["scenario_id"] for n in focus["tree"]["nodes"]] == [
        s["scenario_id"] for s in focus["scenarios"]
    ]


def test_an_unknown_focus_falls_back_to_the_top_count_of_focus_tf(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    body = get(client, trader, "&focus=nope&focus_tf=1h")
    focus = body["focus"]
    assert focus["requested"] is False
    assert focus["scenario_id"] == "btc-1h-000001"
    assert focus["scenarios"][0]["timeframe"] == "1d"


def test_focus_tf_alone_and_neither(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    alone = get(client, trader, "&focus_tf=4h")["focus"]
    assert alone["scenario_id"] == "btc-4h-000002"  # the top count now
    assert alone["requested"] is False
    assert get(client, trader, "")["focus"] is None
    empty = get(client, trader, "&focus_tf=15m")["focus"]
    assert empty == {"scenario_id": None, "requested": False, "tree": None, "scenarios": []}


def test_focus_at_a_time_before_the_count_existed_falls_back(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    body = get(client, trader, f"&focus=btc-1h-000001&focus_tf=4h&as_of={iso(EARLY)}")
    assert body["focus"]["requested"] is False
    assert body["focus"]["scenario_id"] == "btc-4h-000001"  # the top 4h count at T


def test_a_naive_time_and_focus_tf_1m_are_422(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    path = f"/analysis/summary?instrument={quote(BINANCE.key)}"
    assert client.get(f"{path}&as_of=2026-01-01T00:00:00", headers=trader).status_code == 422
    assert client.get(f"{path}&focus_tf=1m", headers=trader).status_code == 422


def test_a_not_analysed_instrument_with_as_of(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    response = client.get(
        f"/analysis/summary?instrument={quote(BYBIT.key)}&as_of={iso(EARLY)}&focus_tf=1h",
        headers=trader,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["analysed"] is False
    assert body["focus"] is None


def test_an_as_of_in_the_future_is_422_and_small_clock_skew_reads_as_now(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    path = f"/analysis/summary?instrument={quote(BINANCE.key)}"
    later = datetime.now(UTC) + timedelta(hours=1)
    refused = client.get(f"{path}&as_of={iso(later)}", headers=trader)
    assert refused.status_code == 422
    assert refused.json()["detail"] == "as_of is in the future"
    skewed = get(client, trader, f"&as_of={iso(datetime.now(UTC) + timedelta(seconds=30))}")
    now = get(client, trader, f"&as_of={iso(datetime.now(UTC))}")
    assert skewed["timeframes"] == now["timeframes"]
