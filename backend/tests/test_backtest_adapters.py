"""The replay's stores and readers: they forget only what no step asks for again, and they answer
as of the bar being replayed."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.backtest.adapters import (
    FixedUserSettings,
    GapTimeline,
    ReplayGaps,
    ReplayNestReader,
    ReplayPerps,
    ReplayPivotStore,
    ReplayScenarioStore,
)
from swellchart.backtest.market import ReplayMarket
from swellchart.data.exchanges import FundingRate
from swellchart.data.step import BarData
from swellchart.data.timeframes import DURATION
from swellchart.domain import Direction, GapKind, GapTier, Pattern, ScenarioStatus, Timeframe
from swellchart.pipeline import BarClose
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP
from swellchart.settings import AnalysisSettings
from swellchart.swings.step import DetectSwings
from swellchart.swings.store import MemoryPivotStore
from swellchart.waves.lifecycle import RECENT_BARS, HeadRow
from swellchart.waves.nest_store import MemoryNestReader, cme_basis, open_at
from swellchart.waves.refs import RawGap
from swellchart.waves.synthetic import SyntheticSpec, generate
from tests.backtest_fakes import minutes_from_path, sources
from tests.data_fakes import BINANCE, BYBIT, CME_BTC, MemoryCandleStore
from tests.plan_fakes import snapshot

H = timedelta(hours=1)
T0 = datetime(2024, 1, 1, tzinfo=UTC)


def gap(i: int, formed: int, filled: int | None, **kw: object) -> RawGap:
    values: dict[str, object] = {
        "gap_id": i,
        "instrument_id": BINANCE.id,
        "kind": GapKind.FVG,
        "tier": GapTier.PRIMARY,
        "tf": Timeframe.H1,
        "formed_at": T0 + formed * H,
        "filled_at": None if filled is None else T0 + filled * H,
        "fill_target": 100.0,
        "zone_low": 99.0,
        "zone_high": 101.0,
    }
    return RawGap(**{**values, **kw})  # type: ignore[arg-type]


@settings(max_examples=200, deadline=None)
@given(
    st.lists(st.tuples(st.integers(0, 30), st.none() | st.integers(0, 40)), max_size=15),
    st.lists(st.integers(0, 40), min_size=1, max_size=15),
)
def test_the_gap_timeline_equals_the_live_rule(
    spans: list[tuple[int, int | None]], times: list[int]
) -> None:
    gaps = [gap(i, formed, filled) for i, (formed, filled) in enumerate(spans)]
    timeline = GapTimeline(gaps)
    for t in sorted(times):
        as_of = T0 + t * H
        timeline.advance(as_of)
        assert set(timeline.active) == {g.gap_id for g in gaps if open_at(g, as_of)}
    reader = ReplayGaps(timeline)
    assert reader.open_gap_ids([g.gap_id for g in gaps]) == set(timeline.active)


def test_the_gap_timeline_cannot_go_back() -> None:
    timeline = GapTimeline([])
    timeline.advance(T0)
    with pytest.raises(ValueError, match="cannot go back"):
        timeline.advance(T0 - H)


def market_at(as_of: datetime) -> ReplayMarket:
    store = MemoryCandleStore()
    store.upsert(BINANCE.id, Timeframe.M1, minutes_from_path(as_of - H, [100.0] * 61))
    store.upsert(CME_BTC.id, Timeframe.M1, minutes_from_path(as_of - H, [130.0] * 61))
    s = AnalysisSettings.from_overrides({"data": {"timeframes": ["1h"]}})
    market = ReplayMarket.load(
        sources(store), s, BINANCE, BYBIT, [CME_BTC], minute_start=as_of - 2 * H, end=as_of
    )
    market.advance(as_of)
    return market


def put(
    store: ReplayScenarioStore, scenario_id: str, *, current: bool, left: datetime | None
) -> None:
    snap = snapshot(
        Pattern.IMPULSE, Direction.UP, [1, 2, 1.5], scenario_id=scenario_id, current=current
    )
    store.snapshots[(snap.id, snap.as_of)] = snap
    store.snapshots[(snap.id, snap.as_of - H)] = snap
    store.heads[snap.id] = HeadRow(
        snap.id,
        ScenarioStatus.ACTIVE if current else ScenarioStatus.INVALIDATED,
        1 if current else None,
        current,
        snap.as_of,
        snap.as_of,
        "f",
        left,
    )
    store.series[snap.id] = (BINANCE.id, Timeframe.H1)


def test_compaction_keeps_current_and_recently_departed_heads() -> None:
    store = ReplayScenarioStore()
    now = T0 + 1000 * H
    put(store, "current", current=True, left=None)
    put(store, "recent", current=False, left=now - 10 * H)
    put(store, "old", current=False, left=now - (RECENT_BARS + 2) * H)
    before = store.list_current(BINANCE.id, BINANCE.key, [Timeframe.H1])
    store.compact(now)
    assert set(store.heads) == {"current", "recent"}
    assert set(store.series) == {"current", "recent"}
    assert len(store.snapshots) == 2
    assert store.list_current(BINANCE.id, BINANCE.key, [Timeframe.H1]) == before
    assert store.get("recent") is not None
    assert store.get("old") is None


def test_the_nest_reader_is_the_memory_one_with_the_gaps_and_basis_as_of_the_bar() -> None:
    as_of = T0 + 10 * H
    market = market_at(as_of)
    gaps = [gap(1, 1, None), gap(2, 2, 5), gap(3, 20, None)]
    store = ReplayScenarioStore()
    put(store, "s", current=True, left=None)
    reader = ReplayNestReader(store, market, GapTimeline(gaps), [CME_BTC])
    s = AnalysisSettings.from_overrides({"data": {"timeframes": ["15m", "1h", "4h"]}})
    got = reader.load(BINANCE, Timeframe.M15, as_of, s)
    basis = cme_basis(market, CME_BTC, BINANCE, as_of)
    assert basis == 30
    expected = MemoryNestReader(store, gaps, [CME_BTC.id], {CME_BTC.id: basis}).load(
        BINANCE, Timeframe.M15, as_of, s
    )
    assert got == expected
    assert [g.gap_id for g in got.gaps] == [1]


def test_the_perp_reader_quotes_the_last_settlement_at_the_horizon() -> None:
    market = market_at(T0 + 24 * H)
    rates = [FundingRate(T0 + 8 * H, 0.0001), FundingRate(T0 + 32 * H, 0.0002)]
    perps = ReplayPerps(BYBIT.key, BYBIT_BTCUSDT_PERP.risk_tiers, rates, 8, market)
    facts = perps.perp_facts(BYBIT.key)
    assert facts.quote is not None
    assert facts.quote.quote.funding_rate == 0.0001
    assert facts.quote.fetched_at == market.horizon
    stale = ReplayPerps(BYBIT.key, (), [FundingRate(T0, 0.0001)], 8, market)
    assert stale.perp_facts(BYBIT.key).quote is None  # older than two intervals
    with pytest.raises(KeyError):
        perps.perp_facts("ETH")


def test_settings_are_only_the_runs_users_own() -> None:
    user = uuid.uuid4()
    store = FixedUserSettings(user, {"risk": {"max_leverage": 4}})
    got = store.load_overrides(user)
    got["risk"]["max_leverage"] = 99
    assert store.load_overrides(user) == {"risk": {"max_leverage": 4}}
    with pytest.raises(PermissionError):
        store.load_overrides(uuid.uuid4())
    with pytest.raises(PermissionError):
        store.change_overrides(user, lambda stored: stored)


def test_pruned_pivots_give_the_same_swings() -> None:
    wave = generate(SyntheticSpec(timeframe=Timeframe.H1, bars=300, depth=2, seed=1))
    bars = wave.bars
    s = AnalysisSettings.from_overrides({"data": {"analysis_lookback_bars": 100}})

    def run(store: MemoryPivotStore, prune: bool) -> list[object]:
        candles = MemoryCandleStore()
        candles.upsert(BINANCE.id, Timeframe.H1, bars)
        out: list[object] = []
        for i in range(120, bars.height):
            as_of = bars["ts_open"][i] + DURATION[Timeframe.H1]
            window = bars.slice(max(0, i - 99), min(i + 1, 100))
            step = DetectSwings(store, candles)
            bar = BarClose(
                BINANCE.key,
                Timeframe.H1,
                as_of,
                s,
                {"data": BarData(BINANCE, Timeframe.H1, window)},
            )
            out.append(step(bar))
            if prune and i % 20 == 0:
                assert isinstance(store, ReplayPivotStore)
                store.prune(as_of, 100)
        return out

    assert run(ReplayPivotStore(), True) == run(MemoryPivotStore(), False)
