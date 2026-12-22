"""Fixtures for the trade planner tests: snapshots built directly, finer pivots, bars, contexts."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import polars as pl

from swellchart.domain import (
    Degree,
    Direction,
    EntryKind,
    InvalidationTrigger,
    Pattern,
    PivotKind,
    ScenarioStatus,
    Sensitivity,
    SetupType,
    Side,
    Timeframe,
)
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP
from swellchart.planner.plans import Basis, PlanContext, PlanDraft, Skip, make_plan
from swellchart.planner.setups import Setup
from swellchart.settings import PriceScale, RiskSettings
from swellchart.swings.model import Pivot
from swellchart.waves.model import WaveCount
from swellchart.waves.position import Zone, hard_level
from swellchart.waves.refs import GapRef
from swellchart.waves.snapshot import Snapshot
from tests.data_fakes import BINANCE, BYBIT

T0 = datetime(2026, 12, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)


def snapshot(
    pattern: Pattern,
    direction: Direction,
    prices: Sequence[float],
    *,
    in_progress: bool = True,
    tf: Timeframe = Timeframe.H1,
    rank: int | None = 1,
    confidence: float = 0.6,
    status: ScenarioStatus = ScenarioStatus.ACTIVE,
    degree: Degree = Degree.MINOR,
    sensitivity: Sensitivity = Sensitivity.COARSE,
    scale: PriceScale = "linear",
    targets: Sequence[Zone] = (),
    gaps_beyond: Sequence[GapRef] = (),
    current: bool = True,
    t0: datetime = T0,
    step: timedelta = HOUR,
    scenario_id: str = "BTCUSDT@binance-spot:1h:1",
    as_of: datetime | None = None,
    parent_id: str | None = None,
) -> Snapshot:
    """A count whose points alternate kinds and are confirmed one step after their bar; the last
    is provisional when `in_progress`."""
    kind = PivotKind.LOW if direction is Direction.UP else PivotKind.HIGH
    points: list[Pivot] = []
    for i, price in enumerate(prices):
        ts = t0 + i * step
        last = i == len(prices) - 1
        confirmed = None if last and in_progress else ts + step
        points.append(Pivot(ts, float(price), kind, confirmed))
        kind = PivotKind.HIGH if kind is PivotKind.LOW else PivotKind.LOW
    count = WaveCount(pattern, direction, tuple(points), scale, in_progress)
    level = hard_level(count)
    return Snapshot(
        id=scenario_id,
        as_of=as_of or points[-1].ts + step,
        instrument_id=BINANCE.id,
        instrument=BINANCE.key,
        timeframe=tf,
        sensitivity=sensitivity,
        degree=degree,
        scale=scale,
        pattern=pattern,
        direction=direction,
        points=tuple(points),
        in_progress=in_progress,
        subwave=None,
        position="",
        status=status,
        rank=rank,
        score=1.0,
        relative_confidence=confidence,
        breakdown={},
        pending=(),
        invalidation=level,
        trigger=InvalidationTrigger.TRADE_THROUGH,
        soft=None,
        soft_crossed=False,
        targets=tuple(targets),
        targets_hit=0,
        engine_version="test",
        settings_hash="test",
        current=current,
        parent_id=parent_id,
        gaps_beyond=tuple(gaps_beyond),
    )


def finer(
    start_ts: datetime,
    legs: Sequence[tuple[float, PivotKind]],
    provisional: tuple[float, PivotKind] | None = None,
    *,
    step: timedelta = timedelta(minutes=10),
) -> tuple[tuple[Pivot, ...], Pivot | None]:
    """Finer pivots after `start_ts`, each confirmed one step after its bar, and an optional
    provisional one."""
    pivots = tuple(
        Pivot(start_ts + (i + 1) * step, float(p), k, start_ts + (i + 2) * step)
        for i, (p, k) in enumerate(legs)
    )
    prov = None
    if provisional is not None:
        prov = Pivot(start_ts + (len(legs) + 1) * step, float(provisional[0]), provisional[1], None)
    return pivots, prov


def bars(
    rows: Sequence[tuple[float, float, float, float]],
    *,
    t0: datetime = T0,
    step: timedelta = HOUR,
    spikes: Sequence[int] = (),
) -> pl.DataFrame:
    """Candles from (o, h, l, c) rows, one `step` apart."""
    return pl.DataFrame(
        {
            "ts_open": [t0 + i * step for i in range(len(rows))],
            "o": [r[0] for r in rows],
            "h": [r[1] for r in rows],
            "l": [r[2] for r in rows],
            "c": [r[3] for r in rows],
            "v": [1.0] * len(rows),
            "is_spike": [i in spikes for i in range(len(rows))],
        },
        schema={
            "ts_open": pl.Datetime("us", "UTC"),
            "o": pl.Float64,
            "h": pl.Float64,
            "l": pl.Float64,
            "c": pl.Float64,
            "v": pl.Float64,
            "is_spike": pl.Boolean,
        },
    )


def flat_rows(price: float, n: int) -> list[tuple[float, float, float, float]]:
    return [(price, price, price, price)] * n


def minutes(prices: Sequence[float], end: datetime, *, spikes: Sequence[int] = ()) -> pl.DataFrame:
    """1m candles closing at `prices`, the last one's minute ending at `end`."""
    start = end - timedelta(minutes=len(prices))
    return bars([(p, p, p, p) for p in prices], t0=start, step=timedelta(minutes=1), spikes=spikes)


def risk(**overrides: Any) -> RiskSettings:
    return RiskSettings(**overrides)


def context(**overrides: Any) -> PlanContext:
    values: dict[str, Any] = {
        "analysis": BINANCE,
        "perp": BYBIT,
        "spec": BYBIT_BTCUSDT_PERP,
        "timeframe": Timeframe.H1,
        "as_of": T0 + 40 * HOUR,
        "basis": Basis(0.0, T0 + 40 * HOUR),
        "atr": None,
        "last_close": 100.0,
        "funding_rate": 0.0001,
        "parent": (),
        "conflicts": (),
    }
    values.update(overrides)
    return PlanContext(**values)


TICK = Decimal("0.1")


def long_setup(
    *,
    confidence: float = 0.6,
    entry: float = 103.82,
    stop_level: float = 100.0,
    zones: tuple[Zone, ...] = (Zone(113.82, 114.5, ("3 = 1 × 1",), 1.0),),
    kind: EntryKind = EntryKind.LIMIT,
    gaps: tuple[GapRef, ...] = (),
) -> Setup:
    s = snapshot(
        Pattern.IMPULSE, Direction.UP, [100, 110, 104], confidence=confidence, gaps_beyond=gaps
    )
    return Setup(
        s,
        SetupType.WAVE_3,
        Side.LONG,
        kind,
        entry,
        (102.14, 105.0) if kind is EntryKind.LIMIT else None,
        "rule",
        stop_level,
        "start of wave 1",
        zones,
        2 if kind is EntryKind.LIMIT else None,
        3,
    )


def plan(setup: Setup | None = None, **ctx: object) -> PlanDraft | Skip:
    return make_plan(setup or long_setup(), risk(account_equity_usd=10_000), 10_000, context(**ctx))


def draft(setup: Setup | None = None, **ctx: object) -> PlanDraft:
    result = plan(setup, **ctx)
    assert isinstance(result, PlanDraft), result
    return result


class FakeScenarios:
    """The two `ScenarioStore` reads the plans step makes."""

    def __init__(self) -> None:
        self.current: list[Snapshot] = []
        self.by_id: dict[str, Snapshot] = {}
        self.gets: list[str] = []
        self.requested: list[tuple[Timeframe, ...]] = []

    def set(self, *current: Snapshot, ended: Sequence[Snapshot] = ()) -> None:
        self.current = list(current)
        self.by_id = {s.id: s for s in [*current, *ended]}

    def list_current(
        self, instrument_id: int, instrument: str, tfs: Sequence[Timeframe]
    ) -> list[Snapshot]:
        self.requested.append(tuple(tfs))
        return [s for s in self.current if s.timeframe in tfs]

    def get(self, scenario_id: str) -> Snapshot | None:
        self.gets.append(scenario_id)
        return self.by_id.get(scenario_id)
