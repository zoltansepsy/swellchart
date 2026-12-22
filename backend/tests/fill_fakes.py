"""In-memory stores for the fill tracker and FVG tests, built to behave like the Postgres ones."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

import polars as pl

from swellchart.data.frame import Instrument
from swellchart.domain import BreakKind, Direction, GapKind, GapStatus, GapTier, Timeframe
from swellchart.gaps.fill_store import (
    FillSaveResult,
    FillWrite,
    TrackedGap,
    emits_events,
    fill_event_payload,
)
from swellchart.gaps.fills import FillGap, FillState, fill_action
from swellchart.gaps.fvg import FoundFvg
from swellchart.gaps.fvg_store import (
    FvgChanges,
    FvgScope,
    Hide,
    StoredFvg,
    diff_fvgs,
    is_hidden,
)
from swellchart.gaps.job import history_chunks
from tests.data_fakes import MemoryCandleStore


@dataclass
class GapRow:
    id: int
    instrument_id: int
    kind: GapKind
    tier: GapTier
    tf: Timeframe | None
    formed_at: datetime
    direction: Direction
    zone_low: float
    zone_high: float
    fill_target: float
    contract_symbol: str | None
    break_kind: BreakKind | None
    source: str = "computed"
    hidden: bool = False
    status: GapStatus = GapStatus.OPEN
    fill_pct: float = 0.0
    filled_at: datetime | None = None
    max_excursion: float | None = None

    def fill_gap(self) -> FillGap:
        return FillGap(
            self.id, self.kind, self.tier, self.direction, self.zone_low, self.zone_high,
            self.fill_target, self.contract_symbol, self.formed_at,
        )  # fmt: skip

    def identity(self) -> tuple[object, ...]:
        return self.fill_gap().identity()


@dataclass
class CheckpointRow:
    identity: tuple[object, ...]
    checkpoint_at: datetime
    state: FillState


class MemoryFillStore:
    """FillStore over a dict of gap rows, with the same identity check, cascade, event rules and
    `greatest` watermark as the Postgres store. `MemoryFvgStore` shares its rows."""

    def __init__(self) -> None:
        self.gaps: dict[int, GapRow] = {}
        self.checkpoints: dict[int, CheckpointRow] = {}
        self.marks: dict[int, datetime] = {}
        self.events: list[dict[str, Any]] = []
        self.saves: list[tuple[int, int, bool]] = []  # instrument id, writes, emit_events
        self.row_writes = 0  # gap rows whose fill fields changed
        self.checkpoint_writes = 0
        self._next = 1
        self.before_save: Any = None  # a hook: runs between a read and the save

    def _id(self) -> int:
        self._next += 1
        return self._next

    # Test helpers -------------------------------------------------------------------------

    def add_session_gap(
        self,
        instrument: Instrument,
        formed_at: datetime,
        *,
        direction: Direction = Direction.UP,
        zone_low: float = 100.0,
        zone_high: float = 110.0,
        kind: GapKind = GapKind.CME_SESSION,
        tier: GapTier = GapTier.PRIMARY,
        contract: str | None = "Z",
        break_kind: BreakKind = BreakKind.WEEKEND,
        source: str = "computed",
    ) -> int:
        gid = self._id()
        target = zone_low if direction is Direction.UP else zone_high
        self.gaps[gid] = GapRow(
            gid, instrument.id, kind, tier, None, formed_at, direction, zone_low, zone_high,
            target, contract, break_kind, source,
        )  # fmt: skip
        return gid

    def add_fvg(
        self,
        instrument: Instrument,
        tf: Timeframe,
        formed_at: datetime,
        *,
        direction: Direction = Direction.UP,
        zone_low: float = 100.0,
        zone_high: float = 110.0,
        contract: str | None = None,
        hidden: bool = False,
    ) -> int:
        gid = self._id()
        target = zone_low if direction is Direction.UP else zone_high
        self.gaps[gid] = GapRow(
            gid, instrument.id, GapKind.FVG, GapTier.MINOR, tf, formed_at, direction, zone_low,
            zone_high, target, contract, None, hidden=hidden,
        )  # fmt: skip
        return gid

    def revise(self, gid: int, **identity: Any) -> None:
        """As #15's reconcile does: new identity, fill fields reset, the checkpoint left behind."""
        row = self.gaps[gid]
        self.gaps[gid] = replace(
            row, **identity, status=GapStatus.OPEN, fill_pct=0.0, filled_at=None,
            max_excursion=None,
        )  # fmt: skip

    def delete(self, gid: int) -> None:
        del self.gaps[gid]
        self.checkpoints.pop(gid, None)

    def row(self, gid: int) -> GapRow:
        return self.gaps[gid]

    # FillStore ----------------------------------------------------------------------------

    def watermark(self, instrument_id: int) -> datetime | None:
        return self.marks.get(instrument_id)

    def _tracked(self, row: GapRow, *, with_checkpoint: bool) -> TrackedGap:
        gap = row.fill_gap()
        cp = self.checkpoints.get(row.id)
        valid = with_checkpoint and cp is not None and cp.identity == gap.identity()
        return TrackedGap(
            gap, row.break_kind, (cp.checkpoint_at, cp.state) if valid and cp else None
        )

    def trackable(self, instrument_id: int) -> list[TrackedGap]:
        out = []
        for row in sorted(self.gaps.values(), key=lambda r: (r.formed_at, r.id)):
            if row.instrument_id != instrument_id or row.source != "computed":
                continue
            t = self._tracked(row, with_checkpoint=True)
            if t.checkpoint is not None and t.checkpoint[1].filled_at is not None:
                continue
            out.append(t)
        return out

    def computed(self, instrument_id: int, since: datetime | None) -> list[TrackedGap]:
        return [
            self._tracked(r, with_checkpoint=False)
            for r in sorted(self.gaps.values(), key=lambda r: (r.formed_at, r.id))
            if r.instrument_id == instrument_id
            and r.source == "computed"
            and (since is None or r.formed_at >= since)
        ]

    def save(
        self,
        instrument: Instrument,
        writes: Sequence[FillWrite],
        tracked_until: datetime,
        *,
        emit_events: bool,
        history: bool = False,
    ) -> FillSaveResult:
        if self.before_save is not None:
            hook, self.before_save = self.before_save, None
            hook()
        self.saves.append((instrument.id, len(writes), emit_events))
        changed = checkpoints = stale = events = 0
        mark = self.marks.get(instrument.id)
        rows = not (history and mark is not None and mark > tracked_until)
        for w in writes:
            row = self.gaps.get(w.gap.id)
            if row is None or row.identity() != w.gap.identity():
                stale += 1
                continue
            stored = self.checkpoints.get(row.id)
            stored_at = (
                stored.checkpoint_at if stored and stored.identity == row.identity() else None
            )
            if w.guard and stored_at != w.read_checkpoint_at:
                stale += 1
                continue
            res = w.result
            # Behind the watermark a history save writes the row only for a final fill.
            if (rows or w.checkpoint.filled_at is not None) and (
                row.status, row.fill_pct, row.filled_at, row.max_excursion
            ) != (
                res.status, res.fill_pct, res.filled_at, res.max_excursion,
            ):  # fmt: skip
                action = fill_action(row.status, res.status)
                if action and emit_events and rows and w.may_emit and emits_events(w.gap):
                    payload = fill_event_payload(action, instrument.key, w)
                    self.events.append({"ref_id": str(row.id), **payload})
                    events += 1
                row.status, row.fill_pct = res.status, res.fill_pct
                row.filled_at, row.max_excursion = res.filled_at, res.max_excursion
                changed += 1
            if w.new_checkpoint:
                self.checkpoints[row.id] = CheckpointRow(
                    w.gap.identity(), w.checkpoint_at, replace(w.checkpoint, entered_at=None)
                )
                checkpoints += 1
        self.marks[instrument.id] = max(self.marks.get(instrument.id, tracked_until), tracked_until)
        self.row_writes += changed
        self.checkpoint_writes += checkpoints
        return FillSaveResult(changed, checkpoints, stale, events)


class MinutesOf:
    """The tracker's MinuteReader over a MemoryCandleStore's 1m bars."""

    def __init__(self, store: MemoryCandleStore) -> None:
        self._store = store
        self.reads: list[tuple[int, datetime, datetime]] = []

    def read(self, instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        self.reads.append((instrument.id, start, end))
        with self._store.session() as s:
            return s.read_range(instrument.id, Timeframe.M1, start, end)


class MonthSplitter:
    """A MonthSource over a MemoryCandleStore's 1m bars, cut at UTC months."""

    def __init__(self, store: MemoryCandleStore) -> None:
        self._store = store
        self.calls = 0

    def iter_months(
        self, instrument: Instrument, start: datetime, end: datetime
    ) -> Iterator[pl.DataFrame]:
        self.calls += 1
        for lo, hi in history_chunks(start, end):
            with self._store.session() as s:
                frame = s.read_range(instrument.id, Timeframe.M1, lo, hi)
            if not frame.is_empty():
                yield frame


class MemoryFvgStore:
    """FvgStore over a MemoryFillStore's gap rows (one set of rows, as in one database)."""

    def __init__(self, rows: MemoryFillStore) -> None:
        self.rows = rows
        self.calls: list[tuple[int, Timeframe, FvgScope, int, Hide | None]] = []

    def reconcile(
        self,
        instrument: Instrument,
        tf: Timeframe,
        scope: FvgScope,
        desired: Sequence[FoundFvg],
        hide: Hide | None,
    ) -> FvgChanges:
        self.calls.append((instrument.id, tf, scope, len(desired), hide))
        gaps = self.rows.gaps
        inside = [
            r
            for r in gaps.values()
            if r.instrument_id == instrument.id
            and r.kind is GapKind.FVG
            and r.tf is tf
            and (scope.after is None or r.formed_at > scope.after)
            and r.formed_at <= scope.through
        ]
        d = diff_fvgs([StoredFvg(r.id, r.formed_at, r.identity()[1:]) for r in inside], desired)
        for gid in d.delete:
            self.rows.delete(gid)
        for gid, f in d.revise:
            self.rows.revise(
                gid,
                direction=f.direction,
                zone_low=f.zone_low,
                zone_high=f.zone_high,
                fill_target=f.fill_target,
                contract_symbol=f.contract_symbol,
            )
            self.rows.checkpoints.pop(gid, None)
        for f in d.insert:
            self.rows.add_fvg(
                instrument,
                tf,
                f.formed_at,
                direction=f.direction,
                zone_low=f.zone_low,
                zone_high=f.zone_high,
                contract=f.contract_symbol,
                hidden=is_hidden(f.formed_at, hide),
            )
        hidden = shown = 0
        if hide is not None:
            for r in gaps.values():
                if (
                    r.instrument_id == instrument.id
                    and r.kind is GapKind.FVG
                    and r.tf is tf
                    and r.formed_at <= scope.through
                    and r.hidden != is_hidden(r.formed_at, hide)
                ):
                    r.hidden = not r.hidden
                    hidden, shown = hidden + r.hidden, shown + (not r.hidden)
        return FvgChanges(len(d.insert), len(d.revise), len(d.delete), hidden, shown)
