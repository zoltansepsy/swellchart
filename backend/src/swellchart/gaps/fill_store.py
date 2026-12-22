"""Where the fill tracker keeps its state: the fill fields of the `gap` row, one `gap_fill`
checkpoint per gap, the per-instrument watermark and the `gap` events."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.data.frame import Instrument
from swellchart.db import exact_connection, get_pool
from swellchart.domain import BreakKind, Direction, GapKind, GapStatus, GapTier
from swellchart.gaps.fills import FillAction, FillGap, FillResult, FillState, fill_action
from swellchart.gaps.store import GAP_LOCK_NAMESPACE

# (16, instrument_id): fill and FVG writes. 6 is ingest, 7 swings, 11-12 the archive, 15 session
# gaps, 20 wave search. A fill write takes 15 first, then 16, and never the reverse.
FILL_LOCK_NAMESPACE = 16
BATCH = 2_000


@dataclass(frozen=True, slots=True)
class TrackedGap:
    gap: FillGap
    break_kind: BreakKind | None
    # The stored state if it is still for this gap (its identity matches); None otherwise.
    checkpoint: tuple[datetime, FillState] | None

    @property
    def tracked(self) -> bool:
        return self.checkpoint is not None


@dataclass(frozen=True, slots=True)
class FillWrite:
    gap: FillGap
    break_kind: BreakKind | None
    result: FillResult
    checkpoint_at: datetime
    checkpoint: FillState
    new_checkpoint: bool  # differs from the stored one: upsert gap_fill
    may_emit: bool  # tracked before, or formed shortly before the previous watermark
    # A live write is a compare-and-set on the checkpoint it read (None: it read none): if the
    # stored one is another (a backfill wrote it meanwhile), the gap is left to the next run.
    guard: bool = False
    read_checkpoint_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class FillSaveResult:
    rows_changed: int = 0
    checkpoints: int = 0
    stale: int = 0
    events: int = 0


class FillStore(Protocol):
    def watermark(self, instrument_id: int) -> datetime | None: ...

    def trackable(self, instrument_id: int) -> list[TrackedGap]:
        """Computed gaps of the instrument, except those with a valid final checkpoint, ordered by
        formed_at, id."""
        ...

    def computed(self, instrument_id: int, since: datetime | None) -> list[TrackedGap]:
        """Every computed gap with formed_at >= since, checkpoint None: for history."""
        ...

    def save(
        self,
        instrument: Instrument,
        writes: Sequence[FillWrite],
        tracked_until: datetime,
        *,
        emit_events: bool,
        history: bool = False,
    ) -> FillSaveResult:
        """Writes the fill fields, checkpoints and events, and moves the watermark up to
        `tracked_until`. A write whose gap vanished or changed identity since it was read is
        dropped, and so is a guarded one whose checkpoint changed. A `history` save whose
        `tracked_until` is behind the stored watermark (a live run got ahead of it) writes the
        checkpoints only: the next live run resumes from them and writes the rows. Events:
        `fill_action(stored status, new status)` for session gaps, when `emit_events` and
        the write `may_emit`."""
        ...


def fill_event_payload(action: FillAction, instrument_key: str, w: FillWrite) -> dict[str, Any]:
    """The `payload` of an `event` row of type 'gap' (ref_id is the gap id)."""
    g, r = w.gap, w.result
    label = w.break_kind.value if w.break_kind else g.kind.value
    head = f"{instrument_key}: {label} gap {g.direction.value} of {g.formed_at:%Y-%m-%d}"
    tail = f"{g.fill_target:,.2f} ({g.contract_symbol})"
    if action == "filled":
        summary = f"{head} filled at {tail}"
    elif action == "partial":
        summary = f"{head} {r.fill_pct:.0%} filled, target {tail}"
    else:
        summary = f"{head} is {r.status.value} again (revised data), target {tail}"
    return {
        "action": action,
        "instrument": instrument_key,
        "break_kind": w.break_kind.value if w.break_kind else None,
        "kind": g.kind.value,
        "tier": g.tier.value,
        "direction": g.direction.value,
        "zone_low": g.zone_low,
        "zone_high": g.zone_high,
        "fill_target": g.fill_target,
        "formed_at": g.formed_at.isoformat(),
        "contract_symbol": g.contract_symbol,
        "status": r.status.value,
        "fill_pct": r.fill_pct,
        "filled_at": r.filled_at.isoformat() if r.filled_at else None,
        "entered_at": r.entered_at.isoformat() if r.entered_at else None,
        "max_excursion": r.max_excursion,
        "summary": summary,
    }


def emits_events(gap: FillGap) -> bool:
    """Session gaps of both tiers raise `gap` events (as #15's formed/revised/removed do): the
    `alerts.minor_gaps` rule needs the minor ones. FVGs raise none."""
    return gap.kind is not GapKind.FVG


_SELECT = (
    "select g.id, g.kind, g.tier, g.direction, g.zone_low, g.zone_high, g.fill_target, "
    "g.contract_symbol, g.formed_at, b.kind, "
    "(f.gap_id is not null and f.formed_at = g.formed_at and f.direction = g.direction "
    "and f.zone_low = g.zone_low and f.zone_high = g.zone_high and f.fill_target = g.fill_target "
    "and f.contract_symbol is not distinct from g.contract_symbol) as valid, "
    "f.checkpoint_at, f.seg_contract, f.seg_low, f.seg_high, f.deepest, f.farthest, f.filled_at, "
    "f.entered_at "
    "from gap g left join gap_fill f on f.gap_id = g.id "
    "left join session_break b on b.id = g.session_break_id "
    "where g.instrument_id = %s and g.source = 'computed' and g.direction is not null "
)


def _tracked(r: Sequence[Any], *, with_checkpoint: bool) -> TrackedGap:
    gap = FillGap(r[0], GapKind(r[1]), GapTier(r[2]), Direction(r[3]), r[4], r[5], r[6], r[7], r[8])
    checkpoint = None
    if with_checkpoint and r[10]:
        checkpoint = (r[11], FillState(r[12], r[13], r[14], r[15], r[16], r[17], r[18]))
    return TrackedGap(gap, BreakKind(r[9]) if r[9] else None, checkpoint)


class PostgresFillStore:
    """`FillStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def watermark(self, instrument_id: int) -> datetime | None:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select tracked_until from gap_fill_watermark where instrument_id = %s",
                [instrument_id],
            ).fetchone()
        return row[0] if row else None

    def trackable(self, instrument_id: int) -> list[TrackedGap]:
        # Not final: a gap whose checkpoint is for it and already filled needs no more scans.
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                _SELECT + "and not coalesce(f.filled_at is not null and "
                "(f.formed_at = g.formed_at and f.direction = g.direction "
                "and f.zone_low = g.zone_low and f.zone_high = g.zone_high "
                "and f.fill_target = g.fill_target "
                "and f.contract_symbol is not distinct from g.contract_symbol), false) "
                "order by g.formed_at, g.id",
                [instrument_id],
            ).fetchall()
        return [_tracked(r, with_checkpoint=True) for r in rows]

    def computed(self, instrument_id: int, since: datetime | None) -> list[TrackedGap]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                _SELECT + "and (%s::timestamptz is null or g.formed_at >= %s) "
                "order by g.formed_at, g.id",
                [instrument_id, since, since],
            ).fetchall()
        return [_tracked(r, with_checkpoint=False) for r in rows]

    def save(
        self,
        instrument: Instrument,
        writes: Sequence[FillWrite],
        tracked_until: datetime,
        *,
        emit_events: bool,
        history: bool = False,
    ) -> FillSaveResult:
        # Everything was read before this call. Each batch is one short transaction under the
        # session-gap lock and then ours (always in this order), and takes no second pool
        # connection: nothing here reads candles.
        batches = [writes[i : i + BATCH] for i in range(0, len(writes), BATCH)] or [[]]
        changed = checkpoints = stale = events = 0
        for n, batch in enumerate(batches):
            with exact_connection(self._pool()) as conn, conn.transaction():
                for ns in (GAP_LOCK_NAMESPACE, FILL_LOCK_NAMESPACE):
                    conn.execute(
                        "select pg_advisory_xact_lock(%s::int, %s::int)", [ns, instrument.id]
                    )
                rows = True
                if history:
                    mark = conn.execute(
                        "select tracked_until from gap_fill_watermark where instrument_id = %s",
                        [instrument.id],
                    ).fetchone()
                    rows = mark is None or mark[0] <= tracked_until
                c, k, s, e = self._save_batch(conn, instrument, batch, emit_events, rows)
                changed, checkpoints, stale, events = (
                    changed + c,
                    checkpoints + k,
                    stale + s,
                    events + e,
                )
                if n == len(batches) - 1:
                    conn.execute(
                        "insert into gap_fill_watermark (instrument_id, tracked_until) "
                        "values (%s, %s) on conflict (instrument_id) do update set "
                        "tracked_until = greatest(gap_fill_watermark.tracked_until, "
                        "excluded.tracked_until), updated_at = now()",
                        [instrument.id, tracked_until],
                    )
        return FillSaveResult(changed, checkpoints, stale, events)

    @staticmethod
    def _save_batch(
        conn: Any,
        instrument: Instrument,
        batch: Sequence[FillWrite],
        emit_events: bool,
        rows: bool,
    ) -> tuple[int, int, int, int]:
        if not batch:
            return 0, 0, 0, 0
        current = {
            r[0]: r
            for r in conn.execute(
                "select id, formed_at, direction, zone_low, zone_high, fill_target, "
                "contract_symbol, status, fill_pct, filled_at, max_excursion, "
                "(select case when f.formed_at = g.formed_at and f.direction = g.direction "
                "and f.zone_low = g.zone_low and f.zone_high = g.zone_high "
                "and f.fill_target = g.fill_target "
                "and f.contract_symbol is not distinct from g.contract_symbol "
                "then f.checkpoint_at end from gap_fill f where f.gap_id = g.id) "
                "from gap g where id = any(%s)",
                [[w.gap.id for w in batch]],
            ).fetchall()
        }
        updates: list[list[Any]] = []
        checkpoints: list[list[Any]] = []
        events: list[list[Any]] = []
        stale = 0
        for w in batch:
            r = current.get(w.gap.id)
            if r is None or (r[1], Direction(r[2]), r[3], r[4], r[5], r[6]) != w.gap.identity():
                stale += 1
                continue
            if w.guard and r[11] != w.read_checkpoint_at:
                stale += 1
                continue
            res = w.result
            # Behind the watermark a history save writes the row only for a final fill: no live
            # run revisits such a gap, so its row would stay open for good.
            if (rows or w.checkpoint.filled_at is not None) and (
                GapStatus(r[7]), r[8], r[9], r[10]
            ) != (
                res.status, res.fill_pct, res.filled_at, res.max_excursion
            ):  # fmt: skip
                updates.append(
                    [res.status.value, res.fill_pct, res.filled_at, res.max_excursion, w.gap.id]
                )
                action = fill_action(GapStatus(r[7]), res.status)
                if action and emit_events and rows and w.may_emit and emits_events(w.gap):
                    events.append(
                        [
                            str(w.gap.id),
                            Jsonb(fill_event_payload(action, instrument.key, w)),
                        ]
                    )
            if w.new_checkpoint:
                s = w.checkpoint
                g = w.gap
                checkpoints.append(
                    [
                        g.id, g.formed_at, g.direction.value, g.zone_low, g.zone_high,
                        g.fill_target, g.contract_symbol, w.checkpoint_at, s.seg_contract,
                        s.seg_low, s.seg_high, s.deepest, s.farthest, s.filled_at, s.entered_at,
                    ]
                )  # fmt: skip
        with conn.cursor() as cur:
            if updates:
                cur.executemany(
                    "update gap set status = %s, fill_pct = %s, filled_at = %s, "
                    "max_excursion = %s where id = %s",
                    updates,
                )
            if checkpoints:
                cur.executemany(
                    "insert into gap_fill (gap_id, formed_at, direction, zone_low, zone_high, "
                    "fill_target, contract_symbol, checkpoint_at, seg_contract, seg_low, "
                    "seg_high, deepest, farthest, filled_at, entered_at) "
                    "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "on conflict (gap_id) do update set formed_at = excluded.formed_at, "
                    "direction = excluded.direction, zone_low = excluded.zone_low, "
                    "zone_high = excluded.zone_high, fill_target = excluded.fill_target, "
                    "contract_symbol = excluded.contract_symbol, "
                    "checkpoint_at = excluded.checkpoint_at, seg_contract = excluded.seg_contract, "
                    "seg_low = excluded.seg_low, seg_high = excluded.seg_high, "
                    "deepest = excluded.deepest, farthest = excluded.farthest, "
                    "filled_at = excluded.filled_at, entered_at = excluded.entered_at",
                    checkpoints,
                )
            if events:
                cur.executemany(
                    "insert into event (type, ref_id, payload) values ('gap', %s, %s)", events
                )
        return len(updates), len(checkpoints), stale, len(events)
