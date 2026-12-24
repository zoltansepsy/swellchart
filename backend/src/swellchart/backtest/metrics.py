"""The report of a run (spec: Metrics). Pure.

Plans are grouped per setup type, confidence bucket and timeframe. A group's metrics:

- `plans_per_month`: every plan made, over the months the 1m data covers;
- `win_rate`: trades that reached the first target, over closed trades (target or stop);
- `avg_r`: the mean R of closed trades;
- `expectancy_r`: R per plan made, counting plans that never filled as 0 and leaving out the
  open and the unknown ones (their result is not known);
- `max_drawdown_r`: over closed trades in exit order.

Counts are those that were ever shown: the share invalidated, and the share whose first target
came before any invalidation (a tie counts as invalidated). Both are shares of the resolved
counts, which include counts superseded or dropped with neither outcome; `neither` says how many.
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

import swellchart
from swellchart.backtest.coverage import LONG_HOLE, SeriesCoverage, covered, months_in
from swellchart.backtest.model import ChunkRow, RunRow, ScenarioOutcome, TradeResult
from swellchart.calibration.observations import (
    count_observations,
    plan_observations,
    reliability,
)
from swellchart.data.timeframes import ORDER
from swellchart.domain import (
    CalibrationBasis,
    ScenarioEnd,
    SetupType,
    Timeframe,
    TradeOutcome,
)
from swellchart.settings import AnalysisSettings, UserSettings

REPORT_VERSION = 3  # 2 added `calibration`, 3 `setups`
_DAYS_PER_MONTH = 30.436875
NO_BASIS_WARNING = 0.01  # the share of closes without a basis above which the report warns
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
    unknown: int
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
    known = len(results) - count[TradeOutcome.OPEN] - count[TradeOutcome.UNKNOWN]
    return PlanStats(
        plans=len(results),
        plans_per_month=len(results) / months if months > 0 else 0.0,
        filled=sum(1 for x in results if x.filled_at is not None),
        closed=len(closed),
        open=count[TradeOutcome.OPEN],
        expired=count[TradeOutcome.EXPIRED],
        missed=count[TradeOutcome.MISSED],
        unknown=count[TradeOutcome.UNKNOWN],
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
    superseded: int
    dropped: int
    neither: int  # resolved with neither outcome


def scenario_stats(rows: Sequence[ScenarioOutcome]) -> ScenarioStats:
    invalidated = target_first = unresolved = neither = 0
    for s in rows:
        reached = s.target_hit_at is not None and (
            s.invalidated_at is None or s.target_hit_at < s.invalidated_at
        )
        invalid = s.invalidated_at is not None
        invalidated += invalid
        target_first += reached
        unresolved += s.open and not reached and not invalid
        neither += not s.open and not reached and not invalid
    resolved = len(rows) - unresolved
    return ScenarioStats(
        scenarios=len(rows),
        resolved=resolved,
        unresolved=unresolved,
        invalidated=invalidated,
        target_first=target_first,
        share_invalidated=invalidated / resolved if resolved else None,
        share_target_first=target_first / resolved if resolved else None,
        superseded=sum(1 for s in rows if s.ended is ScenarioEnd.SUPERSEDED),
        dropped=sum(1 for s in rows if s.ended is ScenarioEnd.DROPPED),
        neither=neither,
    )


class MixedEnginesError(RuntimeError):
    """The chunks of a run were replayed by different engine versions: they are not combined."""


def _coverage(
    chunks: Sequence[ChunkRow], series: tuple[SeriesCoverage, SeriesCoverage]
) -> tuple[float, list[dict[str, Any]]]:
    """The covered days of the run's range, and what each year of it had."""
    wave, perp = series
    spans = covered(wave.spans, perp.spans)
    total, years = 0.0, []
    for c in chunks:
        summary = c.summary
        assert summary is not None  # noqa: S101  # a report is built from finished years
        days = summary["covered_days"]
        total += days
        months = months_in(c.record_start, c.record_end)
        have = {s.month for s in spans if s.last > c.record_start and s.first < c.record_end}
        years.append(
            {
                "year": c.year,
                "months_in_range": len(months),
                "months_with_data": sum(1 for m in months if m in have),
                "missing_months": [f"{m:%Y-%m}" for m in months if m not in have],
                "covered_days": round(days, 2),
                "missing_minutes": summary["missing_minutes"],
                "closes": summary.get("closes_recorded", 0),
                "closes_without_basis": summary.get("closes_without_basis", 0),
            }
        )
    return total, years


def _setups(chunks: Sequence[ChunkRow]) -> dict[str, int] | None:
    """What became of the setups, over all years; None when a year did not count them."""
    total: Counter[str] = Counter()
    for c in chunks:
        if c.summary is None or "setups" not in c.summary:
            return None
        total.update(c.summary["setups"])
    return dict(sorted(total.items()))


def _warnings(
    run: RunRow, years: Sequence[dict[str, Any]], trades: Sequence[TradeResult]
) -> list[str]:
    out = []
    if reason := run.request.get("trim_reason"):
        out.append(str(reason))
    if missing := [m for y in years for m in y["missing_months"]]:
        shown = ", ".join(missing[:12]) + (f" and {len(missing) - 12} more" if missing[12:] else "")
        out.append(
            f"No 1m data for {shown}: no plan could be made or simulated there, and plans per "
            "month leaves that time out."
        )
    long = LONG_HOLE.total_seconds() / 60
    for y in years:
        for key, minutes in y["missing_minutes"].items():
            if minutes > long:
                out.append(
                    f"{y['year']}: {minutes} minutes ({minutes / 1440:.1f} days) of 1m data are "
                    f"missing for {key}. A plan is unknown when a hole of more than {long:.0f} "
                    "minutes keeps its result from being known."
                )
    if filled := sum(1 for x in trades if x.funding_filled):
        out.append(
            f"{filled} trades crossed funding settlements the stored history does not have: they "
            "were charged the baseline rate."
        )
    closes = sum(y["closes"] for y in years)
    without = sum(y["closes_without_basis"] for y in years)
    if without > closes * NO_BASIS_WARNING:
        out.append(
            f"{without} of {closes} bar closes had no price basis (no recent 1m bar of both "
            "series): no plan could be made there."
        )
    return out


def build_report(
    *,
    run: RunRow,
    trades: Sequence[TradeResult],
    scenarios: Sequence[ScenarioOutcome],
    chunks: Sequence[ChunkRow],
    settings: AnalysisSettings,
    series: tuple[SeriesCoverage, SeriesCoverage],
) -> dict[str, Any]:
    """The `backtest_run.report` JSON. Groups with no rows are left out. `series` is the 1m data
    of the analysed series and of the perpetual (`coverage.series_coverage`)."""
    versions = {c.engine_version for c in chunks}
    if len(versions) > 1:
        names = ", ".join(sorted(str(v) for v in versions))
        raise MixedEnginesError(f"the years were replayed by different engines: {names}")
    days, years = _coverage(chunks, series)
    months = days / _DAYS_PER_MONTH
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
    by_confidence = {
        label: plans(group)
        for label in labels
        if (group := [x for x in trades if bucket_label(x.trade.confidence, bounds) == label])
    }

    scen_tf: dict[str, Any] = {}
    scen_tf_conf: dict[str, Any] = {}
    for tf in timeframes:
        mine_s = [s for s in scenarios if s.timeframe is tf]
        if not mine_s:
            continue
        scen_tf[tf.value] = counts(mine_s)
        scen_tf_conf[tf.value] = {
            label: counts(found)
            for label in labels
            if (found := [s for s in mine_s if bucket_label(s.confidence, bounds) == label])
        }
    scen_conf = {
        label: counts(found)
        for label in labels
        if (found := [s for s in scenarios if bucket_label(s.confidence, bounds) == label])
    }

    proxy_times = [c.summary.get("perp_first_minute") for c in chunks if c.summary is not None]
    return {
        "version": REPORT_VERSION,
        "engine_version": next(iter(versions), None) or swellchart.ENGINE_VERSION,
        "instrument": run.instrument,
        "plan_instrument": run.plan_instrument,
        "range": {
            "start": run.start.isoformat(),
            "end": run.end.isoformat(),
            "months": round(months, 2),  # of covered data
            "covered_days": round(days, 2),
        },
        "requested": {
            "start": run.request.get("requested_start", run.start.isoformat()),
            "end": run.request.get("requested_end", run.end.isoformat()),
        },
        "trim_reason": run.request.get("trim_reason"),
        "coverage": years,
        "warnings": _warnings(run, years, trades),
        "equity_usd": run.equity_usd,
        "costs": {"fee_per_side": risk.fee_per_side, "slippage": risk.slippage},
        "confidence_buckets": list(bounds),
        "proxy_until": next((t for t in proxy_times if t), None),
        "setups": _setups(chunks),
        "plans": {
            "all": plans(trades),
            "by_setup": by_setup,
            "by_setup_and_confidence": by_setup_and_confidence,
            "by_timeframe": by_timeframe,
            "by_confidence": by_confidence,
            "proxy": plans([x for x in trades if x.trade.proxy]),
        },
        "scenarios": {
            "all": counts(scenarios),
            "by_timeframe": scen_tf,
            "by_confidence": scen_conf,
            "by_timeframe_and_confidence": scen_tf_conf,
        },
        "calibration": {
            CalibrationBasis.PLANS.value: reliability(*plan_observations(trades)).model_dump(
                mode="json"
            ),
            CalibrationBasis.COUNTS.value: reliability(*count_observations(scenarios)).model_dump(
                mode="json"
            ),
        },
        "chunks": [
            {
                "year": c.year,
                "status": c.status.value,
                "engine_version": c.engine_version,
                "summary": c.summary,
            }
            for c in chunks
        ],
    }
