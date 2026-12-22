"""Fakes for the backtester tests: price paths as 1m bars, replay sources over the memory stores,
chunk jobs, plan drafts and a scripted `plans` step."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import polars as pl

from swellchart.backtest.model import ChunkJob, ChunkSpec
from swellchart.backtest.sources import ReplaySources
from swellchart.data.exchanges import FundingRate
from swellchart.data.frame import CANDLE_SCHEMA, Instrument
from swellchart.data.history import OneMinuteHistory
from swellchart.data.timeframes import DURATION, POLARS_EVERY
from swellchart.domain import (
    Degree,
    Direction,
    EntryKind,
    GapKind,
    GapTier,
    Pattern,
    SetupType,
    Side,
    Timeframe,
)
from swellchart.pipeline import BarClose
from swellchart.planner.exchange import RiskTier
from swellchart.planner.plans import (
    Basis,
    PlanDraft,
    PlanEntry,
    PlanSizing,
    PlanTarget,
    Price2,
    ScenarioRef,
)
from swellchart.planner.store import MemoryPlanStore
from swellchart.settings import AnalysisSettings, UserSettings
from swellchart.waves.refs import RawGap
from tests.archive_fakes import MemoryArchiveStore, MemoryStorage
from tests.crypto_fakes import MemoryPerpStore
from tests.data_fakes import BINANCE, BYBIT, MemoryCandleStore

ALICE = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
_MINUTE = timedelta(minutes=1)


def minutes_from_path(
    start: datetime, prices: Sequence[float], *, spike_at: Sequence[int] = ()
) -> pl.DataFrame:
    """One 1m bar per step of the path: o = p[i], c = p[i+1], h and l their extremes."""
    n = len(prices) - 1
    return pl.DataFrame(
        {
            "ts_open": [start + i * _MINUTE for i in range(n)],
            "o": [float(prices[i]) for i in range(n)],
            "h": [float(max(prices[i], prices[i + 1])) for i in range(n)],
            "l": [float(min(prices[i], prices[i + 1])) for i in range(n)],
            "c": [float(prices[i + 1]) for i in range(n)],
            "v": [1.0] * n,
            "contract_symbol": [None] * n,
            "is_spike": [i in set(spike_at) for i in range(n)],
        },
        schema=CANDLE_SCHEMA,
    )


def _leg(a: float, b: float, steps: int) -> list[float]:
    return [a + (b - a) * i / steps for i in range(1, steps + 1)]


def minutes_of_bars(bars: pl.DataFrame, tf: Timeframe) -> pl.DataFrame:
    """Each bar as minutes: open, one extreme at 1/3, the other at 2/3, close (low first when the
    bar closed up)."""
    n = int(DURATION[tf] / _MINUTE)
    third = n // 3
    frames = []
    for ts, o, h, low, c in bars.select("ts_open", "o", "h", "l", "c").iter_rows():
        first, second = (low, h) if c >= o else (h, low)
        path = [o, *_leg(o, first, third), *_leg(first, second, third)]
        path += _leg(second, c, n - 2 * third)
        frames.append(minutes_from_path(ts, path))
    return pl.concat(frames)


def bars_from_minutes(minutes: pl.DataFrame, tf: Timeframe) -> pl.DataFrame:
    return (
        minutes.sort("ts_open")
        .group_by_dynamic("ts_open", every=POLARS_EVERY[tf])
        .agg(
            pl.col("o").first(),
            pl.col("h").max(),
            pl.col("l").min(),
            pl.col("c").last(),
            pl.col("v").sum(),
            pl.col("contract_symbol").first(),
            pl.col("is_spike").all(),
        )
        .cast(CANDLE_SCHEMA)  # type: ignore[arg-type]
    )


def shifted(frame: pl.DataFrame, by: float) -> pl.DataFrame:
    return frame.with_columns([pl.col(c) + by for c in ("o", "h", "l", "c")])


class ListGapSource:
    def __init__(self, gaps: Sequence[RawGap] = ()) -> None:
        self.gaps = list(gaps)

    def raw_gaps(
        self,
        wave_id: int,
        cme_ids: Sequence[int],
        fvg_tfs: Sequence[Timeframe],
        start: datetime,
        end: datetime,
    ) -> list[RawGap]:
        session = (GapKind.CME_SESSION, GapKind.MAINTENANCE)
        return sorted(
            (
                g
                for g in self.gaps
                if g.formed_at < end
                and (g.filled_at is None or g.filled_at > start)
                and (
                    (g.instrument_id in cme_ids and g.kind in session and g.tier is GapTier.PRIMARY)
                    or (g.instrument_id == wave_id and g.kind is GapKind.FVG and g.tf in fvg_tfs)
                )
            ),
            key=lambda g: g.gap_id,
        )


def sources(
    candles: MemoryCandleStore,
    *,
    gaps: Sequence[RawGap] = (),
    funding: Mapping[int, Sequence[FundingRate]] | None = None,
    tiers: Sequence[RiskTier] = (),
) -> ReplaySources:
    archive = MemoryArchiveStore(candles)
    perps = MemoryPerpStore(keys={BYBIT.key: BYBIT.id}, tiers={BYBIT.id: tuple(tiers)})
    for instrument_id, rates in (funding or {}).items():
        perps.upsert_funding(instrument_id, list(rates))
    return ReplaySources(
        candles,
        archive,
        OneMinuteHistory(archive, MemoryStorage(), cached_months=1),
        ListGapSource(gaps),
        perps,
    )


def job(
    *,
    record_start: datetime,
    record_end: datetime,
    warmup_days: int = 0,
    runout_days: int = 0,
    timeframes: Sequence[str] = ("1h",),
    user: uuid.UUID = ALICE,
    equity: float = 10_000,
    analysis: Mapping[str, Any] | None = None,
    wave: Instrument = BINANCE,
    perp: Instrument = BYBIT,
    **risk: Any,
) -> ChunkJob:
    overrides: dict[str, Any] = {
        "data": {"timeframes": list(timeframes)},
        "backtest": {"warmup_days": warmup_days, "runout_days": runout_days},
        **(analysis or {}),
    }
    if analysis and "data" in analysis:
        overrides["data"] = {"timeframes": list(timeframes), **analysis["data"]}
    settings = AnalysisSettings.from_overrides(overrides)
    user_settings = UserSettings.from_overrides({"risk": {"account_equity_usd": equity, **risk}})
    return ChunkJob(
        1,
        user,
        ChunkSpec(
            record_start.year,
            record_start,
            record_end,
            record_start - timedelta(days=warmup_days),
        ),
        wave.key,
        perp.key,
        settings.model_dump(mode="json"),
        user_settings.model_dump(mode="json"),
        4096,
    )


def draft(
    as_of: datetime,
    *,
    side: Side = Side.LONG,
    entry: float = 100.0,
    stop: float = 95.0,
    target: float = 112.0,
    kind: EntryKind = EntryKind.LIMIT,
    expires_at: datetime | None = None,
    scenario_id: str = "s1",
    setup: SetupType = SetupType.WAVE_3,
    confidence: float = 0.6,
    qty: float = 1.0,
) -> PlanDraft:
    """A draft with neutral values; prices are perpetual prices (spot is 10 below)."""

    def pair(p: float) -> Price2:
        return Price2(p, p - 10)

    sizing = PlanSizing(
        qty=qty,
        notional_usd=qty * entry,
        leverage=1,
        margin_usd=qty * entry,
        margin_budget_usd=1000,
        liquidation_price=1,
        maintenance_margin_rate=0.005,
        risk_tier=1,
        risk_usd=qty * abs(entry - stop),
        risk_pct=0.01,
        requested_risk_pct=0.01,
        equity_usd=10_000,
        fees_usd=0,
        funding_rate=0,
        funding_interval_hours=8,
        holding_hours=8,
        funding_estimate_usd=0,
        limits=(),
    )
    ref = ScenarioRef(
        scenario_id,
        as_of,
        Timeframe.H1,
        Degree.MINOR,
        Pattern.IMPULSE,
        Direction.UP if side is Side.LONG else Direction.DOWN,
        "in wave 3",
        1,
        confidence,
        1.0,
    )
    return PlanDraft(
        instrument_id=BYBIT.id,
        instrument=BYBIT.key,
        analysis_instrument_id=BINANCE.id,
        analysis_instrument=BINANCE.key,
        timeframe=Timeframe.H1,
        as_of=as_of,
        scenario=ref,
        setup_type=setup,
        side=side,
        counter_trend=False,
        entry=PlanEntry(kind, pair(entry), None, "test"),
        stop=pair(stop),
        invalidation=pair(stop),
        invalidation_rule="test",
        targets=(PlanTarget(pair(target), pair(target), ("x",), 1.0, (), 2.0),),
        rr_tp1=2.0,
        sizing=sizing,
        basis=Basis(10.0, as_of),
        warnings=(),
        entry_wave=None,
        traded_wave=None,
        expires_at=expires_at or as_of + timedelta(days=1),
        armed_on_creation=False,
    )


@dataclass
class ScriptedPlans:
    """A `plans` step that inserts the drafts scripted for a bar's as_of."""

    drafts: Mapping[datetime, Sequence[PlanDraft]]
    store: MemoryPlanStore
    user: uuid.UUID = ALICE
    name: str = "plans"

    def __call__(self, bar: BarClose) -> None:
        found = self.drafts.get(bar.as_of)
        if found:
            self.store.apply(self.user, [], found, bar.as_of, None)
