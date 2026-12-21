from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.data.store import get_market_reader
from swellchart.domain import Sensitivity, Timeframe
from swellchart.settings import AnalysisSettings
from swellchart.swings.levels import level_specs
from swellchart.swings.model import Pivot
from swellchart.swings.store import (
    BarFingerprint,
    LevelWrite,
    MemoryPivotStore,
    StoredLevel,
    get_pivot_store,
)
from swellchart.swings.zigzag import ZigZagState
from tests.conftest import TRADER_ID, Headers, MemoryMemberStore
from tests.data_fakes import BINANCE, T0, MemoryCandleStore
from tests.swing_fakes import at, close

HOUR = timedelta(hours=1)
H, L = "H", "L"


@pytest.fixture
def pivots(client: TestClient) -> MemoryPivotStore:
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_market_reader] = lambda: MemoryCandleStore()
    store = MemoryPivotStore()
    app.dependency_overrides[get_pivot_store] = lambda: store
    return store


def seed(store: MemoryPivotStore, sens: Sensitivity = Sensitivity.MEDIUM) -> None:
    spec = next(s for s in level_specs(Timeframe.H1, AnalysisSettings()) if s.sensitivity is sens)
    stored = StoredLevel(
        spec.key,
        T0,
        ZigZagState(processed_through=at(9)),
        0,
        BarFingerprint(1.0, 2.0, 0.5, 1.5, False),
    )
    from swellchart.domain import PivotKind

    confirmed = (
        Pivot(at(0), 99, PivotKind.LOW, close(2)),
        Pivot(at(2), 110, PivotKind.HIGH, close(4)),
        Pivot(at(4), 95, PivotKind.LOW, close(6)),
    )
    provisional = Pivot(at(6), 105, PivotKind.HIGH, None)
    with store.session(BINANCE.id, Timeframe.H1) as s:
        s.save(BINANCE.id, Timeframe.H1, LevelWrite(sens, stored, True, confirmed, provisional))


def get(client: TestClient, headers: Headers, **params: object) -> tuple[int, dict[str, Any]]:
    params.setdefault("instrument", BINANCE.key)
    params.setdefault("tf", "1h")
    response = client.get("/pivots", params=cast(dict[str, str], params), headers=headers)
    return response.status_code, response.json()


def test_it_needs_sign_in(client: TestClient, pivots: MemoryPivotStore) -> None:
    assert client.get("/pivots?instrument=x&tf=1h").status_code == 401


def test_a_member_who_must_change_their_password_is_refused(
    client: TestClient,
    pivots: MemoryPivotStore,
    members: MemoryMemberStore,
    headers_for: Callable[[UUID], Headers],
) -> None:
    members.members[TRADER_ID] = replace(members.members[TRADER_ID], must_change_password=True)
    assert (
        client.get("/pivots?instrument=x&tf=1h", headers=headers_for(TRADER_ID)).status_code == 403
    )


def test_bad_requests(client: TestClient, pivots: MemoryPivotStore, trader: Headers) -> None:
    assert get(client, trader, instrument="NOPE@x-spot")[0] == 404
    assert get(client, trader, tf="1m")[0] == 422
    start, end = at(5).isoformat(), at(4).isoformat()
    assert get(client, trader, start=start, end=end)[0] == 422
    assert get(client, trader, sensitivity="huge")[0] == 422
    assert get(client, trader, as_of="2026-12-21T10:00:00")[0] == 422
    assert get(client, trader, limit=0)[0] == 422


def test_levels_with_pivots_oldest_first_and_the_provisional_last(
    client: TestClient, pivots: MemoryPivotStore, trader: Headers
) -> None:
    seed(pivots)
    code, body = get(client, trader)
    assert code == 200
    assert body["instrument"] == BINANCE.key
    assert [lv["sensitivity"] for lv in body["levels"]] == ["coarse", "medium", "fine"]
    medium = body["levels"][1]
    assert (medium["threshold"], medium["degree"], medium["scale"]) == ("4atr", "Minute", "linear")
    assert medium["last_bar"] == at(9).isoformat().replace("+00:00", "Z")
    got = medium["pivots"]
    assert [(p["kind"], p["price"]) for p in got] == [("L", 99), ("H", 110), ("L", 95), ("H", 105)]
    assert got[-1]["provisional"] is True
    assert got[-1]["confirmed_at"] is None
    assert got[0]["provisional"] is False
    assert got[0]["confirmed_at"] is not None
    assert medium["has_more"] is False


def test_one_sensitivity(client: TestClient, pivots: MemoryPivotStore, trader: Headers) -> None:
    seed(pivots)
    code, body = get(client, trader, sensitivity="fine")
    assert code == 200
    assert [lv["sensitivity"] for lv in body["levels"]] == ["fine"]


def test_as_of_hides_the_provisional_and_later_confirmations(
    client: TestClient, pivots: MemoryPivotStore, trader: Headers
) -> None:
    seed(pivots)
    code, body = get(client, trader, sensitivity="medium", as_of=close(4).isoformat())
    assert code == 200
    assert body["as_of"] is not None
    assert [p["kind"] for p in body["levels"][0]["pivots"]] == ["L", "H"]


def test_limit_returns_the_latest_pivots(
    client: TestClient, pivots: MemoryPivotStore, trader: Headers
) -> None:
    seed(pivots)
    _, body = get(client, trader, sensitivity="medium", limit=2)
    level = body["levels"][0]
    assert [p["price"] for p in level["pivots"]] == [95, 105]
    assert level["has_more"] is True


def test_a_timeframe_never_computed_returns_the_settings_levels(
    client: TestClient, pivots: MemoryPivotStore, trader: Headers
) -> None:
    code, body = get(client, trader, tf="1d")
    assert code == 200
    levels = body["levels"]
    assert [lv["threshold"] for lv in levels] == ["20%", "10%", "5%"]
    assert [lv["scale"] for lv in levels] == ["log", "linear", "linear"]
    assert all(lv["last_bar"] is None and lv["pivots"] == [] for lv in levels)
