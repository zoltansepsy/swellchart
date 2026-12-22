"""An in-memory GapStore that applies `diff_scope`, for the detector and CLI tests."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import polars as pl

from swellchart.data.frame import Instrument, empty_candles
from swellchart.domain import BreakKind, GapStatus, GapTier
from swellchart.gaps.reconcile import (
    Desired,
    StoredBreak,
    StoredGap,
    diff_scope,
    gap_event_payload,
)
from swellchart.gaps.session_gaps import FoundGap
from swellchart.gaps.store import GapSummary, ReconcileResult, Scope, SessionBarsWrite


class MemoryGapStore:
    def __init__(self) -> None:
        self.breaks: dict[int, StoredBreak] = {}
        self.break_instrument: dict[int, int] = {}
        self.gaps: dict[int, StoredGap] = {}
        self.status: dict[int, GapStatus] = {}  # the fill state #16 owns; revised gaps reset it
        self.events: list[dict[str, Any]] = []
        self.session_bars: dict[int, pl.DataFrame] = {}
        self.applied: list[tuple[int, Scope, bool]] = []
        self._next = 1

    def _id(self) -> int:
        self._next += 1
        return self._next

    def apply(
        self,
        instrument: Instrument,
        scope: Scope,
        desired: Sequence[Desired],
        bars: SessionBarsWrite | None,
        *,
        emit_events: bool,
    ) -> ReconcileResult:
        self.applied.append((instrument.id, scope, emit_events))
        n = dict.fromkeys(ReconcileResult.__dataclass_fields__, 0)
        events: list[dict[str, Any]] = []
        if scope.start < scope.end:
            stored = [
                b
                for b in self.breaks.values()
                if self.break_instrument[b.id] == instrument.id
                and scope.start <= b.row.ts_close < scope.end
            ]
            ids = {b.id for b in stored}
            gaps = [g for g in self.gaps.values() if g.session_break_id in ids]
            ch = diff_scope(stored, gaps, desired)
            kind_of = {b.id: b.row.kind for b in stored}

            def emit(action: Any, gid: int, kind: BreakKind, gap: FoundGap) -> None:
                if emit_events and gap.tier is GapTier.PRIMARY:
                    events.append(
                        {"ref_id": str(gid), **gap_event_payload(action, instrument.key, kind, gap)}
                    )

            for g in ch.delete_gaps:
                emit("removed", g.id, kind_of[g.session_break_id], g.row)
                del self.gaps[g.id]
            for b in ch.delete_breaks:
                del self.breaks[b.id]
            for bid, brk in ch.update_breaks:
                self.breaks[bid] = StoredBreak(bid, brk)
                kind_of[bid] = brk.kind
            for d in ch.insert:
                bid = self._id()
                self.breaks[bid] = StoredBreak(bid, d.brk)
                self.break_instrument[bid] = instrument.id
                if d.gap is not None:
                    gid = self._id()
                    self.gaps[gid] = StoredGap(gid, bid, d.gap)
                    self.status[gid] = GapStatus.OPEN
                    n["gaps_inserted"] += 1
                    emit("formed", gid, d.brk.kind, d.gap)
            for bid, gap in ch.insert_gaps:
                gid = self._id()
                self.gaps[gid] = StoredGap(gid, bid, gap)
                self.status[gid] = GapStatus.OPEN
                n["gaps_inserted"] += 1
                emit("formed", gid, kind_of[bid], gap)
            for old, new in ch.revise_gaps:
                self.gaps[old.id] = StoredGap(old.id, old.session_break_id, new)
                self.status[old.id] = GapStatus.OPEN
                primary = old.row.tier is GapTier.PRIMARY or new.tier is GapTier.PRIMARY
                if emit_events and primary:
                    events.append(
                        {
                            "ref_id": str(old.id),
                            **gap_event_payload(
                                "revised", instrument.key, kind_of[old.session_break_id], new
                            ),
                        }
                    )
            for gid, basis in ch.rebase_gaps:
                g = self.gaps[gid]
                self.gaps[gid] = StoredGap(
                    gid, g.session_break_id, replace(g.row, basis_at_formation=basis)
                )
            n["breaks_inserted"] = len(ch.insert)
            n["breaks_updated"] = len(ch.update_breaks)
            n["breaks_deleted"] = len(ch.delete_breaks)
            n["gaps_revised"] = len(ch.revise_gaps)
            n["gaps_deleted"] = len(ch.delete_gaps)
        self.events.extend(events)
        n["events"] = len(events)
        if bars is not None:
            have = self.session_bars.get(instrument.id, empty_candles())
            keep = have.filter((pl.col("ts_open") < bars.start) | (pl.col("ts_open") >= bars.end))
            self.session_bars[instrument.id] = pl.concat([keep, bars.bars]).sort("ts_open")
            n["session_bars"] = bars.bars.height
        return ReconcileResult(**n)

    def summary(self, instrument_id: int) -> GapSummary:
        mine = [b for b in self.breaks.values() if self.break_instrument[b.id] == instrument_id]
        kinds: dict[BreakKind, int] = {}
        for b in mine:
            kinds[b.row.kind] = kinds.get(b.row.kind, 0) + 1
        ids = {b.id for b in mine}
        gaps: dict[tuple[GapTier, GapStatus], int] = {}
        for g in self.gaps.values():
            if g.session_break_id in ids:
                key = (g.row.tier, self.status[g.id])
                gaps[key] = gaps.get(key, 0) + 1
        return GapSummary(
            kinds,
            gaps,
            max((b.row.ts_close for b in mine), default=None),
            max(
                (g.row.formed_at for g in self.gaps.values() if g.session_break_id in ids),
                default=None,
            ),
            self.session_bars.get(instrument_id, empty_candles()).height,
        )
