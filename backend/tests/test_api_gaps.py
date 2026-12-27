from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from swellchart.api.gaps import GapStatsOut, StatsCache, get_now, get_stats_cache
from swellchart.data.store import get_market_reader
from swellchart.domain import Direction, GapKind, GapSource, GapStatus, GapTier, Timeframe
from swellchart.gaps.read_store import get_gap_reader
from swellchart.gaps.seed import SEED_GAPS
from swellchart.gaps.seed_match import CandidateGap, SeedInputs
from swellchart.gaps.stats import DAY, StatsRow
from tests.conftest import TRADER_ID, Headers, MemoryAnalysisSettingsStore, MemoryMemberStore
from tests.data_fakes import (
    BINANCE,
    BITSTAMP,
    CME_BTC,
    CME_ES,
    MemoryCandleStore,
    minute_bars,
)
from tests.gap_read_fakes import MemoryGapReader, gap_row

NOW = datetime(2026, 12, 21, 12, tzinfo=UTC)
FORMED = NOW - timedelta(days=3)


@dataclass
class Env:
    reader: MemoryGapReader
    candles: MemoryCandleStore


@pytest.fixture
def gaps(client: TestClient) -> Env:
    app = cast(FastAPI, client.app)
    candles = MemoryCandleStore()
    start = NOW - timedelta(minutes=5)
    # CME bars: 11:55-11:57 real (close 101,000, 101,005, 101,010), 11:58 a spike. The newest
    # non-spike bar closes at 11:58, where the spot bar opens at 100,000: basis 1,010.
    candles.bars[(CME_BTC.id, Timeframe.M1)] = minute_bars(
        start,
        [(101_000, 101_001, 100_999, 101_000), (101_000, 101_006, 100_999, 101_005),
         (101_005, 101_011, 101_004, 101_010), (1, 2, 0, 1)],
        spikes=[3],
    )  # fmt: skip
    candles.bars[(BINANCE.id, Timeframe.M1)] = minute_bars(
        start, [(100_000, 100_001, 99_999, 100_000)] * 6
    )
    candles.bars[(CME_ES.id, Timeframe.M1)] = minute_bars(start, [(5_000, 5_001, 4_999, 5_000)] * 3)
    reader = MemoryGapReader()
    app.dependency_overrides[get_market_reader] = lambda: candles
    app.dependency_overrides[get_gap_reader] = lambda: reader
    app.dependency_overrides[get_now] = lambda: NOW
    cache = StatsCache()
    app.dependency_overrides[get_stats_cache] = lambda: cache
    return Env(reader, candles)


def get(client: TestClient, headers: Headers, path: str, **params: Any) -> tuple[int, Any]:
    r = client.get(path, params=params, headers=headers)
    return r.status_code, r.json()


@pytest.mark.parametrize("path", ["/gaps", "/gaps/stats", "/gaps/reconciliation"])
def test_sign_in_is_required(
    client: TestClient,
    gaps: Env,
    members: MemoryMemberStore,
    headers_for: Callable[[UUID], Headers],
    path: str,
) -> None:
    assert client.get(path).status_code == 401
    members.members[TRADER_ID] = replace(members.members[TRADER_ID], must_change_password=True)
    assert client.get(path, headers=headers_for(TRADER_ID)).status_code == 403


# /gaps ------------------------------------------------------------------------------------------


def test_gaps_default_to_computed_visible_newest_first(
    client: TestClient, gaps: Env, trader: Headers
) -> None:
    gaps.reader.rows = [
        gap_row(1, formed_at=FORMED),
        gap_row(2, formed_at=FORMED + timedelta(hours=1)),
        gap_row(3, kind=GapKind.FVG, tier=GapTier.MINOR, tf=Timeframe.H1, hidden=True),
        gap_row(4, source=GapSource.SEED, direction=None, zone_low=None, zone_high=None),
    ]
    code, body = get(client, trader, "/gaps")
    assert code == 200
    assert [g["id"] for g in body["gaps"]] == [2, 1]
    assert (body["total"], body["has_more"], body["as_of"]) == (2, False, "2026-12-21T12:00:00Z")
    f, limit, offset = gaps.reader.list_calls[-1]
    assert (f.hidden, f.source, limit, offset) == ("visible", GapSource.COMPUTED, 200, 0)


def test_each_filter_reaches_the_reader(client: TestClient, gaps: Env, trader: Headers) -> None:
    code, _ = get(
        client, trader, "/gaps",
        instrument=["BTC@cme-continuous", "ES@cme-continuous"],
        kind=["fvg", "maintenance"], status=["open", "partial"], tier="minor", tf=["1h", "4h"],
        hidden="all", source="all", formed_from="2026-12-01T00:00:00Z",
        formed_to="2026-12-02T00:00:00Z", limit=5, offset=10,
    )  # fmt: skip
    assert code == 200
    f, limit, offset = gaps.reader.list_calls[-1]
    assert f.instrument_ids == (CME_BTC.id, CME_ES.id)
    assert f.kinds == (GapKind.FVG, GapKind.MAINTENANCE)
    assert f.statuses == (GapStatus.OPEN, GapStatus.PARTIAL)
    assert f.tiers == (GapTier.MINOR,)
    assert f.tfs == (Timeframe.H1, Timeframe.H4)
    assert (f.hidden, f.source) == ("all", None)
    assert f.formed_from == datetime(2026, 12, 1, tzinfo=UTC)
    assert f.formed_to == datetime(2026, 12, 2, tzinfo=UTC)
    assert (limit, offset) == (5, 10)
    assert get(client, trader, "/gaps", source="seed")[0] == 200
    assert gaps.reader.list_calls[-1][0].source is GapSource.SEED


def test_gaps_can_be_looked_up_by_id(client: TestClient, gaps: Env, trader: Headers) -> None:
    code, _ = get(client, trader, "/gaps", id=[7, 9], hidden="all", source="all")
    assert code == 200
    f, _, _ = gaps.reader.list_calls[-1]
    assert f.ids == (7, 9)
    assert get(client, trader, "/gaps")[0] == 200
    assert gaps.reader.list_calls[-1][0].ids == ()


@pytest.mark.parametrize(
    "params",
    [
        {"id": list(range(101))},
        {"id": "x"},
        {"instrument": "NOPE@x-spot"},
        {"formed_from": "2026-12-02T00:00:00Z", "formed_to": "2026-12-02T00:00:00Z"},
        {"formed_from": "2026-12-02T00:00:00"},
        {"limit": 0},
        {"limit": 2001},
        {"offset": -1},
        {"hidden": "some"},
        {"kind": "weird"},
    ],
)
def test_bad_gap_requests(client: TestClient, gaps: Env, trader: Headers, params: Any) -> None:
    code, _ = get(client, trader, "/gaps", **params)
    assert code in (404, 422)
    assert code == (404 if "instrument" in params else 422)


def test_paging(client: TestClient, gaps: Env, trader: Headers) -> None:
    gaps.reader.rows = [gap_row(i, formed_at=FORMED + timedelta(hours=i)) for i in range(1, 6)]
    _, body = get(client, trader, "/gaps", limit=2, offset=1)
    assert [g["id"] for g in body["gaps"]] == [4, 3]
    assert (body["total"], body["has_more"]) == (5, True)
    _, body = get(client, trader, "/gaps", limit=2, offset=4)
    assert body["has_more"] is False


def test_a_btc_gap_carries_derived_fields_and_a_spot_equivalent(
    client: TestClient, gaps: Env, trader: Headers
) -> None:
    filled_at = FORMED + timedelta(hours=5)
    gaps.reader.rows = [
        gap_row(
            1, CME_BTC.id, formed_at=FORMED, zone_low=100_000, zone_high=101_000,
            fill_target=100_000, status=GapStatus.FILLED, fill_pct=1.0, filled_at=filled_at,
            basis=900,
        )
    ]  # fmt: skip
    _, body = get(client, trader, "/gaps")
    (g,) = body["gaps"]
    assert g["instrument"] == "BTC@cme-continuous"
    assert g["size_pct"] == pytest.approx(0.01)
    assert g["size_bucket"] == 4  # 1% is the boundary of 1–2%, which is bucket 4
    assert g["age_seconds"] == 3 * DAY
    assert g["time_to_fill_seconds"] == 5 * 3600
    assert g["distance_pct"] == pytest.approx((100_000 - 101_010) / 101_010)
    eq = g["spot_equivalent"]
    assert eq["approximate"] is True
    assert eq["fill_target"] == 100_000 - 1010
    assert (eq["zone_low"], eq["zone_high"]) == (100_000 - 1010, 101_000 - 1010)
    assert (eq["basis"], eq["spot_instrument"]) == (1010, "BTCUSDT@binance-spot")
    (price,) = body["prices"]
    assert price["instrument"] == "BTC@cme-continuous"
    assert price["price"] == 101_010
    assert price["price_at"] == "2026-12-21T11:58:00Z"
    assert price["basis"]["basis"] == 1010


def test_other_markets_and_fvgs_have_no_spot_equivalent(
    client: TestClient, gaps: Env, trader: Headers
) -> None:
    gaps.reader.rows = [
        gap_row(1, CME_ES.id, formed_at=FORMED, fill_target=5_100),
        gap_row(
            2, BINANCE.id, kind=GapKind.FVG, tier=GapTier.MINOR, tf=Timeframe.H1,
            formed_at=FORMED,
        ),
        gap_row(3, CME_BTC.id, kind=GapKind.FVG, tier=GapTier.MINOR, tf=Timeframe.H1,
                formed_at=FORMED),
    ]  # fmt: skip
    _, body = get(client, trader, "/gaps")
    assert [g["spot_equivalent"] for g in body["gaps"]] == [None, None, None]
    es = next(g for g in body["gaps"] if g["id"] == 1)
    assert es["distance_pct"] == pytest.approx(0.02)
    assert {p["instrument"]: p["basis"] for p in body["prices"]}["ES@cme-continuous"] is None


def test_seed_rows_have_no_size(client: TestClient, gaps: Env, trader: Headers) -> None:
    gaps.reader.rows = [
        gap_row(
            1, CME_BTC.id, source=GapSource.SEED, direction=None, zone_low=None, zone_high=None,
            fill_target=95_000, formed_at=FORMED,
        ),
        gap_row(2, CME_BTC.id, formed_at=FORMED + timedelta(hours=1)),
    ]  # fmt: skip
    _, body = get(client, trader, "/gaps", source="all")
    seed = next(g for g in body["gaps"] if g["id"] == 1)
    assert (seed["direction"], seed["size_pct"], seed["size_bucket"]) == (None, None, None)
    assert seed["distance_pct"] == pytest.approx((95_000 - 101_010) / 101_010)
    assert seed["spot_equivalent"]["fill_target"] == 95_000 - 1010
    assert seed["spot_equivalent"]["zone_low"] is None


# /gaps/stats ------------------------------------------------------------------------------------


def obs(
    inst: int = CME_BTC.id, *, kind: GapKind = GapKind.FVG, tf: Timeframe | None = Timeframe.H1,
    direction: Direction = Direction.UP, size: float = 0.003, tracked: bool = True,
    filled: bool = True, seconds: int = 3600,
) -> StatsRow:  # fmt: skip
    return StatsRow(inst, kind, GapTier.MINOR, tf, direction, size, tracked, filled, seconds)


def test_stats_group_by_default_and_rates(client: TestClient, gaps: Env, trader: Headers) -> None:
    gaps.reader.observations = [
        obs(seconds=3600),
        obs(seconds=2 * DAY, filled=False),
        obs(tracked=False),
    ]
    gaps.reader.marks = {CME_BTC.id: NOW}
    code, body = get(client, trader, "/gaps/stats")
    assert code == 200
    assert body["group_by"] == ["instrument", "kind", "tier", "tf"]
    assert body["untracked"] == 1
    assert body["tracked_until"] == [
        {"instrument": "BTC@cme-continuous", "tracked_until": "2026-12-21T12:00:00Z"}
    ]
    assert body["size_buckets"][1] == {
        "index": 1, "low_pct": 0.001, "high_pct": 0.0025, "label": "0.1–0.25%",
    }  # fmt: skip
    assert len(body["size_buckets"]) == 7
    (grp,) = body["groups"]
    assert grp["key"] == {
        "instrument": "BTC@cme-continuous", "kind": "fvg", "tier": "minor", "tf": "1h",
        "direction": None, "size_bucket": None,
    }  # fmt: skip
    assert (grp["n"], grp["filled"], grp["open"], grp["median_seconds"]) == (2, 1, 1, 3600)
    assert grp["curve"] is None
    by_h = {r["horizon"]: r for r in grp["rates"]}
    assert by_h["24h"] == {
        "horizon": "24h", "seconds": DAY, "rate": 0.5, "filled": 1, "censored": 0, "beyond": 1,
    }  # fmt: skip
    assert by_h["7d"]["rate"] is None
    assert by_h["to_date"]["seconds"] == 2 * DAY
    f, now = gaps.reader.observation_calls[-1]
    assert (f.hidden, f.source, f.statuses, now) == ("all", GapSource.COMPUTED, (), NOW)


def test_stats_group_by_direction_and_size_bucket_with_a_curve(
    client: TestClient, gaps: Env, trader: Headers
) -> None:
    gaps.reader.observations = [
        obs(size=0.0001), obs(direction=Direction.DOWN, size=0.003), obs(size=0.003, seconds=7200)
    ]  # fmt: skip
    code, body = get(
        client, trader, "/gaps/stats", group_by=["direction", "size_bucket", "direction"],
        curve="true", size_bucket=[0, 2], instrument="BTC@cme-continuous", direction=["up", "down"],
    )  # fmt: skip
    assert code == 200
    assert body["group_by"] == ["direction", "size_bucket"]
    assert [(g["key"]["direction"], g["key"]["size_bucket"]) for g in body["groups"]] == [
        ("up", 0), ("up", 2), ("down", 2),
    ]  # fmt: skip
    assert body["groups"][1]["curve"] == [{"seconds": 7200, "survival": 0.0, "at_risk": 1}]
    f, _ = gaps.reader.observation_calls[-1]
    assert f.instrument_ids == (CME_BTC.id,)
    assert f.directions == (Direction.UP, Direction.DOWN)


@pytest.mark.parametrize(
    "params",
    [{"group_by": "weather"}, {"size_bucket": 7}, {"size_bucket": -1}, {"tier": "big"}],
)
def test_bad_stats_requests(client: TestClient, gaps: Env, trader: Headers, params: Any) -> None:
    assert get(client, trader, "/gaps/stats", **params)[0] == 422
    assert get(client, trader, "/gaps/stats", instrument="NOPE@x-spot")[0] == 404


def test_stats_are_cached_per_data_version(client: TestClient, gaps: Env, trader: Headers) -> None:
    gaps.reader.observations = [obs()]
    first = get(client, trader, "/gaps/stats")[1]
    assert len(gaps.reader.observation_calls) == 1
    assert get(client, trader, "/gaps/stats")[1] == first
    assert len(gaps.reader.observation_calls) == 1
    get(client, trader, "/gaps/stats", curve="true")  # another query
    assert len(gaps.reader.observation_calls) == 2
    gaps.reader.version = (2,)
    gaps.reader.observations = [obs(), obs()]
    again = get(client, trader, "/gaps/stats")[1]
    assert len(gaps.reader.observation_calls) == 3
    assert again["groups"][0]["n"] == 2


def test_the_size_buckets_come_from_settings(
    client: TestClient, gaps: Env, trader: Headers, analysis_store: MemoryAnalysisSettingsStore
) -> None:
    analysis_store.overrides = {"gaps": {"size_buckets_pct": [0.01]}}
    gaps.reader.observations = [obs(size=0.02)]
    _, body = get(client, trader, "/gaps/stats", group_by="size_bucket")
    assert [b["label"] for b in body["size_buckets"]] == ["<1%", "≥1%"]
    assert body["groups"][0]["key"]["size_bucket"] == 1
    assert get(client, trader, "/gaps/stats", size_bucket=2)[0] == 422


def test_without_an_instrument_only_watched_markets_are_listed(
    client: TestClient, gaps: Env, trader: Headers
) -> None:
    """A hidden market's gaps (BITSTAMP stands for one) show only when it is asked for."""
    gaps.reader.rows = [
        gap_row(1, instrument_id=CME_BTC.id, formed_at=FORMED),
        gap_row(2, instrument_id=BITSTAMP.id, formed_at=FORMED),
    ]
    gaps.reader.marks = {CME_BTC.id: NOW, BITSTAMP.id: NOW}
    _, body = get(client, trader, "/gaps")
    assert [g["id"] for g in body["gaps"]] == [1]
    _, stats = get(client, trader, "/gaps/stats")
    f, _ = gaps.reader.observation_calls[-1]
    assert CME_BTC.id in f.instrument_ids
    assert BITSTAMP.id not in f.instrument_ids
    assert [w["instrument"] for w in stats["tracked_until"]] == [CME_BTC.key]
    for params in ({"instrument": BITSTAMP.key}, {"id": 2}):
        assert [g["id"] for g in get(client, trader, "/gaps", **params)[1]["gaps"]] == [2]


def test_with_nothing_watched_nothing_is_listed(
    client: TestClient, gaps: Env, trader: Headers
) -> None:
    gaps.candles._instruments = [replace(i, watched=False) for i in gaps.candles.instruments()]
    gaps.reader.rows = [gap_row(1, instrument_id=CME_BTC.id, formed_at=FORMED)]
    assert get(client, trader, "/gaps")[1]["gaps"] == []


# /gaps/reconciliation ---------------------------------------------------------------------------


def test_reconciliation_lists_every_seed_in_order(
    client: TestClient, gaps: Env, trader: Headers
) -> None:
    code, body = get(client, trader, "/gaps/reconciliation")
    assert code == 200
    assert body["instrument"] == "BTC@cme-continuous"
    assert body["tolerance_pct"] == 0.005
    assert [r["seed"]["level"] for r in body["rows"]] == [s.level_usd for s in SEED_GAPS]
    assert body["summary"] == {
        "seeds": 14, "matched": 0, "agree": 0, "disagree": 0, "no_verdict": 0, "unmatched": 14,
    }  # fmt: skip
    assert {r["reason"] for r in body["rows"]} == {"no_history"}
    assert body["rows"][10]["seed"] == {
        "reopen_date": "2024-02-12", "level": 47_770.0, "status_on_list": "filled",
        "marked_invalid": True,
    }  # fmt: skip
    assert gaps.reader.seed_calls[0][0] == CME_BTC.id


def seed_inputs_with(level: float, formed_at: datetime) -> SeedInputs:
    g = CandidateGap(
        9, GapKind.CME_SESSION, GapTier.PRIMARY, formed_at, Direction.UP, level, level + 500,
        level, "BTCH4", GapStatus.OPEN, 0.0, None, True,
    )  # fmt: skip
    return SeedInputs((g,), (), None, {datetime(2024, 2, 12, tzinfo=UTC): 3}, NOW)


def test_reconciliation_matches_within_the_tolerance_setting(
    client: TestClient, gaps: Env, trader: Headers, analysis_store: MemoryAnalysisSettingsStore
) -> None:
    sunday = datetime(2024, 2, 11, 23, tzinfo=UTC)
    gaps.reader.inputs = seed_inputs_with(47_770 * 1.01, sunday)
    _, body = get(client, trader, "/gaps/reconciliation")
    row = body["rows"][10]
    assert (row["matched"], row["reason"]) == (None, "outside_tolerance")
    assert row["seed_gap_id"] == 3
    assert body["tracked_until"] == "2026-12-21T12:00:00Z"
    analysis_store.overrides = {"gaps": {"seed_match_tolerance_pct": 0.02}}
    _, body = get(client, trader, "/gaps/reconciliation")
    row = body["rows"][10]
    assert row["matched"]["id"] == 9
    assert row["agrees"] is False  # the list says filled, the computed gap is open
    assert body["summary"]["matched"] == 1
    assert body["summary"]["disagree"] == 1
    assert body["tolerance_pct"] == 0.02


def test_reconciliation_needs_the_btc_instrument(
    client: TestClient, gaps: Env, trader: Headers
) -> None:
    app = cast(FastAPI, client.app)
    app.dependency_overrides[get_market_reader] = lambda: MemoryCandleStore([BINANCE])
    code, body = get(client, trader, "/gaps/reconciliation")
    assert code == 404
    assert "BTC@cme-continuous" in body["detail"]


def test_a_cached_response_expires() -> None:
    clock = [0.0]
    cache = StatsCache(ttl=60, clock=lambda: clock[0])
    value = GapStatsOut(
        as_of=NOW, group_by=[], size_buckets=[], tracked_until=[], untracked=0, groups=[]
    )
    cache.put("k", (1,), value)
    clock[0] = 59
    assert cache.get("k", (1,)) is value
    assert cache.get("k", (2,)) is None
    clock[0] = 61
    assert cache.get("k", (1,)) is None


def test_stats_report_untracked_gaps_per_group(
    client: TestClient, gaps: Env, trader: Headers
) -> None:
    gaps.reader.observations = [obs(), obs(tracked=False), obs(CME_ES.id, tracked=False)]
    _, body = get(client, trader, "/gaps/stats")
    assert body["untracked"] == 2
    by_inst = {g["key"]["instrument"]: g for g in body["groups"]}
    assert (by_inst["BTC@cme-continuous"]["n"], by_inst["BTC@cme-continuous"]["untracked"]) == (
        1,
        1,
    )
    assert (by_inst["ES@cme-continuous"]["n"], by_inst["ES@cme-continuous"]["untracked"]) == (0, 1)
