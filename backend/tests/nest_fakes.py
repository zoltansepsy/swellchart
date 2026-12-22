"""Fixtures for the nesting tests: snapshots from legs, seeded timeframe sets, raw gaps."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta

from swellchart.data.frame import Instrument
from swellchart.data.timeframes import bucket_start
from swellchart.domain import (
    Degree,
    Direction,
    GapKind,
    GapTier,
    InvalidationTrigger,
    Pattern,
    PivotKind,
    ScenarioStatus,
    Sensitivity,
    Timeframe,
)
from swellchart.settings import PriceScale
from swellchart.swings.model import Pivot
from swellchart.waves.lifecycle import HeadRow, WaveWrite
from swellchart.waves.model import PATTERN_WAVES
from swellchart.waves.position import Level, Zone, hard_level, position_text
from swellchart.waves.refs import GapRef, RawGap
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.store import ScenarioStore, WaveState
from tests.data_fakes import BINANCE
from tests.wave_fakes import T0


def snap(
    sid: str,
    tf: Timeframe,
    degree: Degree,
    legs: Sequence[tuple[float, float]],
    *,
    pattern: Pattern = Pattern.IMPULSE,
    direction: Direction = Direction.UP,
    in_progress: bool = True,
    rank: int | None = 1,
    status: ScenarioStatus = ScenarioStatus.ACTIVE,
    score: float = 0.7,
    confidence: float = 0.5,
    scale: PriceScale = "linear",
    parent_id: str | None = None,
    targets: tuple[Zone, ...] = (),
    gaps_beyond: tuple[GapRef, ...] = (),
    subwave: tuple[int, int] | None = None,
    as_of: datetime | None = None,
    current: bool = True,
    breakdown: dict[str, float] | None = None,
    instrument: Instrument = BINANCE,
) -> Snapshot:
    """A snapshot from (hours since T0, price) legs; kinds alternate from the direction."""
    kind = PivotKind.LOW if direction is Direction.UP else PivotKind.HIGH
    pivots: list[Pivot] = []
    for i, (hours, price) in enumerate(legs):
        ts = T0 + timedelta(hours=hours)
        last = i == len(legs) - 1
        confirmed = None if last and in_progress else ts + timedelta(hours=1)
        pivots.append(Pivot(ts, float(price), kind, confirmed))
        kind = PivotKind.HIGH if kind is PivotKind.LOW else PivotKind.LOW
    if len(legs) - 1 > len(PATTERN_WAVES[pattern]):
        raise ValueError("too many legs for the pattern")
    s = Snapshot(
        id=sid,
        as_of=as_of or T0 + timedelta(days=60),
        instrument_id=instrument.id,
        instrument=instrument.key,
        timeframe=tf,
        sensitivity=Sensitivity.COARSE,
        degree=degree,
        scale=scale,
        pattern=pattern,
        direction=direction,
        points=tuple(pivots),
        in_progress=in_progress,
        subwave=subwave,
        position="",
        status=status,
        rank=rank,
        score=score,
        relative_confidence=confidence,
        breakdown=breakdown if breakdown is not None else {"w2_retrace": score},
        pending=(),
        invalidation=T0_LEVEL,
        trigger=InvalidationTrigger.TRADE_THROUGH,
        soft=None,
        soft_crossed=False,
        targets=targets,
        targets_hit=0,
        engine_version="t",
        settings_hash="h",
        current=current,
        parent_id=parent_id,
        gaps_beyond=gaps_beyond,
    )
    count = s.count()
    return replace(s, invalidation=hard_level(count), position=position_text(count, subwave))


T0_LEVEL = Level(0.0, "below", False, "", "invalidated", T0)  # replaced by the count's own


def seed_set(
    store: ScenarioStore,
    tf: Timeframe,
    snaps: Sequence[Snapshot],
    as_of: datetime,
    *,
    instrument_id: int = BINANCE.id,
    timed_out: bool = False,
) -> None:
    """Write a current set and a `wave_state` row as the waves step would have left them."""
    heads: list[HeadRow] = []
    rewritten: list[Snapshot] = []
    for s in snaps:
        s2 = _with(s, as_of)
        rewritten.append(s2)
        heads.append(
            HeadRow(s2.id, s2.status, s2.rank, s2.current, as_of, as_of, s2.fingerprint(), None)
        )
    with store.session(instrument_id, tf) as session:
        session.write(instrument_id, tf, WaveWrite(tuple(rewritten), tuple(heads), (), ()))
        session.save_state(
            instrument_id,
            tf,
            WaveState(as_of, "t", "h", as_of.date(), timed_out, {}, {}),
        )


def _with(s: Snapshot, as_of: datetime) -> Snapshot:
    return replace(s, as_of=as_of)


def parents_for(
    top: Snapshot, as_of: datetime, *, rank: int = 1, instrument: Instrument = BINANCE
) -> list[Snapshot]:
    """Two 4h parents (one per 4h degree) whose wave 3 starts where `top`, a 1h impulse, starts,
    so that count nests in it, aligned."""
    p0 = top.points[0]
    hours = (bucket_start(p0.ts, Timeframe.H4) - T0).total_seconds() / 3600
    legs = [
        (hours - 200, p0.price - 100),
        (hours - 100, p0.price - 10),
        (hours, p0.price),
        (hours + 60, p0.price + 1000),
    ]
    return [
        snap(
            f"{instrument.key.split('@')[0].lower()}-4h-00000{i}",
            Timeframe.H4,
            degree,
            legs,
            rank=rank,
            as_of=as_of,
            instrument=instrument,
        )
        for i, degree in ((1, Degree.INTERMEDIATE), (2, Degree.MINOR))
    ]


def raw_gap(
    gap_id: int,
    fill_target: float,
    *,
    kind: GapKind = GapKind.CME_SESSION,
    tier: GapTier = GapTier.PRIMARY,
    tf: Timeframe | None = None,
    formed_at: datetime | None = None,
    filled_at: datetime | None = None,
    zone: tuple[float, float] | None = None,
    instrument_id: int = 4,
) -> RawGap:
    return RawGap(
        gap_id,
        instrument_id,
        kind,
        tier,
        tf,
        formed_at or T0,
        filled_at,
        fill_target,
        zone[0] if zone else None,
        zone[1] if zone else None,
    )
