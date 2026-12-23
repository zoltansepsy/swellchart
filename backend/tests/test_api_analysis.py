"""GET /analysis/summary, and the nesting fields of /scenarios and /scenarios/{id}."""

from __future__ import annotations

import dataclasses
from datetime import timedelta
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart import ENGINE_VERSION
from swellchart.api.analysis import AnalysisSummaryOut
from swellchart.data.store import get_market_reader
from swellchart.domain import Degree, GapKind, Timeframe
from swellchart.gaps.read_store import get_gap_reader
from swellchart.waves.nest_store import MemoryNestReader, get_nest_reader
from swellchart.waves.position import Zone
from swellchart.waves.refs import ConfluenceRef, GapRef
from swellchart.waves.store import MemoryScenarioStore, get_scenario_store
from tests.conftest import Headers, MemoryAnalysisSettingsStore
from tests.data_fakes import BINANCE, BYBIT, MemoryCandleStore, minute_bars
from tests.gap_read_fakes import MemoryGapReader, gap_row
from tests.nest_fakes import seed_set, snap
from tests.wave_fakes import T0

D1, H4, H1 = Timeframe.D1, Timeframe.H4, Timeframe.H1
UP = [(0, 100), (240, 120), (480, 110), (720, 140)]  # wave 3 in progress: up
DOWN = [(0, 100), (240, 120), (480, 110), (720, 140), (760, 130)]  # wave 4 in progress: down
AS_OF = T0 + timedelta(days=60)
CME = ConfluenceRef(
    "cme_gap",
    "12",
    "CME gap fill target, 2025-10-13 (gap 12)",
    1.0,
    150.2,
    None,
    None,
    1150.2,
    None,
    GapKind.MAINTENANCE,
)
FVG = ConfluenceRef(
    "fvg",
    "13",
    "4h FVG 2025-10-13 08:00 UTC (gap 13)",
    0.5,
    None,
    149.0,
    150.0,
    None,
    H4,
    GapKind.FVG,
)
BEYOND = GapRef(21, GapKind.CME_SESSION, "CME gap fill target, 2025-10-06 (gap 21)", 109.4, 0.0055)


def zone(*refs: ConfluenceRef) -> tuple[Zone, ...]:
    return (Zone(150.0, 150.4, ("3 = 1.618 × 1",), 2.5, refs),)


@pytest.fixture
def gap_reader(client: TestClient) -> MemoryGapReader:
    reader = MemoryGapReader([gap_row(12), gap_row(13, kind=GapKind.FVG, tf=H4), gap_row(21)])
    cast(FastAPI, client.app).dependency_overrides[get_gap_reader] = lambda: reader
    return reader


@pytest.fixture
def store(client: TestClient, gap_reader: MemoryGapReader) -> MemoryScenarioStore:
    app = cast(FastAPI, client.app)
    candles = MemoryCandleStore()
    with candles.session() as s:
        s.upsert(
            BINANCE.id,
            Timeframe.M1,
            minute_bars(AS_OF - timedelta(minutes=3), [(130, 131, 129, 130)] * 3),
        )
    app.dependency_overrides[get_market_reader] = lambda: candles
    store = MemoryScenarioStore()
    app.dependency_overrides[get_scenario_store] = lambda: store
    app.dependency_overrides[get_nest_reader] = lambda: MemoryNestReader(store)
    return store


def seed(store: MemoryScenarioStore) -> None:
    a = snap("btc-1d-000001", D1, Degree.PRIMARY, UP, rank=1, score=0.8, targets=zone(CME))
    b1 = snap("btc-4h-000001", H4, Degree.INTERMEDIATE, DOWN, rank=1, score=0.4)
    b2 = snap(
        "btc-4h-000002", H4, Degree.INTERMEDIATE, UP, rank=2, score=0.75, parent_id=a.id,
        targets=zone(CME, FVG), gaps_beyond=(BEYOND,),
    )  # fmt: skip
    c = snap(
        "btc-1h-000001", H1, Degree.MINOR, UP, rank=1, score=0.7, parent_id=b2.id, subwave=(2, 5)
    )
    seed_set(store, D1, [a], AS_OF - timedelta(days=1))
    seed_set(store, H4, [b1, b2], AS_OF - timedelta(hours=4))
    seed_set(store, H1, [c], AS_OF)


def summary(client: TestClient, headers: Headers, key: str = BINANCE.key) -> dict[str, Any]:
    response = client.get("/analysis/summary", params={"instrument": key}, headers=headers)
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def test_it_needs_sign_in(client: TestClient, store: MemoryScenarioStore) -> None:
    assert client.get("/analysis/summary?instrument=x").status_code == 401


def test_an_unknown_instrument_is_404_and_a_non_wave_one_is_not_analysed(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    assert client.get("/analysis/summary?instrument=NOPE", headers=trader).status_code == 404
    body = summary(client, trader, BYBIT.key)
    assert body["analysed"] is False
    assert body["timeframes"] == []
    assert body["trees"] == []


def test_an_instrument_with_no_counts_has_empty_timeframes(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    body = summary(client, trader)
    assert body["analysed"] is True
    assert [t["timeframe"] for t in body["timeframes"]] == ["1w", "1d", "4h", "1h", "15m"]
    assert all(t["scenarios"] == [] and t["top_tree"] is None for t in body["timeframes"])
    assert body["as_of"] is None
    assert body["price"]["price"] == 130.0


def test_the_summary_shape(client: TestClient, store: MemoryScenarioStore, trader: Headers) -> None:
    seed(store)
    body = summary(client, trader)
    AnalysisSummaryOut.model_validate(body)
    assert body["engine_version"] == ENGINE_VERSION
    assert "not probabilities" in body["note"]
    assert body["as_of"].startswith(AS_OF.strftime("%Y-%m-%dT%H:%M"))
    assert [t["timeframe"] for t in body["timeframes"]] == ["1w", "1d", "4h", "1h", "15m"]
    by_tf = {t["timeframe"]: t for t in body["timeframes"]}
    assert by_tf["1d"]["degrees"] == ["Primary", "Intermediate"]
    assert by_tf["1d"]["stored"] == 1
    assert by_tf["1d"]["next_move"] == "up"
    assert by_tf["4h"]["next_move"] == "down"  # the top 4h count is wave 4
    assert [s["scenario_id"] for s in by_tf["4h"]["scenarios"]] == [
        "btc-4h-000001",
        "btc-4h-000002",
    ]
    one_day = by_tf["1d"]["scenarios"][0]
    assert one_day["children"] == ["btc-4h-000002"]
    assert one_day["position_notation"] == "wave ③ in progress"
    nested = by_tf["4h"]["scenarios"][1]
    assert nested["parent_id"] == "btc-1d-000001"
    assert nested["children"] == ["btc-1h-000001"]
    assert [w["notation"] for w in nested["waves"]] == ["(1)", "(2)", "(3)"]
    assert by_tf["1h"]["scenarios"][0]["position_notation"] == "wave ii of 3 in progress"


def test_trees_and_the_top_tree_per_timeframe(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    body = summary(client, trader)
    first = body["trees"][0]
    assert [n["scenario_id"] for n in first["nodes"]] == [
        "btc-1d-000001", "btc-4h-000002", "btc-1h-000001",
    ]  # fmt: skip
    assert first["timeframes"] == ["1d", "4h", "1h"]
    assert 0 < first["score"] < 1
    assert [n["weight"] for n in first["nodes"]] == [1.8, 1.6, 1.4]
    assert first["nodes"][2]["position"].startswith("wave ")
    top = {t["timeframe"]: t["top_tree"] for t in body["timeframes"]}
    assert [n["scenario_id"] for n in top["1d"]["nodes"]] == [
        "btc-1d-000001", "btc-4h-000002", "btc-1h-000001",
    ]  # fmt: skip
    assert top["4h"]["nodes"][0]["scenario_id"] == "btc-4h-000001"  # an orphan: a tree of one
    assert top["15m"] is None


def test_a_conflict_between_the_top_counts(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    found = summary(client, trader)["conflicts"]
    assert [(c["higher_timeframe"], c["lower_timeframe"]) for c in found] == [
        ("1d", "4h"),
        ("4h", "1h"),
    ]
    c = found[0]
    assert (c["higher_scenario_id"], c["lower_scenario_id"]) == ("btc-1d-000001", "btc-4h-000001")
    # The 1d count's own tree holds another 4h count (up), but the 4h top count (down) is not in it.
    assert (c["higher_move"], c["lower_move"], c["via"]) == ("up", "down", "tree")
    assert "not nested in it" in c["summary"]
    d = found[1]
    assert (d["higher_move"], d["lower_move"], d["via"]) == ("down", "up", "top")


def test_zone_gaps_are_aggregated_by_gap_id(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    gaps = summary(client, trader)["zone_gaps"]
    by_id = {g["gap_id"]: g for g in gaps}
    assert set(by_id) == {12, 13}
    assert by_id[12]["scenario_ids"] == ["btc-1d-000001", "btc-4h-000002"]
    assert by_id[12]["kind"] == "maintenance"
    assert by_id[12]["cme_level"] == 1150.2
    assert by_id[12]["level"] == 150.2
    assert by_id[12]["distance_pct"] == pytest.approx((150.2 - 130) / 130)
    assert by_id[13]["kind"] == "fvg"
    assert by_id[13]["timeframe"] == "4h"
    assert by_id[13]["zone"] == [149.0, 150.0]
    assert [g["gap_id"] for g in gaps] == [13, 12]  # nearest the price first


def test_gaps_that_have_filled_since_the_search_are_dropped(
    client: TestClient,
    store: MemoryScenarioStore,
    gap_reader: MemoryGapReader,
    trader: Headers,
) -> None:
    seed(store)
    gap_reader.rows = [gap_row(13, kind=GapKind.FVG, tf=H4)]  # 12 and 21 filled, or are gone
    body = summary(client, trader)
    assert [g["gap_id"] for g in body["zone_gaps"]] == [13]
    ladder = {lv["scenario_id"]: lv for lv in body["invalidations"]}
    assert ladder["btc-4h-000002"]["gaps_beyond"] == []
    shown = [s for t in body["timeframes"] for s in t["scenarios"]]
    assert all(s["invalidation"]["gaps_beyond"] == [] for s in shown)
    listed = client.get("/scenarios", params={"instrument": BINANCE.key}, headers=trader).json()
    assert all(s["invalidation"]["gaps_beyond"] == [] for s in listed["scenarios"])
    detail = client.get("/scenarios/btc-4h-000002", headers=trader).json()
    assert detail["scenario"]["invalidation"]["gaps_beyond"] == []
    assert len(gap_reader.open_calls) == 3  # one query per request, never one per count


def test_open_gaps_are_kept_and_no_query_runs_without_any(
    client: TestClient,
    store: MemoryScenarioStore,
    gap_reader: MemoryGapReader,
    trader: Headers,
) -> None:
    seed(store)
    detail = client.get("/scenarios/btc-4h-000002", headers=trader).json()
    assert [g["gap_id"] for g in detail["scenario"]["invalidation"]["gaps_beyond"]] == [21]
    assert gap_reader.open_calls == [{21}]
    gap_reader.open_calls.clear()
    plain = snap("btc-4h-000009", H4, Degree.INTERMEDIATE, UP, rank=1)
    seed_set(store, H4, [plain], AS_OF)
    client.get("/scenarios/btc-4h-000009", headers=trader)
    assert gap_reader.open_calls == []  # nothing there names a gap


def test_a_zone_gap_stored_before_the_kind_was_kept_falls_back_by_type(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    old_cme = dataclasses.replace(CME, gap_kind=None)
    old_fvg = dataclasses.replace(FVG, gap_kind=None)
    a = snap("btc-4h-000009", H4, Degree.INTERMEDIATE, UP, rank=1, targets=zone(old_cme, old_fvg))
    seed_set(store, H4, [a], AS_OF)
    kinds = {g["gap_id"]: g["kind"] for g in summary(client, trader)["zone_gaps"]}
    assert kinds == {12: "cme_session", 13: "fvg"}


def test_history_entries_carry_no_children(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    body = client.get("/scenarios/btc-1d-000001", headers=trader).json()
    assert body["scenario"]["children"] == ["btc-4h-000002"]
    assert body["history"]
    assert all(h["children"] == [] for h in body["history"])


def test_the_invalidation_ladder_carries_the_gaps_beyond(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    ladder = summary(client, trader)["invalidations"]
    prices = [lv["price"] for lv in ladder]
    assert prices == sorted(prices, reverse=True)
    assert {lv["scenario_id"] for lv in ladder} == {
        "btc-1d-000001", "btc-4h-000001", "btc-4h-000002", "btc-1h-000001",
    }  # fmt: skip
    with_gap = next(lv for lv in ladder if lv["scenario_id"] == "btc-4h-000002")
    assert with_gap["gaps_beyond"][0]["gap_id"] == 21
    assert with_gap["distance_pct"] == pytest.approx((with_gap["price"] - 130) / 130)
    assert with_gap["side"] == "below"
    assert with_gap["outcome"] == "superseded"


def test_the_summary_follows_the_shown_setting(
    client: TestClient,
    store: MemoryScenarioStore,
    trader: Headers,
    analysis_store: MemoryAnalysisSettingsStore,
) -> None:
    seed(store)
    analysis_store.overrides = {"waves": {"shown_per_timeframe": 1}}
    four = next(t for t in summary(client, trader)["timeframes"] if t["timeframe"] == "4h")
    assert [s["scenario_id"] for s in four["scenarios"]] == ["btc-4h-000001"]


# /scenarios ------------------------------------------------------------------------------------


def test_the_list_carries_parents_and_children(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    r = client.get("/scenarios", params={"instrument": BINANCE.key}, headers=trader).json()
    by_id = {s["scenario_id"]: s for s in r["scenarios"]}
    assert by_id["btc-1d-000001"]["children"] == ["btc-4h-000002"]
    assert by_id["btc-1h-000001"]["parent_id"] == "btc-4h-000002"
    filtered = client.get(
        "/scenarios", params={"instrument": BINANCE.key, "tf": "1d"}, headers=trader
    ).json()
    assert filtered["scenarios"][0]["children"] == ["btc-4h-000002"]  # from the whole set


def test_the_detail_carries_its_tree(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    body = client.get("/scenarios/btc-1h-000001", headers=trader).json()
    tree = body["tree"]
    assert [s["scenario_id"] for s in tree["ancestors"]] == ["btc-1d-000001", "btc-4h-000002"]
    assert tree["children"] == []
    assert tree["score"] is not None
    middle = client.get("/scenarios/btc-4h-000002", headers=trader).json()["tree"]
    assert [s["scenario_id"] for s in middle["ancestors"]] == ["btc-1d-000001"]
    assert [s["scenario_id"] for s in middle["children"]] == ["btc-1h-000001"]
    assert body["scenario"]["parent_id"] == "btc-4h-000002"


def test_a_scenario_that_is_not_current_has_no_tree_score(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    seed(store)
    head = store.heads["btc-1h-000001"]
    store.heads["btc-1h-000001"] = type(head)(
        head.id,
        head.status,
        head.rank,
        False,
        head.first_as_of,
        head.as_of,
        head.fingerprint,
        AS_OF,
    )
    tree = client.get("/scenarios/btc-1h-000001", headers=trader).json()["tree"]
    assert tree["score"] is None


def test_the_ladder_leaves_out_a_level_at_or_below_zero(
    client: TestClient, store: MemoryScenarioStore, trader: Headers
) -> None:
    """Wave B of an upward flat or triangle can end a count only below zero: no price."""
    plain = snap("btc-4h-000009", H4, Degree.INTERMEDIATE, UP, rank=1)
    low = snap("btc-4h-000010", H4, Degree.INTERMEDIATE, UP, rank=2)
    low = dataclasses.replace(low, invalidation=dataclasses.replace(low.invalidation, price=-26.5))
    seed_set(store, H4, [plain, low], AS_OF)
    body = summary(client, trader)
    assert [lv["scenario_id"] for lv in body["invalidations"]] == ["btc-4h-000009"]
    shown = {s["scenario_id"] for t in body["timeframes"] for s in t["scenarios"]}
    assert shown == {"btc-4h-000009", "btc-4h-000010"}  # the count itself is still listed
