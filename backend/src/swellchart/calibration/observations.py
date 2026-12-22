"""What a run's plans and counts say about the relative likelihood: who reached the first target,
who did not, and who cannot tell (with the reason). Pure.

Two bases, because plans exist only above the reward and likelihood filters of whoever ran the
backtest, while every shown count has a figure:

- plans: a closed trade, a hit when it reached the target. Missed, expired, open and unknown plans
  never resolved.
- counts: the first target before any invalidation (a tie is a miss); superseded or dropped with
  neither is a miss. Only counts that still had a target ahead when first shown.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from swellchart.backtest.model import ScenarioOutcome, TradeResult
from swellchart.calibration.isotonic import wilson
from swellchart.calibration.model import Bin, Observation, Reliability
from swellchart.data.timeframes import ORDER
from swellchart.domain import TradeOutcome

BINS = 20  # 0.05 wide


def plan_observations(
    trades: Sequence[TradeResult],
) -> tuple[list[Observation], Counter[str]]:
    out: list[Observation] = []
    excluded: Counter[str] = Counter()
    for x in trades:
        t = x.trade
        if x.outcome not in (TradeOutcome.TARGET, TradeOutcome.STOP) or x.exit_at is None:
            excluded[x.outcome.value] += 1
            continue
        out.append(
            Observation(
                t.timeframe,
                t.confidence,
                x.outcome is TradeOutcome.TARGET,
                t.made_at,
                x.exit_at,
                t.made_at.year,  # the year whose replay recorded it
                str(t.plan_id),
                t.proxy,
            )
        )
    return out, excluded


def count_observations(
    scenarios: Sequence[ScenarioOutcome],
) -> tuple[list[Observation], Counter[str]]:
    out: list[Observation] = []
    excluded: Counter[str] = Counter()
    for s in scenarios:
        if s.open_target is None:
            excluded["not_recorded"] += 1
            continue
        if not s.open_target:
            excluded["no_open_target"] += 1
            continue
        if s.target_hit_at is not None and s.target_hit_at <= s.shown_at:
            excluded["target_before_shown"] += 1
            continue
        hit = s.target_hit_at is not None and (
            s.invalidated_at is None or s.target_hit_at < s.invalidated_at
        )
        ends = [t for t in (s.target_hit_at, s.invalidated_at, s.ended_at) if t is not None]
        if not ends or (s.open and not hit and s.invalidated_at is None):
            excluded["unresolved"] += 1
            continue
        # The year whose replay recorded it is the year it was created in, not first shown in.
        out.append(
            Observation(
                s.timeframe,
                s.confidence,
                hit,
                s.shown_at,
                min(ends),
                s.created_at.year,
                s.scenario_id,
            )
        )
    return out, excluded


def bins(observations: Sequence[Observation]) -> list[Bin]:
    """0.05 wide; a value on an edge belongs to the bin above it. Empty bins are left out."""
    found: dict[int, list[Observation]] = {}
    for o in observations:
        found.setdefault(min(BINS - 1, int(o.confidence * BINS + 1e-9)), []).append(o)
    out = []
    for i in sorted(found):
        mine = found[i]
        hits = sum(o.hit for o in mine)
        low, high = wilson(hits, len(mine))
        out.append(
            Bin(
                low=i / BINS,
                high=(i + 1) / BINS,
                n=len(mine),
                hits=hits,
                mean_confidence=sum(o.confidence for o in mine) / len(mine),
                rate=hits / len(mine),
                ci_low=low,
                ci_high=high,
            )
        )
    return out


def reliability(observations: Sequence[Observation], excluded: Counter[str]) -> Reliability:
    timeframes = sorted({o.timeframe for o in observations}, key=ORDER.index)
    return Reliability(
        n=len(observations),
        hits=sum(o.hit for o in observations),
        proxies=sum(o.proxy for o in observations),
        excluded=dict(sorted(excluded.items())),
        bins=bins(observations),
        by_timeframe={
            tf: bins([o for o in observations if o.timeframe is tf]) for tf in timeframes
        },
    )
