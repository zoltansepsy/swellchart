"""Scenario lifecycle: matching a run's counts to the stored ones, statuses, snapshots and events
(spec: Elliott Wave engine › Lifecycle). Pure functions: the step reads the stored set, calls
`reconcile`, and writes the result in one transaction.

Statuses: `active` = rank 1..shown in the stored set, `candidate` = the rest of it; `target_hit`
overrides both once the wave in progress reached a target zone; `completed` = every wave closed
(stays in the set while the search finds it); `invalidated` and `superseded` are final.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

import polars as pl

from swellchart.data.frame import Instrument
from swellchart.data.timeframes import DURATION
from swellchart.domain import (
    Direction,
    InvalidationTrigger,
    ScenarioEventType,
    ScenarioStatus,
    Timeframe,
)
from swellchart.settings import WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.position import (
    Level,
    crossed,
    hard_level,
    position_text,
    target_zones,
    targets_reached,
    zones_reached,
)
from swellchart.waves.search import Candidate, SearchOutput
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.targets import correction_zones
from swellchart.waves.timing import time_window

# A scenario that left the stored set is still recognised (and keeps its id) this many bars on.
RECENT_BARS = 100

TERMINAL = frozenset({ScenarioStatus.INVALIDATED, ScenarioStatus.SUPERSEDED})


@dataclass(frozen=True, slots=True)
class EventRow:
    """One `scenario_event` row."""

    scenario_id: str
    ts: datetime
    type: ScenarioEventType
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class FeedRow:
    """One `event` row (type 'scenario', user_id null): what the web app's tray shows."""

    ref_id: str
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class HeadRow:
    id: str
    status: ScenarioStatus
    rank: int | None
    current: bool
    first_as_of: datetime
    as_of: datetime  # the latest snapshot's as_of
    fingerprint: str
    left_as_of: datetime | None = None  # when it left the stored set; None while in it


@dataclass(frozen=True, slots=True)
class WaveWrite:
    snapshots: tuple[Snapshot, ...]
    heads: tuple[HeadRow, ...]
    events: tuple[EventRow, ...]
    feed: tuple[FeedRow, ...]


@dataclass(frozen=True, slots=True)
class Reconciled:
    write: WaveWrite
    current: tuple[Snapshot, ...]  # the stored set after the run, rank order


# Every bar -------------------------------------------------------------------------------------


def _extreme(bars: pl.DataFrame, up: bool) -> float | None:
    frame = (
        bars.filter(~pl.col("is_spike").fill_null(False)) if "is_spike" in bars.columns else bars
    )
    if frame.is_empty():
        return None
    value = frame["h"].max() if up else frame["l"].min()
    return float(value) if value is not None else None  # type: ignore[arg-type]


def _soft_state(s: Snapshot, bars_new: pl.DataFrame) -> bool | None:
    """The soft level's state after `bars_new`, or None when it cannot change."""
    level = s.soft
    if level is None or bars_new.is_empty():
        return None
    below = level.side == "below"
    if level.after_exceeding is None:
        if s.soft_crossed:
            return None
        return crossed(level, bars_new, InvalidationTrigger.CLOSE_BEYOND) is not None
    end = s.points[-1].price
    ae = level.after_exceeding
    exceeded = end > ae if below else end < ae
    frame = bars_new.filter(pl.col("ts_open") > level.since)
    if "is_spike" in frame.columns:
        frame = frame.filter(~pl.col("is_spike").fill_null(False))
    if frame.is_empty():
        return None
    if not exceeded:
        exceeded = bool(
            frame.select(((pl.col("h") > ae) if below else (pl.col("l") < ae)).any()).item()
        )
    last = float(frame["c"][-1])
    return exceeded and (last < level.price if below else last > level.price)


def target_reached(s: Snapshot, bars: pl.DataFrame) -> bool:
    """Whether `bars` reach the next target zone of the count's wave in progress, or of the
    correction that follows its finished pattern."""
    if not s.targets:
        return False
    if s.in_progress:
        count = s.count()
        up = count.wave_direction(count.waves) is Direction.UP
    elif s.correction is not None:
        up = s.direction is Direction.DOWN
    else:
        return False
    ext = _extreme(bars, up)
    return ext is not None and zones_reached(s.targets, ext, up) > s.targets_hit


def rerun_reasons(
    current: Sequence[Snapshot], bars_new: pl.DataFrame, trigger: InvalidationTrigger
) -> list[str]:
    """Why the stored counts need a new search although no pivot was confirmed: a hard level
    crossed, the next target zone reached, or the soft level crossed (or left again)."""
    reasons: list[str] = []
    if bars_new.is_empty():
        return reasons
    for s in current:
        if s.status in TERMINAL:
            continue
        if crossed(s.invalidation, bars_new, trigger) is not None:
            reasons.append(f"{s.id}: invalidation level crossed")
            continue
        if target_reached(s, bars_new):
            reasons.append(f"{s.id}: target zone reached")
            continue
        state = _soft_state(s, bars_new)
        if state is not None and state != s.soft_crossed:
            reasons.append(f"{s.id}: soft invalidation level {'crossed' if state else 'left'}")
    return reasons


# Matching ---------------------------------------------------------------------------------------


def _complete(c: Candidate) -> tuple[Pivot, ...]:
    pts = tuple(c.count.points)
    return pts[:-1] if c.count.last_in_progress else pts  # type: ignore[return-value]


def _prefix(a: Sequence[Pivot], b: Sequence[Pivot], bar: Any, tick: float) -> bool:
    """a is b's first len(a) points, within one bar and one tick each."""
    if len(a) > len(b):
        return False
    return all(
        abs(p.ts - q.ts) <= bar and abs(p.price - q.price) <= tick
        for p, q in zip(a, b, strict=False)
    )


def _match(
    current: Sequence[Snapshot], cands: Sequence[Candidate], bar: Any, tick: float
) -> dict[int, Snapshot]:
    """Candidate index -> the stored scenario it continues: exact first (same complete points,
    both in progress at the same wave or both complete), then extension (the scenario's complete
    points are a strict prefix of the candidate's: the count advanced)."""
    matched: dict[int, Snapshot] = {}
    used: set[str] = set()

    def same_kind(s: Snapshot, c: Candidate) -> bool:
        return (
            s.sensitivity is c.sensitivity
            and s.pattern is c.count.pattern
            and s.direction is c.count.direction
        )

    for extension in (False, True):
        for s in current:
            if s.id in used:
                continue
            for i, c in enumerate(cands):
                if i in matched or not same_kind(s, c):
                    continue
                cp, sp = _complete(c), s.complete_points
                if extension:
                    ok = len(sp) < len(cp) and _prefix(sp, cp, bar, tick)
                else:
                    ok = (
                        len(sp) == len(cp)
                        and s.in_progress == c.count.last_in_progress
                        and _prefix(sp, cp, bar, tick)
                    )
                if ok:
                    matched[i] = s
                    used.add(s.id)
                    break
    return matched


# Reconcile --------------------------------------------------------------------------------------


def _breakdown(c: Candidate, penalty: float) -> dict[str, float]:
    score = c.evaluation.score
    if score is None:
        raise ValueError("a candidate has a score")
    out = {g.value: v for g, v in score.breakdown.items()}
    for p, v in score.penalties.items():
        out[f"penalty_{p.value}"] = -v
    if c.penalised:
        out["soft_invalidation"] = -penalty
    return out


def _status(c: Candidate, rank: int, hit: int, shown: int) -> ScenarioStatus:
    if not c.count.last_in_progress:
        return ScenarioStatus.COMPLETED
    if hit >= 1:
        return ScenarioStatus.TARGET_HIT
    return ScenarioStatus.ACTIVE if rank <= shown else ScenarioStatus.CANDIDATE


def _summary(s: Snapshot, text: str) -> str:
    return f"{s.instrument} {s.timeframe.value}: {text}"


def reconcile(
    current: Sequence[Snapshot],
    heads: Mapping[str, HeadRow],
    output: SearchOutput,
    window: pl.DataFrame,
    *,
    instrument: Instrument,
    timeframe: Timeframe,
    as_of: datetime,
    settings: WaveSettings,
    engine_version: str,
    settings_hash: str,
    next_id: Callable[[], str],
    departed: Sequence[Snapshot] = (),
) -> Reconciled:
    """`departed` are recent scenarios that left the stored set without ending: a count that
    comes back keeps its id (and the head in `heads`)."""
    waves = settings
    trigger = waves.invalidation_trigger
    bar, tick = DURATION[timeframe], instrument.tick_size
    cands = output.candidates
    # (`_finalize` already left out complete counts that price has gone past, on these same bars.)
    matched = _match([*current, *departed], cands, bar, tick)
    used = {s.id for s in matched.values()}

    snapshots: list[Snapshot] = []
    heads_out: list[HeadRow] = []
    events: list[EventRow] = []
    feed: list[FeedRow] = []

    # The new snapshot of every candidate, in rank order.
    built: list[Snapshot] = []
    for i, c in enumerate(cands):
        rank = i + 1
        prev = matched.get(i)
        sid = prev.id if prev is not None else next_id()
        count = c.count
        if c.targets is not None:
            zones = c.targets
        elif c.correction is not None:
            zones = correction_zones(count, c.correction, (), atr=None, settings=waves)
        else:
            zones = target_zones(count, waves, thrust=c.thrust)
        if c.correction is not None:
            up = count.direction is Direction.DOWN
            hit = zones_reached(zones, c.correction.extreme.price, up)
        else:
            hit = targets_reached(zones, count, count.points[-1].price)
        built.append(
            Snapshot(
                id=sid,
                as_of=as_of,
                instrument_id=instrument.id,
                instrument=instrument.key,
                timeframe=timeframe,
                sensitivity=c.sensitivity,
                degree=c.degree,
                scale=count.scale,
                pattern=count.pattern,
                direction=count.direction,
                points=tuple(count.points),  # type: ignore[arg-type]
                in_progress=count.last_in_progress,
                subwave=c.subwave,
                position=position_text(count, c.subwave, correcting=c.correction is not None),
                status=_status(c, rank, hit, waves.shown_per_timeframe),
                rank=rank,
                score=c.score,
                relative_confidence=output.confidences[i],
                breakdown=_breakdown(c, waves.soft_invalidation_penalty),
                pending=tuple(r.rule.value for r in c.evaluation.validation.pending),
                invalidation=hard_level(count),
                trigger=trigger,
                soft=c.soft,
                soft_crossed=c.soft_crossed,
                targets=zones,
                targets_hit=hit,
                engine_version=engine_version,
                settings_hash=settings_hash,
                parent_id=c.parent_id,
                gaps_beyond=c.gaps_beyond,
                correction=c.correction,
                timed=waves.time_windows,
                window=time_window(count, c.correction) if waves.time_windows else None,
            )
        )
    top_id = built[0].id if built else None

    # Stored scenarios no candidate continues.
    gone: list[tuple[Snapshot, Snapshot | None]] = []  # (old, its terminal snapshot or None)
    current_ids = {s.id for s in current}
    successors: dict[str, str] = {}
    for old in current:
        if old.id in used:
            continue
        final = final_state(old, window, trigger, as_of)
        gone.append((old, final))
    # A departed scenario is not in the set but is not over either: if price crossed its level
    # since, it ends now.
    for old in departed:
        if old.id in used:
            continue
        final = final_state(old, window, trigger, as_of)
        if final is not None:
            gone.append((old, final))
    # Link a wave-extended scenario to the new count that continues it (wave 2 or 4 extending).
    for old, final in gone:
        if final is None or _extension_trigger(old, window, trigger) is None:
            continue
        want = old.complete_points[:-1]
        for i, c in enumerate(cands):
            sid = built[i].id
            if (
                c.sensitivity is old.sensitivity
                and c.count.pattern is old.pattern
                and c.count.direction is old.direction
                and len(_complete(c)) == len(want)
                and _prefix(want, _complete(c), bar, tick)
            ):
                successors[old.id] = sid
                break
    supersedes = {sid: old_id for old_id, sid in successors.items()}

    def update(
        s: Snapshot, prev: Snapshot | None, ev: list[EventRow], marks: list[tuple[str, Snapshot]]
    ) -> None:
        """Events of one candidate snapshot."""
        if prev is None:
            payload = _payload(s)
            if s.id in supersedes:
                payload["supersedes"] = supersedes[s.id]
            ev.append(EventRow(s.id, as_of, ScenarioEventType.CREATED, payload))
            if s.status is ScenarioStatus.COMPLETED:
                ev.append(EventRow(s.id, as_of, ScenarioEventType.COMPLETED, _payload(s)))
                marks.append(("completed", s))
            return
        special = False
        if s.status is ScenarioStatus.COMPLETED and prev.status is not ScenarioStatus.COMPLETED:
            ev.append(EventRow(s.id, as_of, ScenarioEventType.COMPLETED, _payload(s)))
            marks.append(("completed", s))
            special = True
        same_wave = len(prev.points) == len(s.points) and (
            (prev.in_progress and s.in_progress)
            or (prev.correction is not None and s.correction is not None)
        )
        # On a change of wave with counts moving on (#104), zones already passed are recorded
        # but raise no event: a dozen counts moving together would send one each.
        unseen = s.targets_hit if waves.move_on_retrace > 0 else 0
        first = prev.targets_hit if same_wave else unseen
        for z in range(first, s.targets_hit):
            zone = s.targets[z]
            payload = {"zone": z, "low": zone.low, "high": zone.high, "basis": list(zone.basis)}
            if s.correction is not None:
                payload["correction"] = True
            ev.append(EventRow(s.id, as_of, ScenarioEventType.TARGET_HIT, payload))
            marks.append(("target_hit", s))
            special = True
        if not special and s.fingerprint() != prev.fingerprint():
            payload = {**_payload(s), "previous": _payload(prev)}
            ev.append(EventRow(s.id, as_of, ScenarioEventType.RESCORED, payload))

    marks: list[tuple[str, Snapshot]] = []
    created = rescored = 0
    for i, s in enumerate(built):
        prev = matched.get(i)
        head = heads.get(s.id)
        if (
            head is not None
            and head.current
            and head.fingerprint == s.fingerprint()
            and prev is not None
        ):
            continue  # unchanged: nothing written
        snapshots.append(s)
        heads_out.append(
            HeadRow(
                s.id,
                s.status,
                s.rank,
                True,
                head.first_as_of if head is not None else as_of,
                as_of,
                s.fingerprint(),
            )
        )
        before = len(events)
        update(s, prev, events, marks)
        created += prev is None
        rescored += any(e.type is ScenarioEventType.RESCORED for e in events[before:])

    dropped = 0
    for old, final in gone:
        head = heads.get(old.id)
        if final is None:
            # Not in the top set any more and nothing ended it: it leaves the set, keeps its
            # status and writes no snapshot or event (a count that returns keeps its id).
            dropped += 1
            if head is not None:
                heads_out.append(
                    HeadRow(
                        old.id,
                        old.status,
                        None,
                        False,
                        head.first_as_of,
                        head.as_of,
                        head.fingerprint,
                        as_of,
                    )
                )
            continue
        snapshots.append(final)
        heads_out.append(
            HeadRow(
                final.id,
                final.status,
                None,
                False,
                head.first_as_of if head is not None else as_of,
                as_of,
                final.fingerprint(),
                head.left_as_of if head is not None else None,  # an ended count keeps it
            )
        )
        kind, payload = _final_event(
            old, final, window, trigger, successors.get(old.id), top_id, old.id in current_ids
        )
        events.append(EventRow(old.id, as_of, kind, payload))
        if final.status is ScenarioStatus.INVALIDATED:
            marks.append(("invalidated", final))
        elif payload["reason"] == "wave_extended":
            marks.append(("superseded", final))
        elif payload["reason"] == "wick":
            marks.append(("wick", final))

    # Realtime rows: one per important change, one summary per run that wrote snapshots.
    texts = {
        "invalidated": "count invalidated",
        "superseded": "count superseded (wave extended)",
        "wick": "count superseded (wick through the level)",
        "target_hit": "target zone reached",
        "completed": "count completed",
    }
    for what, s in marks:
        detail = (
            f" ({s.invalidation.rule})" if what in ("invalidated", "superseded", "wick") else ""
        )
        feed.append(
            FeedRow(
                s.id,
                {
                    "kind": "superseded" if what == "wick" else what,
                    "instrument": s.instrument,
                    "tf": timeframe.value,
                    "as_of": as_of.isoformat(),
                    "scenario_id": s.id,
                    "rank": s.rank,
                    "position": s.position,
                    "top_id": top_id,
                    "summary": _summary(s, texts[what] + detail),
                },
            )
        )
    if snapshots:
        feed.append(
            FeedRow(
                top_id or snapshots[0].id,
                {
                    "kind": "update",
                    "instrument": instrument.key,
                    "tf": timeframe.value,
                    "as_of": as_of.isoformat(),
                    "created": created,
                    "rescored": rescored,
                    "dropped": dropped,
                    "top_id": top_id,
                    "summary": (
                        f"{instrument.key} {timeframe.value}: {created} new, {rescored} re-ranked,"
                        f" {dropped} dropped"
                    ),
                },
            )
        )
    return Reconciled(
        WaveWrite(tuple(snapshots), tuple(heads_out), tuple(events), tuple(feed)), tuple(built)
    )


def _payload(s: Snapshot) -> dict[str, Any]:
    return {
        "rank": s.rank,
        "status": s.status.value,
        "score": s.score,
        "relative_confidence": s.relative_confidence,
        "position": s.position,
    }


def _wave_extended(old: Snapshot, window: pl.DataFrame, trigger: InvalidationTrigger) -> bool:
    """The count ended because its superseding level was crossed and its fallback was not."""
    lv = old.invalidation
    if lv.outcome != "superseded" or crossed(lv, window, trigger) is None:
        return False
    return lv.fallback is None or crossed(lv.fallback, window, trigger) is None


def _extension_trigger(
    old: Snapshot, window: pl.DataFrame, trigger: InvalidationTrigger
) -> InvalidationTrigger | None:
    """How the count's superseding level was crossed (so a successor is looked for): by the
    trigger, or, under close-beyond, by a wick (trade-through). None when it was not."""
    if _wave_extended(old, window, trigger):
        return trigger
    if _wicked(old.invalidation, window, trigger) and _wave_extended(
        old, window, InvalidationTrigger.TRADE_THROUGH
    ):
        return InvalidationTrigger.TRADE_THROUGH
    return None


def _wicked(lv: Level, window: pl.DataFrame, trigger: InvalidationTrigger) -> bool:
    """With close-beyond, a wick through the level still ends the count: pivots are bar
    extremes, so the search no longer finds it and it can never come back."""
    return (
        trigger is InvalidationTrigger.CLOSE_BEYOND
        and crossed(lv, window, InvalidationTrigger.TRADE_THROUGH) is not None
    )


def final_state(
    old: Snapshot, window: pl.DataFrame, trigger: InvalidationTrigger, as_of: datetime
) -> Snapshot | None:
    """The terminal snapshot of a scenario no candidate continues; None when it leaves the stored
    set silently: price crossed nothing, so it is not over (it may come back). The backtester asks
    this about the counts it follows after they left."""
    lv = old.invalidation
    hit = crossed(lv, window, trigger)
    status = ScenarioStatus.SUPERSEDED
    level: Level = lv
    if hit is not None and lv.outcome == "invalidated":
        status = ScenarioStatus.INVALIDATED
    elif hit is not None and lv.fallback is not None and crossed(lv.fallback, window, trigger):
        status = ScenarioStatus.INVALIDATED
        level = lv.fallback
    elif hit is None and not _wicked(lv, window, trigger):
        return None
    return replace(
        old,
        as_of=as_of,
        status=status,
        rank=None,
        relative_confidence=0.0,
        invalidation=level,
        targets_hit=old.targets_hit,
    )


def _final_event(
    old: Snapshot,
    final: Snapshot,
    window: pl.DataFrame,
    trigger: InvalidationTrigger,
    by: str | None,
    top_id: str | None,
    was_current: bool,
) -> tuple[ScenarioEventType, dict[str, Any]]:
    lv = final.invalidation
    bar_ts = crossed(lv, window, trigger)
    # A departed count keeps the rank it had before it left, so say whether it was still listed.
    base: dict[str, Any] = {"last_rank": old.rank, "top_id": top_id, "was_current": was_current}
    if final.status is ScenarioStatus.INVALIDATED:
        return ScenarioEventType.INVALIDATED, {
            "rule": lv.rule,
            "price": lv.price,
            "trigger": trigger.value,
            "bar_ts": bar_ts.isoformat() if bar_ts is not None else None,
            "reason": "invalidated",
            **base,
        }
    if _wave_extended(old, window, trigger) or (
        old.status is ScenarioStatus.COMPLETED and bar_ts is not None
    ):
        return ScenarioEventType.SUPERSEDED, {
            "reason": "wave_extended",
            "by": by,
            "rule": lv.rule,
            "price": lv.price,
            "bar_ts": bar_ts.isoformat() if bar_ts is not None else None,
            **base,
        }
    # A wick through the level that the trigger (close beyond) does not count: the search dropped
    # the count, so it ends as superseded, not invalidated.
    wick = crossed(lv, window, InvalidationTrigger.TRADE_THROUGH)
    return ScenarioEventType.SUPERSEDED, {
        "reason": "wick",
        "by": by,
        "rule": lv.rule,
        "price": lv.price,
        "bar_ts": wick.isoformat() if wick is not None else None,
        **base,
    }
