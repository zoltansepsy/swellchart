"""A scenario snapshot: one count as of one closed bar, as stored in `scenario` and served by the
API (spec: Elliott Wave engine › Lifecycle, Output contract; Core tables).

Snapshots are append-only; `fingerprint()` is what decides that a new one is worth writing.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from swellchart.contract import (
    CalibratedLikelihood,
    Invalidation,
    InvalidationGap,
    ScenarioOut,
    TargetZone,
    TimeWindow,
    Wave,
    WavePoint,
)
from swellchart.domain import (
    Degree,
    Direction,
    InvalidationTrigger,
    Pattern,
    PivotKind,
    ScenarioStatus,
    Sensitivity,
    Timeframe,
)
from swellchart.settings import PriceScale
from swellchart.swings.model import Pivot
from swellchart.waves import notation
from swellchart.waves.model import WaveCount
from swellchart.waves.position import Level, Zone
from swellchart.waves.progress import Correction
from swellchart.waves.refs import (
    GapRef,
    confluence_from_json,
    confluence_to_json,
    gapref_from_json,
    gapref_to_json,
)
from swellchart.waves.timing import TimeWindow as Window


def pivot_to_json(p: Pivot) -> list[Any]:
    return [
        p.ts.isoformat(),
        p.price,
        p.kind.value,
        p.confirmed_at.isoformat() if p.confirmed_at is not None else None,
    ]


def pivot_from_json(raw: list[Any]) -> Pivot:
    ts, price, kind, confirmed = raw
    return Pivot(
        datetime.fromisoformat(ts),
        float(price),
        PivotKind(kind),
        datetime.fromisoformat(confirmed) if confirmed is not None else None,
    )


def level_to_json(level: Level | None) -> dict[str, Any] | None:
    if level is None:
        return None
    return {
        "price": level.price,
        "side": level.side,
        "inclusive": level.inclusive,
        "rule": level.rule,
        "outcome": level.outcome,
        "since": level.since.isoformat(),
        "fallback": level_to_json(level.fallback),
        "after_exceeding": level.after_exceeding,
    }


def level_from_json(raw: Mapping[str, Any] | None) -> Level | None:
    if raw is None:
        return None
    return Level(
        float(raw["price"]),
        raw["side"],
        bool(raw["inclusive"]),
        raw["rule"],
        raw["outcome"],
        datetime.fromisoformat(raw["since"]),
        level_from_json(raw.get("fallback")),
        raw.get("after_exceeding"),
    )


def correction_to_json(c: Correction) -> dict[str, Any]:
    return {
        "extreme": pivot_to_json(c.extreme),
        "a": pivot_to_json(c.a) if c.a is not None else None,
        "b": pivot_to_json(c.b) if c.b is not None else None,
    }


def correction_from_json(raw: Mapping[str, Any] | None) -> Correction | None:
    if raw is None:
        return None
    a, b = raw.get("a"), raw.get("b")
    return Correction(
        pivot_from_json(raw["extreme"]),
        pivot_from_json(a) if a is not None else None,
        pivot_from_json(b) if b is not None else None,
    )


def window_to_json(w: Window) -> dict[str, str]:
    return {
        "start": w.start.isoformat(),
        "likely": w.likely.isoformat(),
        "end": w.end.isoformat(),
        "basis": w.basis,
    }


def window_from_json(raw: Mapping[str, str] | None) -> Window | None:
    if raw is None:
        return None
    start, likely, end = (datetime.fromisoformat(raw[k]) for k in ("start", "likely", "end"))
    return Window(start, likely, end, raw["basis"])


def _rounded(value: float, digits: int) -> float:
    return round(value, digits)


@dataclass(frozen=True, slots=True)
class Snapshot:
    id: str
    as_of: datetime
    instrument_id: int
    instrument: str  # key
    timeframe: Timeframe
    sensitivity: Sensitivity
    degree: Degree
    scale: PriceScale
    pattern: Pattern
    direction: Direction
    points: tuple[Pivot, ...]  # P0..Pk (Pk = the in-progress end when in_progress)
    in_progress: bool
    subwave: tuple[int, int] | None
    position: str
    status: ScenarioStatus
    rank: int | None
    score: float
    relative_confidence: float  # 0.0 once it left the stored set
    breakdown: dict[str, float]  # guideline -> 0..1; penalty_<name> and soft_invalidation negative
    pending: tuple[str, ...]  # WaveRule values still pending
    invalidation: Level
    trigger: InvalidationTrigger
    soft: Level | None
    soft_crossed: bool
    targets: tuple[Zone, ...]
    targets_hit: int
    engine_version: str
    settings_hash: str
    # Filled by the store, not part of the content. `current`: the head's flag, whether the
    # scenario is in the stored set (a departed or ended one shows no rank). On a history row it
    # is derived from the snapshot itself (not ended), so its stored rank is kept.
    # `left_as_of`: when the head left the set, on the head's own row only.
    current: bool = True
    left_as_of: datetime | None = None
    # The scenario of the next higher timeframe this count lies inside (#22); None when none fits.
    parent_id: str | None = None
    # Open gaps just beyond the hard invalidation level (#22).
    gaps_beyond: tuple[GapRef, ...] = ()
    # What follows a finished motive pattern (#104); None unless counts move on.
    correction: Correction | None = None
    # Time windows are on (#104), and this count's; None when there is nothing to compare with.
    timed: bool = False
    window: Window | None = None

    @property
    def complete_points(self) -> tuple[Pivot, ...]:
        return self.points[:-1] if self.in_progress else self.points

    @property
    def wave(self) -> int | None:
        """The wave in progress (1-based); None for a complete count."""
        return len(self.points) - 1 if self.in_progress else None

    def count(self) -> WaveCount:
        return WaveCount(self.pattern, self.direction, self.points, self.scale, self.in_progress)

    def fingerprint(self) -> str:
        """Content hash without `as_of`, `current` and the in-progress end. The end moves every bar;
        the chart extends the wave in progress from the candles: the non-spike extreme since the
        stored end's bar (inclusive), which equals the engine's provisional end on the same series.
        (Not the extreme since the wave began: a wave that groups finer legs can have an earlier
        sub-leg extreme.)"""
        content: dict[str, Any] = {
            "status": self.status.value,
            "rank": self.rank,
            "score": _rounded(self.score, 6),
            "confidence": _rounded(self.relative_confidence, 3),
            "position": self.position,
            "subwave": self.subwave,
            "degree": self.degree.value,
            "sensitivity": self.sensitivity.value,
            "pattern": self.pattern.value,
            "direction": self.direction.value,
            "points": [(p.ts.isoformat(), p.price) for p in self.complete_points],
            "in_progress": self.in_progress,
            "wave": self.wave,
            "invalidation": [self.invalidation.price, self.invalidation.rule, self.trigger.value],
            "soft": [self.soft.price, self.soft_crossed] if self.soft is not None else None,
            "targets": [
                [z.low, z.high, list(z.basis), z.strength, [r.name for r in z.confluence]]
                for z in self.targets
            ],
            "targets_hit": self.targets_hit,
            "breakdown": {k: _rounded(v, 6) for k, v in sorted(self.breakdown.items())},
            "parent": self.parent_id,
            "gaps_beyond": [g.gap_id for g in self.gaps_beyond],
        }
        if self.correction is not None:
            # Not its extreme: that moves every bar.
            content["correction"] = [
                None if p is None else [p.ts.isoformat(), p.price]
                for p in (self.correction.a, self.correction.b)
            ]
        if self.timed:
            content["window"] = None if self.window is None else window_to_json(self.window)
        text = json.dumps(content, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode()).hexdigest()

    def to_contract(
        self, children: Sequence[str] = (), calibrated: CalibratedLikelihood | None = None
    ) -> ScenarioOut:
        count = self.count()
        wave = self.wave
        waves: list[Wave] = []
        for i in range(1, len(self.points)):
            start, end = self.points[i - 1], self.points[i]
            waves.append(
                Wave(
                    label=count.labels[i - 1],
                    notation=notation.label(count.labels[i - 1], self.degree),
                    start=WavePoint(ts=start.ts, price=start.price, provisional=False),
                    end=WavePoint(ts=end.ts, price=end.price, provisional=end.confirmed_at is None),
                    confirmed=wave is None or i < wave,
                )
            )
        window = None
        if self.window is not None:
            w = self.window
            window = TimeWindow(start=w.start, likely=w.likely, end=w.end, basis=w.basis)
        return ScenarioOut(
            scenario_id=self.id,
            instrument=self.instrument,
            timeframe=self.timeframe,
            degree=self.degree,
            pattern=self.pattern,
            direction=self.direction,
            position=self.position,
            position_notation=notation.position(
                count, self.subwave, self.degree, correcting=self.correction is not None
            ),
            waves=waves,
            invalidation=Invalidation(
                price=self.invalidation.price,
                rule=self.invalidation.rule,
                trigger=self.trigger,
                gaps_beyond=[
                    InvalidationGap(
                        gap_id=g.gap_id,
                        kind=g.kind,
                        name=g.name,
                        price=g.price,
                        distance_pct=g.distance_pct,
                    )
                    for g in self.gaps_beyond
                ],
            ),
            targets=[
                TargetZone(
                    zone=(z.low, z.high),
                    basis=list(z.basis),
                    strength=z.strength,
                    confluence=[r.name for r in z.confluence],
                    window=window,
                )
                for z in self.targets
            ],
            time_windows=self.timed,
            score=self.score,
            relative_confidence=self.relative_confidence,
            score_breakdown=dict(self.breakdown),
            parent_id=self.parent_id,
            children=list(children),
            as_of=self.as_of,
            status=self.status,
            rank=self.rank if self.current else None,
            current=self.current,
            left_as_of=self.left_as_of if not self.current else None,
            calibrated=calibrated,
        )

    def to_row(self) -> dict[str, Any]:
        """The `scenario` table's columns (json columns as plain dicts and lists)."""
        count = self.count()
        labels = {
            "sensitivity": self.sensitivity.value,
            "scale": self.scale,
            "in_progress": self.in_progress,
            "points": [pivot_to_json(p) for p in self.points],
            "wave_labels": list(count.labels),
            "subwave": list(self.subwave) if self.subwave is not None else None,
            "pending": list(self.pending),
            "soft": level_to_json(self.soft),
            "soft_crossed": self.soft_crossed,
            "targets_hit": self.targets_hit,
        }
        if self.correction is not None:
            labels["correction"] = correction_to_json(self.correction)
        if self.timed:  # only when on: without it the row is as before
            labels["window"] = None if self.window is None else window_to_json(self.window)
        invalidation = {
            **(level_to_json(self.invalidation) or {}),
            "trigger": self.trigger.value,
            "gaps_beyond": [gapref_to_json(g) for g in self.gaps_beyond],
        }
        targets = [
            {
                "zone": [z.low, z.high],
                "basis": list(z.basis),
                "strength": z.strength,
                "confluence": [r.name for r in z.confluence],
                "refs": [confluence_to_json(r) for r in z.confluence],
            }
            for z in self.targets
        ]
        return {
            "id": self.id,
            "as_of": self.as_of,
            "instrument_id": self.instrument_id,
            "tf": self.timeframe.value,
            "degree": self.degree.value,
            "pattern": self.pattern.value,
            "direction": self.direction.value,
            "position": self.position,
            "labels": labels,
            "status": self.status.value,
            "rank": self.rank,
            "score": self.score,
            "relative_confidence": self.relative_confidence,
            "score_breakdown": dict(self.breakdown),
            "invalidation": invalidation,
            "targets": targets,
            "parent_id": self.parent_id,
            "engine_version": self.engine_version,
            "settings_hash": self.settings_hash,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any], instrument: str) -> Snapshot:
        labels = row["labels"]
        inv = row["invalidation"]
        subwave = labels.get("subwave")
        return cls(
            id=row["id"],
            as_of=row["as_of"],
            instrument_id=row["instrument_id"],
            instrument=instrument,
            timeframe=Timeframe(row["tf"]),
            sensitivity=Sensitivity(labels["sensitivity"]),
            degree=Degree(row["degree"]),
            scale=labels["scale"],
            pattern=Pattern(row["pattern"]),
            direction=Direction(row["direction"]),
            points=tuple(pivot_from_json(p) for p in labels["points"]),
            in_progress=bool(labels["in_progress"]),
            subwave=(int(subwave[0]), int(subwave[1])) if subwave is not None else None,
            position=row["position"],
            status=ScenarioStatus(row["status"]),
            rank=row["rank"],
            score=row["score"],
            relative_confidence=row["relative_confidence"],
            breakdown={k: float(v) for k, v in row["score_breakdown"].items()},
            pending=tuple(labels.get("pending", ())),
            invalidation=_required(level_from_json(inv)),
            trigger=InvalidationTrigger(inv["trigger"]),
            soft=level_from_json(labels.get("soft")),
            soft_crossed=bool(labels.get("soft_crossed", False)),
            targets=tuple(
                Zone(
                    float(t["zone"][0]),
                    float(t["zone"][1]),
                    tuple(t["basis"]),
                    t["strength"],
                    tuple(confluence_from_json(r) for r in t.get("refs", ())),
                )
                for t in row["targets"]
            ),
            targets_hit=int(labels.get("targets_hit", 0)),
            engine_version=row["engine_version"],
            settings_hash=row["settings_hash"],
            current=bool(row.get("head_current", True)),
            left_as_of=row.get("head_left_as_of"),
            parent_id=row.get("parent_id"),
            gaps_beyond=tuple(gapref_from_json(g) for g in inv.get("gaps_beyond", ())),
            correction=correction_from_json(labels.get("correction")),
            timed="window" in labels,
            window=window_from_json(labels.get("window")),
        )


def _required(level: Level | None) -> Level:
    if level is None:
        raise ValueError("a snapshot needs its invalidation level")
    return level
