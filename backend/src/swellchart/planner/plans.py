"""One user's trade plan from a detected setup (spec: Trade planner › Filters, Stop, Size,
leverage and liquidation, Plan card).

Pure and deterministic: no I/O, no clock. Levels come from the analysed series (spot) and are
converted to the perpetual with the current basis; both prices are kept. The perpetual's prices are
the ones the user trades, the spot ones are approximate equivalents for the chart.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Literal

import polars as pl

from swellchart.data.frame import Instrument
from swellchart.data.timeframes import DURATION
from swellchart.domain import Degree, Direction, EntryKind, Pattern, SetupType, Side, Timeframe
from swellchart.indicators import atr as atr_series
from swellchart.planner.exchange import PerpSpec
from swellchart.planner.line import MovingEntry
from swellchart.planner.setups import Setup
from swellchart.planner.sizing import (
    SizingError,
    SizingInputs,
    SizingResult,
    funding_estimate,
    liquidation_price,
    per_unit_cost,
    size_position,
    stop_price,
)
from swellchart.settings import RiskSettings
from swellchart.waves.position import Level
from swellchart.waves.refs import GapLevel
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.targets import gaps_beyond
from swellchart.waves.trees import Conflict, next_move

BASIS_WINDOW = timedelta(minutes=60)
_MINUTE = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class Basis:
    value: float  # perpetual close minus analysed-series close, the same minute
    at: datetime  # that minute's close time


def _clean(frame: pl.DataFrame) -> pl.DataFrame:
    if "is_spike" in frame.columns:
        return frame.filter(~pl.col("is_spike").fill_null(False))
    return frame


def perp_basis(perp: pl.DataFrame, spot: pl.DataFrame) -> Basis | None:
    """The newest minute both series have (spike minutes left out): perpetual close minus spot
    close. None without a common minute."""
    joined = (
        _clean(perp)
        .select("ts_open", pl.col("c").alias("perp"))
        .join(_clean(spot).select("ts_open", pl.col("c").alias("spot")), on="ts_open", how="inner")
        .sort("ts_open")
    )
    if joined.is_empty():
        return None
    row = joined.row(-1, named=True)
    return Basis(float(row["perp"]) - float(row["spot"]), row["ts_open"] + _MINUTE)


def atr_value(bars: pl.DataFrame, period: int) -> float | None:
    """The last ATR of the non-spike bars; None while there are too few of them."""
    clean = _clean(bars)
    if clean.height == 0:
        return None
    last = atr_series(clean, period).drop_nulls()
    return float(last[-1]) if len(last) else None


def to_tick(x: float, tick: Decimal, mode: Literal["nearest", "up", "down"]) -> float:
    """`x` on the tick grid. Never `round(x, 1)`: the grid is decimal, floats are not."""
    v = x / float(tick)
    if mode == "up":
        n = math.ceil(v - 1e-9)
    elif mode == "down":
        n = math.floor(v + 1e-9)
    else:
        n = math.floor(v + 0.5)
    return float(Decimal(n) * tick)


def net_reward_to_risk(
    entry: float, stop: float, target: float, fee: float, slippage: float
) -> float:
    """Reward over risk net of costs: risk adds #7's per-unit cost of a trade stopped out; reward
    subtracts the entry fee and the exit fee plus slippage at the target."""
    risk = abs(entry - stop) + per_unit_cost(entry, stop, fee, slippage)
    reward = abs(target - entry) - (fee * entry + (fee + slippage) * target)
    return reward / risk


@dataclass(frozen=True, slots=True)
class Price2:
    perp: float
    spot: float  # the analysed series' equivalent (perp - basis), approximate


@dataclass(frozen=True, slots=True)
class PlanEntry:
    kind: EntryKind
    price: Price2
    zone: tuple[Price2, Price2] | None
    rule: str
    # An entry that moves every bar (the triangle thrust): `price` is then the level of one bar,
    # `draft_at` gives another bar's.
    moving: MovingEntry | None = None


@dataclass(frozen=True, slots=True)
class PlanTarget:
    low: Price2
    high: Price2
    basis: tuple[str, ...]
    strength: float
    confluence: tuple[str, ...]
    rr: float  # net reward-to-risk to the zone's near edge


@dataclass(frozen=True, slots=True)
class PlanWarning:
    code: str
    message: str


class PlanWarningCode(StrEnum):
    GAP_BEYOND_INVALIDATION = "gap_beyond_invalidation"
    CONFLICTING_TIMEFRAME = "conflicting_timeframe"
    COUNTER_TREND = "counter_trend"
    # Added when a plan is read, from the member's Bybit account (`account.plan_checks`).
    ACCOUNT_NOT_ISOLATED = "account_not_isolated"
    POSITION_NO_STOP = "position_no_stop"
    POSITION_STOP_DIFFERS = "position_stop_differs"
    POSITION_SIZE_RISKS_MORE = "position_size_risks_more"
    POSITION_AUTO_MARGIN = "position_auto_margin"
    # #7's sizing warnings (risk_reduced, funding_rate_assumed) are passed through.


@dataclass(frozen=True, slots=True)
class PlanSizing:
    """`SizingResult` without its echoes of the inputs, in plain types."""

    qty: float
    notional_usd: float
    leverage: float
    margin_usd: float
    margin_budget_usd: float
    liquidation_price: float
    maintenance_margin_rate: float
    risk_tier: int
    risk_usd: float
    risk_pct: float
    requested_risk_pct: float
    equity_usd: float
    fees_usd: float
    funding_rate: float
    funding_interval_hours: float
    holding_hours: float
    funding_estimate_usd: float
    limits: tuple[str, ...]

    @classmethod
    def of(cls, r: SizingResult) -> PlanSizing:
        return cls(
            qty=r.qty,
            notional_usd=r.notional_usd,
            leverage=r.leverage,
            margin_usd=r.margin_usd,
            margin_budget_usd=r.margin_budget_usd,
            liquidation_price=r.liquidation_price,
            maintenance_margin_rate=r.maintenance_margin_rate,
            risk_tier=r.risk_tier,
            risk_usd=r.risk_usd,
            risk_pct=r.risk_pct,
            requested_risk_pct=r.requested_risk_pct,
            equity_usd=r.equity_usd,
            fees_usd=r.fees_usd,
            funding_rate=r.funding_rate,
            funding_interval_hours=r.funding_interval_hours,
            holding_hours=r.holding_hours,
            funding_estimate_usd=r.funding_estimate_usd,
            limits=tuple(limit.value for limit in r.limits),
        )


@dataclass(frozen=True, slots=True)
class ScenarioRef:
    id: str
    as_of: datetime
    timeframe: Timeframe
    degree: Degree
    pattern: Pattern
    direction: Direction
    position: str
    rank: int | None
    relative_confidence: float
    score: float
    # What made the count, so a calibration is only shown for one it was fitted for. None on
    # plans stored before these were kept.
    engine_version: str | None = None
    settings_hash: str | None = None


@dataclass(frozen=True, slots=True)
class PlanDraft:
    instrument_id: int
    instrument: str  # the perpetual's key
    analysis_instrument_id: int
    analysis_instrument: str  # the wave series' key
    timeframe: Timeframe
    as_of: datetime
    scenario: ScenarioRef
    setup_type: SetupType
    side: Side
    counter_trend: bool
    entry: PlanEntry
    stop: Price2
    invalidation: Price2
    invalidation_rule: str
    targets: tuple[PlanTarget, ...]
    rr_tp1: float
    sizing: PlanSizing
    basis: Basis
    warnings: tuple[PlanWarning, ...]
    entry_wave: int | None
    traded_wave: int | None
    expires_at: datetime
    armed_on_creation: bool


@dataclass(frozen=True, slots=True)
class PlanContext:
    """What one bar close gives every user's plans."""

    analysis: Instrument
    perp: Instrument
    spec: PerpSpec
    timeframe: Timeframe
    as_of: datetime
    basis: Basis
    atr: float | None
    last_close: float  # the analysed series' last non-spike close
    funding_rate: float | None
    parent: tuple[Snapshot, ...]  # current, non-terminal counts of the parent timeframe
    conflicts: tuple[Conflict, ...]
    # The gaps open as of `as_of`, comparable with the analysed series' prices, and the distance
    # (`waves.invalidation_gap_warning_pct`) within which one beyond a plan's stop is warned about.
    gap_levels: tuple[GapLevel, ...] = ()
    gap_warning_pct: float = 0.0
    # Ids of those gaps still open now; one that is not in it is dropped from the warnings.
    # None: every gap in `gap_levels` counts as open.
    open_gaps: frozenset[int] | None = None


@dataclass(frozen=True, slots=True)
class Skip:
    setup: Setup
    # confidence | opposing | stop_invalid | stop_side | no_targets | reward_to_risk, or a
    # SizingErrorCode value. From the plans step: no_basis (no perpetual basis at this bar),
    # no_follower, invalid_settings, no_equity, same_trade (the member already has a plan for it)
    reason: str


_EPS = 1e-9  # shares are sums of floats


@dataclass(frozen=True, slots=True)
class Opposition:
    share: float  # of the parent timeframe's likelihood, 0 to 1
    leading: Snapshot  # the best-ranked count against the plan


def opposing(parent: Sequence[Snapshot], side: Side, limit: float) -> Opposition | None:
    """What stands against `side` one timeframe up, when it holds more than `limit` of that
    timeframe's likelihood. No single count can: about 20 share it."""
    against = Direction.DOWN if side is Side.LONG else Direction.UP
    total = math.fsum(s.relative_confidence for s in parent)
    mine = [s for s in parent if next_move(s) is against]
    if not mine or total <= 0:
        return None
    share = math.fsum(s.relative_confidence for s in mine) / total
    if share <= limit + _EPS:
        return None
    leading = min(mine, key=lambda p: (p.rank if p.rank is not None else 1 << 30, p.id))
    return Opposition(share, leading)


def _pair(perp: float, basis: float) -> Price2:
    return Price2(perp, perp - basis)


def make_plan(
    setup: Setup, risk: RiskSettings, equity: float, ctx: PlanContext
) -> PlanDraft | Skip:
    s = setup.scenario
    side = setup.side
    long = side is Side.LONG
    b = ctx.basis.value
    tick = ctx.spec.tick_size

    if s.relative_confidence < risk.min_relative_confidence - _EPS:
        return Skip(setup, "confidence")
    opp = opposing(ctx.parent, side, risk.max_opposing_confidence)
    if opp is not None and not risk.propose_counter_trend:
        return Skip(setup, "opposing")

    mode: Literal["nearest", "up", "down"] = (
        "nearest" if setup.entry_kind is EntryKind.LIMIT else ("up" if long else "down")
    )
    entry_perp = to_tick(setup.entry + b, tick, mode)
    zone: tuple[Price2, Price2] | None = None
    if setup.entry_zone is not None:
        lo, hi = (to_tick(p + b, tick, "nearest") for p in setup.entry_zone)
        zone = (_pair(lo, b), _pair(hi, b))
    inv = Price2(setup.stop_level + b, setup.stop_level)
    try:
        stop_perp = stop_price(
            side,
            inv.perp,
            ctx.atr or 0.0,
            atr_multiple=risk.stop_buffer_atr_multiple,
            min_pct=risk.stop_buffer_min_pct,
            tick_size=tick,
        )
    except SizingError:
        return Skip(setup, "stop_invalid")
    if not (stop_perp < entry_perp if long else stop_perp > entry_perp):
        return Skip(setup, "stop_side")

    targets: list[PlanTarget] = []
    for z in setup.targets:
        low = to_tick(z.low + b, tick, "nearest")
        high = to_tick(z.high + b, tick, "nearest")
        near = low if long else high
        if low <= 0:  # a spot zone near zero, with a negative basis
            continue
        if not (near > entry_perp if long else near < entry_perp):
            continue
        rr = net_reward_to_risk(entry_perp, stop_perp, near, risk.fee_per_side, risk.slippage)
        targets.append(
            PlanTarget(
                _pair(low, b),
                _pair(high, b),
                z.basis,
                z.strength,
                tuple(r.name for r in z.confluence),
                rr,
            )
        )
    if not targets:
        return Skip(setup, "no_targets")
    rr_tp1 = targets[0].rr
    if rr_tp1 < risk.min_reward_to_risk:
        return Skip(setup, "reward_to_risk")

    try:
        sizing = size_position(
            SizingInputs.from_settings(
                risk,
                side=side,
                entry=entry_perp,
                stop=stop_perp,
                equity_usd=equity,
                funding_rate=ctx.funding_rate,
            ),
            ctx.spec,
        )
    except SizingError as exc:
        return Skip(setup, exc.code.value)

    warnings: list[PlanWarning] = []
    stop_at = Level(
        setup.stop_level,
        "below" if long else "above",
        False,
        setup.stop_rule,
        "invalidated",
        ctx.as_of,
    )
    for g in gaps_beyond(stop_at, ctx.gap_levels, ctx.gap_warning_pct):
        if ctx.open_gaps is not None and g.gap_id not in ctx.open_gaps:
            continue
        warnings.append(
            PlanWarning(
                PlanWarningCode.GAP_BEYOND_INVALIDATION.value,
                f"Open {g.name} at {g.price + b:,.1f} on the perpetual (approximate), "
                f"{g.distance_pct:.1%} beyond the stop's level {setup.stop_level + b:,.1f}",
            )
        )
    for c in ctx.conflicts:
        if ctx.timeframe in (c.higher, c.lower):
            warnings.append(PlanWarning(PlanWarningCode.CONFLICTING_TIMEFRAME.value, c.summary))
    if opp is not None:
        lead = opp.leading
        pattern = lead.pattern.value.replace("_", " ")
        warnings.append(
            PlanWarning(
                PlanWarningCode.COUNTER_TREND.value,
                f"Against the {lead.timeframe.value} counts: {opp.share:.0%} of their likelihood "
                f"points {next_move(lead).value}, led by {lead.id} ({pattern}, "
                f"{lead.relative_confidence:.0%})",
            )
        )
    warnings.extend(PlanWarning(w.code.value, w.message) for w in sizing.warnings)

    moving: MovingEntry | None = None
    if setup.line is not None:
        moving = MovingEntry(setup.line, float(tick), risk.fee_per_side, risk.slippage)

    armed = setup.entry_kind is EntryKind.LIMIT and (
        ctx.last_close <= entry_perp - b if long else ctx.last_close >= entry_perp - b
    )
    return PlanDraft(
        instrument_id=ctx.perp.id,
        instrument=ctx.perp.key,
        analysis_instrument_id=ctx.analysis.id,
        analysis_instrument=ctx.analysis.key,
        timeframe=ctx.timeframe,
        as_of=ctx.as_of,
        scenario=ScenarioRef(
            s.id,
            s.as_of,
            s.timeframe,
            s.degree,
            s.pattern,
            s.direction,
            s.position,
            s.rank,
            s.relative_confidence,
            s.score,
            s.engine_version,
            s.settings_hash,
        ),
        setup_type=setup.setup_type,
        side=side,
        counter_trend=opp is not None,
        entry=PlanEntry(setup.entry_kind, _pair(entry_perp, b), zone, setup.entry_rule, moving),
        stop=_pair(stop_perp, b),
        invalidation=inv,
        invalidation_rule=setup.stop_rule,
        targets=tuple(targets),
        rr_tp1=rr_tp1,
        sizing=PlanSizing.of(sizing),
        basis=ctx.basis,
        warnings=tuple(warnings),
        entry_wave=setup.entry_wave,
        traded_wave=setup.traded_wave,
        expires_at=ctx.as_of + risk.plan_expiry_bars * DURATION[ctx.timeframe],
        armed_on_creation=armed,
    )


# A moving entry -------------------------------------------------------------------------------


def order_end(d: PlanDraft) -> datetime:
    """Until when the plan's order can wait: `expires_at`, or earlier for a moving entry, at the
    open of the first bar whose level is no longer beyond wave E's extreme (the invalidation).
    Only the waiting order ends there: once its entry was reached a plan keeps `expires_at`."""
    moving = d.entry.moving
    if moving is None:
        return d.expires_at
    line, stop = moving.line, d.invalidation.spot
    at = d.as_of + DURATION[d.timeframe]
    while at < d.expires_at:
        level = line.level(at)
        if not (level > stop if line.up else level < stop):
            return at
        at += DURATION[d.timeframe]
    return d.expires_at


def clamp_bar(d: PlanDraft, bar: datetime) -> datetime:
    """`bar` held to the bars the plan's order can wait in: from `as_of` to the last before
    `order_end`."""
    return max(d.as_of, min(bar, order_end(d) - DURATION[d.timeframe]))


def draft_at(d: PlanDraft, bar: datetime) -> PlanDraft:
    """The plan as it stands for the bar that opens at `bar`: entry, target, reward to risk and
    money figures at that bar's level of the line, with size, leverage and stop fixed. The draft
    itself when its entry is fixed or the bar is the one it was made for."""
    if d.entry.moving is None:
        return d
    bar = clamp_bar(d, bar)
    return d if bar == d.as_of else _moved(d, bar)


def moving_entries(d: PlanDraft) -> Callable[[datetime], float]:
    """`draft_at(d, bar).entry.price.perp` of a moving plan, for asking about many bars: the
    order's end is worked out once, and nothing else of the draft is."""
    last = order_end(d) - DURATION[d.timeframe]

    def at(bar: datetime) -> float:
        bar = max(d.as_of, min(bar, last))
        return d.entry.price.perp if bar == d.as_of else _entry_level(d, bar)

    return at


def _entry_level(d: PlanDraft, bar: datetime) -> float:
    moving = d.entry.moving
    assert moving is not None  # noqa: S101
    level = moving.line.level(bar) + d.basis.value
    return to_tick(level, Decimal(str(moving.tick)), "up" if d.side is Side.LONG else "down")


def _moved(d: PlanDraft, bar: datetime) -> PlanDraft:
    moving = d.entry.moving
    assert moving is not None  # noqa: S101
    line, b = moving.line, d.basis.value
    tick = Decimal(str(moving.tick))
    entry = _entry_level(d, bar)
    target = to_tick(line.target(bar) + b, tick, "nearest")
    stop = d.stop.perp
    rr = net_reward_to_risk(entry, stop, target, moving.fee_per_side, moving.slippage)
    old = d.targets[0]
    first = replace(old, low=_pair(target, b), high=_pair(target, b), rr=rr)
    size = d.sizing
    cost = per_unit_cost(entry, stop, moving.fee_per_side, moving.slippage)
    notional = size.qty * entry
    risk_usd = size.qty * (abs(entry - stop) + cost)
    sizing = replace(
        size,
        notional_usd=notional,
        margin_usd=notional / size.leverage,
        liquidation_price=liquidation_price(
            d.side, entry, size.leverage, size.maintenance_margin_rate
        ),
        risk_usd=risk_usd,
        risk_pct=risk_usd / size.equity_usd,
        fees_usd=size.qty * cost,
        funding_estimate_usd=funding_estimate(
            d.side,
            notional,
            size.funding_rate,
            size.holding_hours,
            size.funding_interval_hours,
        ),
    )
    return replace(
        d,
        entry=replace(d.entry, price=_pair(entry, b)),
        targets=(first, *d.targets[1:]),
        rr_tp1=rr,
        sizing=sizing,
    )
