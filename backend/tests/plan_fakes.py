"""Fixtures for the trade planner tests: snapshots built directly, finer pivots, bars, contexts."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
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
from swellchart.planner.plans import Basis, PlanContext, PlanDraft, Price2, Skip, make_plan
from swellchart.planner.setups import Setup, detect_setups
from swellchart.settings import PriceScale, RiskSettings, WaveSettings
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


def shifted_plan(d: PlanDraft, entry: float, stop: float | None = None) -> PlanDraft:
    """`d` with its entry (and zone) and its stop (as far, unless given) moved: another trade than
    `d`'s when far enough, by the one-plan-per-trade rule."""

    def move(p: Price2, by: float) -> Price2:
        return Price2(p.perp + by, p.spot + by)

    zone = d.entry.zone
    moved = None if zone is None else (move(zone[0], entry), move(zone[1], entry))
    return replace(
        d,
        entry=replace(d.entry, price=move(d.entry.price, entry), zone=moved),
        stop=move(d.stop, entry if stop is None else stop),
    )


def btc_draft(as_of: datetime) -> PlanDraft:
    """A long plan on BTC's price scale, made at `as_of`: for a world whose candles, counts and
    plans share one time and one scale."""
    s = snapshot(Pattern.IMPULSE, Direction.UP, [90_000, 99_000, 93_600], t0=as_of - 3 * HOUR)
    setup = Setup(
        s,
        SetupType.WAVE_3,
        Side.LONG,
        EntryKind.LIMIT,
        93_438.0,
        (91_926.0, 94_500.0),
        "rule",
        90_000.0,
        "start of wave 1",
        (Zone(102_300.0, 102_900.0, ("3 = 1.618 × 1",), 2.5),),
        2,
        3,
    )
    return draft(setup, as_of=as_of, basis=Basis(0.0, as_of), last_close=95_000.0)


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


# The triangle thrust --------------------------------------------------------------------------

H, L = PivotKind.HIGH, PivotKind.LOW
TEN_HOURS = 10 * HOUR
# The long example: a downward triangle whose B-D line falls 0.1 an hour. Points 10 h apart; E is
# confirmed at T0 + 60 h. Its mirror (210 - price) is the short one.
TRIANGLE = (110.0, 100.0, 107.0, 101.0, 105.0, 102.0)
THRUST_AS_OF = T0 + 60 * HOUR
# An impulse's wave 4 (160 to 148) as a triangle, from finer pivots 2 h apart.
IMPULSE_W4 = (100.0, 130.0, 112.0, 160.0, 148.0, 150.0)
W4_LEGS = (140.0, 154.0, 144.0, 153.5, 148.0)


def triangle(
    direction: Direction = Direction.DOWN,
    prices: Sequence[float] | None = None,
    *,
    scale: PriceScale = "linear",
    **kwargs: Any,
) -> Snapshot:
    """A complete contracting triangle. `direction` is its wave A's: DOWN thrusts up."""
    if prices is None:
        prices = TRIANGLE if direction is Direction.DOWN else [210 - p for p in TRIANGLE]
    return snapshot(
        Pattern.CONTRACTING_TRIANGLE,
        direction,
        prices,
        in_progress=False,
        scale=scale,
        step=TEN_HOURS,
        **kwargs,
    )


def triangle_wave(
    pattern: Pattern, prices: Sequence[float], legs: Sequence[float], *, mirror: float | None = None
) -> tuple[Snapshot, tuple[Pivot, ...]]:
    """A count with its last wave in progress, whose last complete wave is a triangle over the
    finer pivots `legs`; `mirror` runs it the other way (mirror - price)."""
    up = mirror is None

    def flip(p: float) -> float:
        return p if mirror is None else mirror - p

    s = snapshot(
        pattern,
        Direction.UP if up else Direction.DOWN,
        [flip(p) for p in prices],
        step=TEN_HOURS,
    )
    # The triangle's first leg runs from the wave's start: down from a high, up from a low.
    kinds = (L, H) if s.points[-3].kind is H else (H, L)
    fine, _ = finer(
        s.points[-3].ts,
        [(flip(p), kinds[i % 2]) for i, p in enumerate(legs)],
        step=2 * HOUR,
    )
    return s, fine


def thrust_setups(
    s: Snapshot,
    *,
    fine: Sequence[Pivot] = (),
    rows: pl.DataFrame | None = None,
    as_of: datetime | None = THRUST_AS_OF,
    last_close: float = 103.0,
    tick: float = 0.01,
    settings: WaveSettings | None = None,
) -> list[Setup]:
    found = detect_setups(
        s,
        finer=fine,
        finer_provisional=None,
        bars=bars([]) if rows is None else rows,
        last_close=last_close,
        atr=None,
        tick=tick,
        settings=settings or WaveSettings(),
        as_of=as_of,
    )
    return [x for x in found if x.setup_type is SetupType.TRIANGLE_THRUST]


def thrust_setup(direction: Direction = Direction.DOWN, **kwargs: Any) -> Setup:
    """The long example's setup, or with `Direction.UP` the short one's."""
    last = 103.0 if direction is Direction.DOWN else 107.0
    s = triangle(direction, **kwargs)
    (found,) = thrust_setups(s, last_close=last)
    return found


def thrust_context(**overrides: Any) -> PlanContext:
    values: dict[str, Any] = {"as_of": THRUST_AS_OF, "last_close": 103.0}
    values.update(overrides)
    values.setdefault("basis", Basis(0.0, values["as_of"]))
    return context(**values)


def thrust_draft(setup: Setup | None = None, **ctx: Any) -> PlanDraft:
    return draft(setup or thrust_setup(), **{"as_of": THRUST_AS_OF, "last_close": 103.0, **ctx})
