"""Reconciling computed session breaks and gaps with the stored ones, and the `gap` events. Pure."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from swellchart.domain import BreakKind, Direction
from swellchart.gaps.breaks import FoundBreak
from swellchart.gaps.session_gaps import FoundGap


@dataclass(frozen=True, slots=True)
class Desired:
    brk: FoundBreak
    gap: FoundGap | None


@dataclass(frozen=True, slots=True)
class StoredBreak:
    id: int
    row: FoundBreak


@dataclass(frozen=True, slots=True)
class StoredGap:
    id: int
    session_break_id: int
    row: FoundGap


@dataclass(frozen=True, slots=True)
class ScopeChanges:
    delete_gaps: tuple[StoredGap, ...] = ()
    delete_breaks: tuple[StoredBreak, ...] = ()
    update_breaks: tuple[tuple[int, FoundBreak], ...] = ()
    insert: tuple[Desired, ...] = ()  # new breaks, each with its gap if any
    insert_gaps: tuple[tuple[int, FoundGap], ...] = ()  # new gap on a kept break
    revise_gaps: tuple[tuple[StoredGap, FoundGap], ...] = ()  # identity changed: fill state reset
    rebase_gaps: tuple[tuple[int, float | None], ...] = ()  # only basis_at_formation changed

    def __bool__(self) -> bool:
        return any(
            (
                self.delete_gaps,
                self.delete_breaks,
                self.update_breaks,
                self.insert,
                self.insert_gaps,
                self.revise_gaps,
                self.rebase_gaps,
            )
        )


def _eq(a: object, b: object) -> bool:
    if isinstance(a, int | float) and isinstance(b, int | float) and not isinstance(a, bool):
        return math.isclose(a, b, rel_tol=1e-9)
    return a == b


def _same(a: Sequence[object], b: Sequence[object]) -> bool:
    return len(a) == len(b) and all(_eq(x, y) for x, y in zip(a, b, strict=True))


def _key(b: FoundBreak) -> tuple[str, object]:
    return (b.contract_symbol, b.ts_close)


def diff_scope(
    existing: Sequence[StoredBreak], gaps: Sequence[StoredGap], desired: Sequence[Desired]
) -> ScopeChanges:
    """What turns the stored rows of a scope into the desired ones. The key is
    (contract_symbol, ts_close)."""
    stored = {_key(s.row): s for s in existing}
    gap_of = {g.session_break_id: g for g in gaps}
    want = {_key(d.brk): d for d in desired}

    delete_gaps: list[StoredGap] = []
    delete_breaks: list[StoredBreak] = []
    update_breaks: list[tuple[int, FoundBreak]] = []
    insert: list[Desired] = []
    insert_gaps: list[tuple[int, FoundGap]] = []
    revise: list[tuple[StoredGap, FoundGap]] = []
    rebase: list[tuple[int, float | None]] = []

    for key, old in stored.items():
        if key not in want:
            if (g := gap_of.get(old.id)) is not None:
                delete_gaps.append(g)
            delete_breaks.append(old)
    for key, d in want.items():
        s = stored.get(key)
        if s is None:
            insert.append(d)
            continue
        if not _same(s.row.stored(), d.brk.stored()):
            update_breaks.append((s.id, d.brk))
        g = gap_of.get(s.id)
        if d.gap is not None and g is None:
            insert_gaps.append((s.id, d.gap))
        elif d.gap is None and g is not None:
            delete_gaps.append(g)
        elif d.gap is not None and g is not None:
            if not _same(g.row.identity(), d.gap.identity()):
                revise.append((g, d.gap))
            elif not _eq(g.row.basis_at_formation, d.gap.basis_at_formation):
                rebase.append((g.id, d.gap.basis_at_formation))
    return ScopeChanges(
        tuple(delete_gaps),
        tuple(delete_breaks),
        tuple(update_breaks),
        tuple(insert),
        tuple(insert_gaps),
        tuple(revise),
        tuple(rebase),
    )


def gap_event_payload(
    action: Literal["formed", "revised", "removed"],
    instrument_key: str,
    break_kind: BreakKind,
    gap: FoundGap,
) -> dict[str, Any]:
    """The `payload` of an `event` row of type 'gap' (ref_id is the gap id)."""
    pct = abs(gap.zone_high - gap.zone_low) / gap.fill_target * 100 if gap.fill_target else 0.0
    direction = "up" if gap.direction is Direction.UP else "down"
    if action == "removed":
        summary = f"{instrument_key}: {break_kind.value} gap of {gap.formed_at:%Y-%m-%d} removed"
    else:
        verb = "revised: " if action == "revised" else ""
        summary = (
            f"{instrument_key}: {verb}{break_kind.value} gap {direction} {pct:.2f}%, fill target "
            f"{gap.fill_target:,.2f} ({gap.contract_symbol})"
        )
    return {
        "action": action,
        "instrument": instrument_key,
        "break_kind": break_kind.value,
        "kind": gap.kind.value,
        "tier": gap.tier.value,
        "direction": gap.direction.value,
        "zone_low": gap.zone_low,
        "zone_high": gap.zone_high,
        "fill_target": gap.fill_target,
        "formed_at": gap.formed_at.isoformat(),
        "contract_symbol": gap.contract_symbol,
        "basis_at_formation": gap.basis_at_formation,
        "summary": summary,
    }
