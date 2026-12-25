"""/road-maps and its stage."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.api.gaps import get_now
from swellchart.data.store import get_market_reader
from swellchart.domain import Timeframe
from swellchart.roadmap.store import MemoryRoadMapStore, get_road_map_store
from tests.conftest import Headers
from tests.data_fakes import BINANCE, BITSTAMP, MemoryCandleStore
from tests.road_map_fakes import OWNER_STAGES, T0, bar, frame

KEY = BINANCE.key


@pytest.fixture
def market() -> MemoryCandleStore:
    store = MemoryCandleStore()
    store.bars[BINANCE.id, Timeframe.M1] = frame([bar(1, 49_415)])
    return store


@pytest.fixture
def store(client: TestClient, market: MemoryCandleStore) -> MemoryRoadMapStore:
    maps = MemoryRoadMapStore({BINANCE.id: (KEY, BINANCE.tick_size)})
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_road_map_store] = lambda: maps
    app.dependency_overrides[get_market_reader] = lambda: market
    app.dependency_overrides[get_now] = lambda: T0
    return maps


def stage(**changes: Any) -> dict[str, Any]:
    return {"direction": "down", "low": 31_000, "high": 33_000, **changes}


def body(**changes: Any) -> dict[str, Any]:
    stages = [
        {
            "direction": s.direction.value,
            "low": s.low,
            "high": s.high,
            "window_from": None if s.window_from is None else s.window_from.isoformat(),
            "window_to": None if s.window_to is None else s.window_to.isoformat(),
            "cancel_above": s.cancel_above,
        }
        for s in OWNER_STAGES
    ]
    return {"name": " Crash and recovery ", "instrument": KEY, "stages": stages, **changes}


def make(client: TestClient, headers: Headers, **changes: Any) -> dict[str, Any]:
    response = client.post(f"/road-maps?key={uuid4()}", json=body(**changes), headers=headers)
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def edit(made: dict[str, Any], **changes: Any) -> dict[str, Any]:
    fields = ("direction", "low", "high", "window_from", "window_to", "cancel_above")
    stages = [{**{f: s[f] for f in fields}, "was": s["number"]} for s in made["stages"]]
    return {
        "name": made["name"],
        "reversal": made["reversal"],
        "stages": stages,
        "revision": made["revision"],
        **changes,
    }


def test_every_route_needs_sign_in(client: TestClient, store: MemoryRoadMapStore) -> None:
    for method, path in (
        ("GET", "/road-maps"),
        ("GET", "/road-maps/1"),
        ("POST", f"/road-maps?key={uuid4()}"),
        ("PUT", "/road-maps/1"),
        ("PUT", "/road-maps/1/stage"),
        ("DELETE", "/road-maps/1"),
    ):
        assert client.request(method, path).status_code == 401, path


def test_create_read_and_the_levels_in_force(
    client: TestClient, store: MemoryRoadMapStore, trader: Headers
) -> None:
    made = make(client, trader)
    assert made["name"] == "Crash and recovery"
    assert (made["instrument"], made["reversal"], made["revision"]) == (KEY, 0.1, 1)
    assert made["status"] == "active"
    assert made["price"] == {"price": 49415.0, "at": "2026-12-25T12:01:00Z"}
    assert made["active"] == {
        "number": 1,
        "entered": False,
        "entry_price": 33000.0,
        "done_level": None,
        "cancel_below": None,
        "cancel_above": {"price": 64603.12, "own": True},
    }
    assert [s["number"] for s in made["stages"]] == [1, 2, 3, 4]
    assert client.get(f"/road-maps/{made['id']}", headers=trader).json() == made
    listed = client.get("/road-maps", params={"instrument": KEY}, headers=trader).json()
    assert listed["road_maps"] == [made]
    assert listed["defaults"] == {"reversal": 0.1, "max_stages": 12, "max_road_maps": 20}
    assert client.get("/road-maps?instrument=NOPE", headers=trader).status_code == 404

    store.advance(store.maps[made["id"]].user_id, made["id"], [bar(2, 32_000)], bar(2, 1).close_at)
    active = client.get(f"/road-maps/{made['id']}", headers=trader).json()["active"]
    assert (active["entered"], active["done_level"]) == (True, pytest.approx(35_200))


def test_the_same_key_stores_one(
    client: TestClient, store: MemoryRoadMapStore, trader: Headers
) -> None:
    key = uuid4()
    first = client.post(f"/road-maps?key={key}", json=body(), headers=trader)
    again = client.post(f"/road-maps?key={key}", json=body(), headers=trader)
    assert (first.status_code, again.status_code) == (201, 201)
    assert first.json()["id"] == again.json()["id"]
    assert len(store.maps) == 1
    other = client.post(f"/road-maps?key={key}", json=body(name="Corrected"), headers=trader)
    assert other.status_code == 409
    detail = other.json()["detail"]
    assert (detail["code"], detail["id"]) == ("key", first.json()["id"])
    assert len(store.maps) == 1


def test_the_twenty_first_is_refused(
    client: TestClient, store: MemoryRoadMapStore, trader: Headers
) -> None:
    for _ in range(20):
        make(client, trader)
    response = client.post(f"/road-maps?key={uuid4()}", json=body(), headers=trader)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "limit"


@pytest.mark.parametrize(
    "changes",
    [
        {"instrument": BITSTAMP.key},  # not watched
        {"instrument": "NOPE"},
        {"name": "  "},
        {"name": "x" * 81},
        {"reversal": 0.6},
        {"stages": []},
        {"stages": [stage()] * 13},
        {"stages": [stage(low=40_000)]},
        {"stages": [stage(), stage()]},
        {"stages": [stage(low=0)]},
        {"stages": [stage(note="x" * 501)]},
        {"stages": [stage(secret=1)]},
        {"extra": 1},
    ],
)
def test_what_is_refused(
    client: TestClient, store: MemoryRoadMapStore, trader: Headers, changes: dict[str, Any]
) -> None:
    response = client.post(f"/road-maps?key={uuid4()}", json=body(**changes), headers=trader)
    assert response.status_code == 422, response.text
    assert not store.maps


def test_nan_is_refused(client: TestClient, store: MemoryRoadMapStore, trader: Headers) -> None:
    text = f'{{"name": "x", "instrument": "{KEY}", "stages": [{{"direction": "up", "low": NaN}}]}}'
    headers = {**trader, "Content-Type": "application/json"}
    response = client.post(f"/road-maps?key={uuid4()}", content=text, headers=headers)
    assert response.status_code == 422


def test_editing(client: TestClient, store: MemoryRoadMapStore, trader: Headers) -> None:
    made = make(client, trader)
    url = f"/road-maps/{made['id']}"
    done = client.put(f"{url}/stage", json={"stage": 2}, headers=trader).json()
    assert done["stages"][0]["done_by"] == "manual"
    assert done["revision"] == 1

    response = client.put(url, json=edit(done, name="Again"), headers=trader)
    assert response.status_code == 200, response.text
    updated = response.json()
    assert (updated["name"], updated["revision"], updated["active"]["number"]) == ("Again", 2, 2)

    old = client.put(url, json=edit(done), headers=trader)
    assert old.status_code == 409
    assert old.json()["detail"]["code"] == "revision"
    for was in ([2, 1, 3, 4], [1, 1, 3, 4], [1, 2, 3, 9]):
        stages = edit(updated)["stages"]
        for s, number in zip(stages, was, strict=True):
            s["was"] = number
        refused = client.put(url, json=edit(updated, stages=stages), headers=trader)
        assert refused.status_code == 422, was
    assert client.put("/road-maps/999", json=edit(updated), headers=trader).status_code == 404


def test_the_stage(client: TestClient, store: MemoryRoadMapStore, trader: Headers) -> None:
    made = make(client, trader)
    url = f"/road-maps/{made['id']}/stage"
    done = client.put(url, json={"stage": 5}, headers=trader).json()
    assert (done["status"], done["active"]) == ("done", None)
    assert client.put(url, json={"stage": 6}, headers=trader).status_code == 422
    assert client.put(url, json={"stage": 0}, headers=trader).status_code == 422
    assert client.put("/road-maps/999/stage", json={"stage": 1}, headers=trader).status_code == 404


def test_cancelled_is_said(client: TestClient, store: MemoryRoadMapStore, trader: Headers) -> None:
    made = make(client, trader)
    later = T0 + timedelta(minutes=2)
    store.advance(store.maps[made["id"]].user_id, made["id"], [bar(2, 65_000)], later)
    found = client.get(f"/road-maps/{made['id']}", headers=trader).json()
    assert found["status"] == "cancelled"
    assert found["active"] is None
    assert found["cancelled"] == {"price": 64603.12, "side": "above", "own": True}


def test_another_member_sees_nothing(
    client: TestClient, store: MemoryRoadMapStore, trader: Headers, admin: Headers
) -> None:
    made = make(client, trader)
    url = f"/road-maps/{made['id']}"
    assert client.get("/road-maps", headers=admin).json()["road_maps"] == []
    assert client.get(url, headers=admin).status_code == 404
    assert client.put(url, json=edit(made), headers=admin).status_code == 404
    assert client.put(f"{url}/stage", json={"stage": 2}, headers=admin).status_code == 404
    assert client.delete(url, headers=admin).status_code == 404
    assert client.delete(url, headers=trader).status_code == 204
    assert client.get(url, headers=trader).status_code == 404
