"""The report of a run (spec: Metrics). Pure.

Plans are grouped per setup type, confidence bucket and timeframe. A group's metrics:

- `plans_per_month`: every plan made, over the run's months;
- `win_rate`: trades that reached the first target, over closed trades (target or stop);
- `avg_r`: the mean R of closed trades;
- `expectancy_r`: R per plan made, counting plans that never filled as 0 and leaving open ones
  out (their result is unknown);
- `max_drawdown_r`: over closed trades in exit order.

Counts are those that were ever shown: the share invalidated, and the share whose first target
came before any invalidation (a tie counts as invalidated).
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

import swellchart
from swellchart.backtest.model import ChunkRow, RunRow, ScenarioOutcome, TradeResult
from swellchart.data.timeframes import ORDER
from swellchart.domain import SetupType, Timeframe, TradeOutcome
from swellchart.settings import AnalysisSettings, UserSettings

REPORT_VERSION = 1
_DAYS_PER_MONTH = 30.436875
_CLOSED = (TradeOutcome.TARGET, TradeOutcome.STOP)


def _label(low: float | None, high: float | None) -> str:
    if low is None:
        return f"<{high:g}"
    if high is None:
        return f">={low:g}"
    return f"{low:g}-{high:g}"


def bucket_labels(bounds: Sequence[float]) -> list[str]:
    edges: list[float | None] = [None, *bounds, None]
    return [_label(edges[i], edges[i + 1]) for i in range(len(edges) - 1)]


def bucket_label(value: float, bounds: Sequence[float]) -> str:
    """A value equal to a bound (within 1e-9) belongs to the bucket above it."""
    return bucket_labels(bounds)[sum(1 for b in bounds if value >= b - 1e-9)]


def max_drawdown_r(rs: Sequence[float]) -> float:
    total = peak = worst = 0.0
    for r in rs:
        total += r
        peak = max(peak, total)
        worst = max(worst, peak - total)
    return worst


@dataclass(frozen=True, slots=True)
class PlanStats:
    plans: int
    plans_per_month: float
    filled: int
    closed: int
    open: int
    expired: int
    missed: int
    wins: int
    losses: int
    win_rate: float | None
    avg_r: float | None
    avg_win_r: float | None
    avg_loss_r: float | None
    expectancy_r: float | None
    total_r: float
    max_drawdown_r: float
    avg_hours_in_trade: float | None
    median_hours_in_trade: float | None
    pnl_usd: float


def _mean(values: Sequence[float]) -> float | None:
    return statistics.fmean(values) if values else None


def plan_stats(results: Sequence[TradeResult], months: float) -> PlanStats:
    """`results` in (year, plan id) order; drawdown ties in exit time keep that order."""
    closed = [x for x in results if x.outcome in _CLOSED]
    rs = [x.r for x in closed if x.r is not None]
    wins = [x.r for x in closed if x.outcome is TradeOutcome.TARGET and x.r is not None]
    losses = [x.r for x in closed if x.outcome is TradeOutcome.STOP and x.r is not None]
    by_exit = sorted(
        ((x.exit_at, x.r) for x in closed if x.exit_at is not None and x.r is not None),
        key=lambda pair: pair[0],
    )
    hours = [
        (x.exit_at - x.filled_at).total_seconds() / 3600
        for x in closed
        if x.exit_at is not None and x.filled_at is not None
    ]
    count = {o: sum(1 for x in results if x.outcome is o) for o in TradeOutcome}
    total = sum(rs)
    known = len(results) - count[TradeOutcome.OPEN]
    return PlanStats(
        plans=len(results),
        plans_per_month=len(results) / months if months > 0 else 0.0,
        filled=sum(1 for x in results if x.filled_at is not None),
        closed=len(closed),
        open=count[TradeOutcome.OPEN],
        expired=count[TradeOutcome.EXPIRED],
        missed=count[TradeOutcome.MISSED],
        wins=len(wins),
        losses=len(losses),
        win_rate=len(wins) / len(closed) if closed else None,
        avg_r=_mean(rs),
        avg_win_r=_mean(wins),
        avg_loss_r=_mean(losses),
        expectancy_r=total / known if known else None,
        total_r=total,
        max_drawdown_r=max_drawdown_r([r for _, r in by_exit]),
        avg_hours_in_trade=_mean(hours),
        median_hours_in_trade=statistics.median(hours) if hours else None,
        pnl_usd=sum(x.pnl_usd for x in closed if x.pnl_usd is not None),
    )


@dataclass(frozen=True, slots=True)
class ScenarioStats:
    scenarios: int
    resolved: int
    unresolved: int
    invalidated: int
    target_first: int
    share_invalidated: float | None
    share_target_first: float | None


def scenario_stats(rows: Sequence[ScenarioOutcome]) -> ScenarioStats:
    invalidated = target_first = unresolved = 0
    for s in rows:
        reached = s.target_hit_at is not None and (
            s.invalidated_at is None or s.target_hit_at < s.invalidated_at
        )
        invalid = s.invalidated_at is not None
        invalidated += invalid
        target_first += reached
        unresolved += s.open and not reached and not invalid
    resolved = len(rows) - unresolved
    return ScenarioStats(
        scenarios=len(rows),
        resolved=resolved,
        unresolved=unresolved,
        invalidated=invalidated,
        target_first=target_first,
        share_invalidated=invalidated / resolved if resolved else None,
        share_target_first=target_first / resolved if resolved else None,
    )


def build_report(
    *,
    run: RunRow,
    trades: Sequence[TradeResult],
    scenarios: Sequence[ScenarioOutcome],
    chunks: Sequence[ChunkRow],
    settings: AnalysisSettings,
) -> dict[str, Any]:
    """The `backtest_run.report` JSON. Groups with no rows are left out."""
    months = (run.end - run.start).days / _DAYS_PER_MONTH
    bounds = settings.backtest.confidence_buckets
    labels = bucket_labels(bounds)
    risk = UserSettings.from_overrides(run.user_settings).risk
    timeframes = sorted(Timeframe, key=ORDER.index)

    def plans(rows: Sequence[TradeResult]) -> dict[str, Any]:
        return asdict(plan_stats(rows, months))

    def counts(rows: Sequence[ScenarioOutcome]) -> dict[str, Any]:
        return asdict(scenario_stats(rows))

    by_setup: dict[str, Any] = {}
    by_setup_and_confidence: dict[str, Any] = {}
    for setup in SetupType:
        mine = [x for x in trades if x.trade.setup_type is setup]
        if not mine:
            continue
        by_setup[setup.value] = plans(mine)
        by_setup_and_confidence[setup.value] = {
            label: plans(group)
            for label in labels
            if (group := [x for x in mine if bucket_label(x.trade.confidence, bounds) == label])
        }
    by_timeframe = {
        tf.value: plans(group)
        for tf in timeframes
        if (group := [x for x in trades if x.trade.timeframe is tf])
    }

    scen_tf: dict[str, Any] = {}
    scen_tf_conf: dict[str, Any] = {}
    for tf in timeframes:
        mine_s = [s for s in scenarios if s.timeframe is tf]
        if not mine_s:
            continue
        scen_tf[tf.value] = counts(mine_s)
        scen_tf_conf[tf.value] = {
            label: counts(group)
            for label in labels
            if (group := [s for s in mine_s if bucket_label(s.confidence, bounds) == label])
        }
    scen_conf = {
        label: counts(group)
        for label in labels
        if (group := [s for s in scenarios if bucket_label(s.confidence, bounds) == label])
    }

    proxy_times = [c.summary.get("perp_first_minute") for c in chunks if c.summary is not None]
    return {
        "version": REPORT_VERSION,
        "engine_version": swellchart.ENGINE_VERSION,
        "instrument": run.instrument,
        "plan_instrument": run.plan_instrument,
        "range": {
            "start": run.start.isoformat(),
            "end": run.end.isoformat(),
            "months": round(months, 2),
        },
        "equity_usd": run.equity_usd,
        "costs": {"fee_per_side": risk.fee_per_side, "slippage": risk.slippage},
        "confidence_buckets": list(bounds),
        "proxy_until": next((t for t in proxy_times if t), None),
        "plans": {
            "all": plans(trades),
            "by_setup": by_setup,
            "by_setup_and_confidence": by_setup_and_confidence,
            "by_timeframe": by_timeframe,
            "proxy": plans([x for x in trades if x.trade.proxy]),
        },
        "scenarios": {
            "all": counts(scenarios),
            "by_timeframe": scen_tf,
            "by_confidence": scen_conf,
            "by_timeframe_and_confidence": scen_tf_conf,
        },
        "chunks": [
            {"year": c.year, "status": c.status.value, "summary": c.summary} for c in chunks
        ],
    }
