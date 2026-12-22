"""Reconciles the seed list with the computed BTC session gaps (spec: Seed list for reconciliation).

For each seed level: the nearest computed `cme_session` or `maintenance` gap formed in the same
week whose fill target is within `gaps.seed_match_tolerance_pct` of the level, the computed fill
status, whether it agrees with the list, and, when nothing matches, a reason and hints.

Same week: from the Saturday before the list's Monday to the Saturday after, 00:00 Chicago time.
The Sunday 17:00 CT weekend reopen belongs to Monday's trade date, so it is in; the next weekend's
gap is out. A gap is in the week by `formed_at`, a break by `ts_reopen`.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from swellchart.data.sessions import CT
from swellchart.domain import BreakKind, Direction, GapKind, GapStatus, GapTier
from swellchart.gaps.seed import SeedGap
from swellchart.gaps.session_gaps import rule_for
from swellchart.settings import GapSettings

UnmatchedReason = Literal["no_history", "no_break", "no_gap", "outside_tolerance"]
_DAY = timedelta(days=1)
_WEEK = timedelta(days=7)
_TOL = 1e-9


@dataclass(frozen=True, slots=True)
class CandidateGap:
    id: int
    kind: GapKind  # cme_session or maintenance (never fvg)
    tier: GapTier
    formed_at: datetime
    direction: Direction
    zone_low: float
    zone_high: float
    fill_target: float
    contract_symbol: str | None
    status: GapStatus
    fill_pct: float
    filled_at: datetime | None
    tracked: bool

    @property
    def near(self) -> float:
        """The edge that is not the fill target: the first price after the break."""
        return self.zone_low if self.fill_target == self.zone_high else self.zone_high


@dataclass(frozen=True, slots=True)
class BreakInfo:
    kind: BreakKind
    ts_close: datetime
    ts_reopen: datetime
    last_price_before: float | None
    first_price_after: float | None
    notes: str | None


@dataclass(frozen=True, slots=True)
class SeedInputs:
    gaps: tuple[CandidateGap, ...]
    breaks: tuple[BreakInfo, ...]
    history: tuple[datetime, datetime] | None  # min, max ts_close of all the instrument's breaks
    seed_ids: Mapping[datetime, int]  # seed row formed_at -> gap id
    tracked_until: datetime | None


@dataclass(frozen=True, slots=True)
class SeedMatch:
    seed: SeedGap
    seed_gap_id: int | None
    week_start: datetime
    week_end: datetime
    matched: CandidateGap | None
    distance_pct: float | None  # (matched.fill_target - level) / level
    agrees: bool | None  # None: unmatched, or matched but not tracked
    reason: UnmatchedReason | None
    explanation: str
    hints: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SeedReport:
    rows: list[SeedMatch]
    seeds: int
    matched: int
    agree: int
    disagree: int
    no_verdict: int  # matched but untracked
    unmatched: int


def _utc(d: date, days: int) -> datetime:
    local = datetime.combine(d + timedelta(days=days), time(), tzinfo=ZoneInfo(CT))
    return local.astimezone(UTC)


def seed_week(reopen_date: date) -> tuple[datetime, datetime]:
    return _utc(reopen_date, -2), _utc(reopen_date, 5)


def inputs_range(seeds: Sequence[SeedGap]) -> tuple[datetime, datetime]:
    return (
        min(seed_week(s.reopen_date)[0] for s in seeds) - _WEEK,
        max(seed_week(s.reopen_date)[1] for s in seeds) + _WEEK,
    )


# Text ---------------------------------------------------------------------------------------------


def _pct(x: float) -> str:
    return f"{round(x * 100, 3):g}%"


def _price(x: float) -> str:
    return f"{x:,.2f}"


def _day(ts: datetime) -> str:
    return ts.astimezone(ZoneInfo(CT)).strftime("%Y-%m-%d")


def _stamp(ts: datetime) -> str:
    return ts.astimezone(ZoneInfo(CT)).strftime("%Y-%m-%d %H:%M CT")


def _rel(price: float, level: float) -> float:
    return abs(price - level) / level


def _within(rel: float, tol: float) -> bool:
    return rel <= tol or math.isclose(rel, tol, rel_tol=_TOL)


# Matching -----------------------------------------------------------------------------------------


def _agrees(seed: SeedGap, gap: CandidateGap) -> bool | None:
    if not gap.tracked:
        return None
    if seed.status_on_list == "filled":
        return gap.status is GapStatus.FILLED
    return gap.status is not GapStatus.FILLED


def _matched_text(seed: SeedGap, gap: CandidateGap, rel: float, agrees: bool | None) -> str:
    state = gap.status.value
    if gap.status is GapStatus.FILLED and gap.filled_at is not None:
        state += f", filled {_day(gap.filled_at)}"
    elif gap.status is GapStatus.PARTIAL:
        state += f", {_pct(gap.fill_pct)} filled"
    on_list = seed.status_on_list + (" (marked no longer valid)" if seed.marked_invalid else "")
    verdict = "no verdict" if agrees is None else ("agree" if agrees else "disagree")
    if agrees is None:
        state += ", fill state not tracked yet: run `swellchart-data gaps fills`"
    return (
        f"Matched the {gap.kind.value} {gap.tier.value} gap formed {_day(gap.formed_at)} "
        f"({gap.direction.value}, fill target {_price(gap.fill_target)}, {_pct(rel)} from the "
        f"seed level). Computed {state}; the list says {on_list}: {verdict}."
    )


def _break_hints(
    seed: SeedGap, week: tuple[datetime, datetime], inputs: SeedInputs, settings: GapSettings
) -> list[str]:
    out: list[str] = []
    level, tol = seed.level_usd, settings.seed_match_tolerance_pct
    for b in inputs.breaks:
        if not week[0] <= b.ts_reopen < week[1] or b.kind is BreakKind.DAILY_MAINT:
            continue
        rule = rule_for(b.kind, settings)
        if rule is None:
            continue
        label = f"{b.kind.value} break closing {_stamp(b.ts_close)}"
        if b.last_price_before is None or b.first_price_after is None:
            what = "prior close" if b.last_price_before is None else "first trade after"
            out.append(f"{label} has no {what}: {b.notes or 'no note'}")
            continue
        size = abs(b.first_price_after - b.last_price_before) / b.last_price_before
        if size >= rule.min_pct or math.isclose(size, rule.min_pct, rel_tol=_TOL):
            continue  # #15 records a gap of at least the minimum, within the same tolerance
        rel = _rel(b.last_price_before, level)
        text = (
            f"{label} moved {_pct(size)} (minimum {_pct(rule.min_pct)}), so no gap was recorded; "
            f"its prior close {_price(b.last_price_before)} is {_pct(rel)} from the seed level"
        )
        if _within(rel, tol):
            text += " — within tolerance: a lower minimum would record it"
        out.append(text)
    return out


def match_seed(seed: SeedGap, inputs: SeedInputs, settings: GapSettings) -> SeedMatch:
    level, tol = seed.level_usd, settings.seed_match_tolerance_pct
    start, end = seed_week(seed.reopen_date)
    seed_id = inputs.seed_ids.get(datetime.combine(seed.reopen_date, time(), UTC))
    week_gaps = [g for g in inputs.gaps if start <= g.formed_at < end]
    within = [g for g in week_gaps if _within(_rel(g.fill_target, level), tol)]
    if within:
        best = min(
            within,
            key=lambda g: (
                _rel(g.fill_target, level),
                g.tier is not GapTier.PRIMARY,
                g.formed_at,
                g.id,
            ),
        )
        rel = _rel(best.fill_target, level)
        agrees = _agrees(seed, best)
        minor = (
            ("matched a minor daily-break gap, not a weekend or holiday gap",)
            if best.tier is GapTier.MINOR
            else ()
        )
        return SeedMatch(
            seed,
            seed_id,
            start,
            end,
            best,
            (best.fill_target - level) / level,
            agrees,
            None,
            _matched_text(seed, best, rel, agrees),
            minor,
        )

    reason: UnmatchedReason
    if week_gaps:
        reason = "outside_tolerance"
        near = min(week_gaps, key=lambda g: (_rel(g.fill_target, level), g.formed_at, g.id))
        text = (
            f"Nearest computed gap that week: {near.kind.value} {near.tier.value} formed "
            f"{_stamp(near.formed_at)}, fill target {_price(near.fill_target)}, "
            f"{_pct(_rel(near.fill_target, level))} from the seed level (tolerance {_pct(tol)})."
        )
    elif not any(start <= b.ts_reopen < end for b in inputs.breaks):
        h = inputs.history
        if h is None or end <= h[0] or start >= h[1]:
            reason = "no_history"
            text = (
                f"BTC session history is not computed for the week of {seed.reopen_date}: "
                "run `swellchart-data gaps history`"
            )
        else:
            reason = "no_break"
            text = (
                f"No session break is stored for the week of {seed.reopen_date} although the "
                "history covers it: missing data or a schedule anomaly; see `gaps history "
                "--dry-run`"
            )
    else:
        reason = "no_gap"
        text = "No computed gap that week; see the hints."

    hints = _break_hints(seed, (start, end), inputs, settings)
    for g in week_gaps:
        if _within(_rel(g.near, level), tol):
            hints.append(
                f"the seed level is {_pct(_rel(g.near, level))} from the price after the "
                f"{g.kind.value} gap of {_day(g.formed_at)} ({_price(g.near)}), not its prior "
                "close: the list may record the other edge"
            )
    for g in inputs.gaps:
        if start - _WEEK <= g.formed_at < start:
            monday = seed.reopen_date - _WEEK
        elif end <= g.formed_at < end + _WEEK:
            monday = seed.reopen_date + _WEEK
        else:
            continue
        rel = _rel(g.fill_target, level)
        if _within(rel, tol):
            hints.append(
                f"a {g.kind.value} gap formed {_stamp(g.formed_at)} (week of {monday}) has fill "
                f"target {_price(g.fill_target)}, {_pct(rel)} away: the list's date may be a "
                "week off"
            )
    return SeedMatch(seed, seed_id, start, end, None, None, None, reason, text, tuple(hints))


def reconcile_seeds(
    seeds: Sequence[SeedGap], inputs: SeedInputs, settings: GapSettings
) -> SeedReport:
    rows = [match_seed(s, inputs, settings) for s in seeds]
    matched = [r for r in rows if r.matched is not None]
    return SeedReport(
        rows,
        len(rows),
        len(matched),
        sum(r.agrees is True for r in matched),
        sum(r.agrees is False for r in matched),
        sum(r.agrees is None for r in matched),
        len(rows) - len(matched),
    )
