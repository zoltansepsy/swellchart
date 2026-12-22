"""Plain data shared by position, search, snapshot and targets: confluence and gap references.

Imports only `domain`, so every waves module can use it without a cycle (spec: Targets,
invalidation and confluence; Gap module › Links to the wave engine).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from swellchart.domain import GapKind, GapTier, Timeframe

ConfluenceKind = Literal["cme_gap", "fvg", "higher_tf"]


@dataclass(frozen=True, slots=True)
class ConfluenceRef:
    """One confluence item that matched a target zone."""

    kind: ConfluenceKind
    ref: str  # gap id (as text) or scenario id
    name: str  # listed by name in the contract; holds no basis-adjusted price, so it is stable
    weight: float  # what it added to the zone's strength
    price: float | None  # a point level as matched (spot equivalent for CME gaps)
    low: float | None  # an FVG's zone
    high: float | None
    raw_price: float | None  # a CME gap's fill target in CME prices (None for FVG and higher_tf)
    tf: Timeframe | None = None  # an FVG's timeframe
    gap_kind: GapKind | None = None  # a gap's kind; None on rows stored before it was kept


@dataclass(frozen=True, slots=True)
class GapRef:
    """An open gap just beyond a count's hard invalidation level."""

    gap_id: int
    kind: GapKind
    name: str
    price: float  # fill target (spot equivalent for CME gaps; approximate)
    distance_pct: float  # |price - level| / level, a fraction


@dataclass(frozen=True, slots=True)
class RawGap:
    """What a NestReader returns: one gap open at `as_of`, in the prices it was stored in."""

    gap_id: int
    instrument_id: int
    kind: GapKind
    tier: GapTier
    tf: Timeframe | None
    formed_at: datetime
    filled_at: datetime | None
    fill_target: float
    zone_low: float | None
    zone_high: float | None


@dataclass(frozen=True, slots=True)
class GapLevel:
    """A RawGap made comparable with the wave instrument's prices."""

    gap: RawGap
    price: float  # fill target, minus the basis for CME gaps when a basis exists
    low: float | None  # the zone, adjusted the same way
    high: float | None
    adjusted: bool
    name: str


def confluence_to_json(r: ConfluenceRef) -> dict[str, Any]:
    return {
        "kind": r.kind,
        "ref": r.ref,
        "name": r.name,
        "weight": r.weight,
        "price": r.price,
        "low": r.low,
        "high": r.high,
        "raw_price": r.raw_price,
        "tf": r.tf.value if r.tf is not None else None,
        "gap_kind": r.gap_kind.value if r.gap_kind is not None else None,
    }


def _opt(raw: Any) -> float | None:
    return float(raw) if raw is not None else None


def confluence_from_json(raw: dict[str, Any]) -> ConfluenceRef:
    return ConfluenceRef(
        raw["kind"],
        str(raw["ref"]),
        raw["name"],
        float(raw["weight"]),
        _opt(raw.get("price")),
        _opt(raw.get("low")),
        _opt(raw.get("high")),
        _opt(raw.get("raw_price")),
        Timeframe(raw["tf"]) if raw.get("tf") is not None else None,
        GapKind(raw["gap_kind"]) if raw.get("gap_kind") is not None else None,
    )


def gapref_to_json(g: GapRef) -> dict[str, Any]:
    return {
        "gap_id": g.gap_id,
        "kind": g.kind.value,
        "name": g.name,
        "price": g.price,
        "distance_pct": g.distance_pct,
    }


def gapref_from_json(raw: dict[str, Any]) -> GapRef:
    return GapRef(
        int(raw["gap_id"]),
        GapKind(raw["kind"]),
        raw["name"],
        float(raw["price"]),
        float(raw["distance_pct"]),
    )
