"""Session breaks, session gaps, `gap` events and `1d_session` bars on Postgres."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, cast

import polars as pl
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.data.frame import Instrument
from swellchart.data.store import PostgresCandleStore
from swellchart.db import exact_connection, get_pool
from swellchart.domain import (
    BreakKind,
    Direction,
    GapKind,
    GapStatus,
    GapTier,
    Timeframe,
)
from swellchart.gaps.breaks import FoundBreak
from swellchart.gaps.reconcile import (
    Desired,
    StoredBreak,
    StoredGap,
    diff_scope,
    gap_event_payload,
)
from swellchart.gaps.session_bars import SESSION_TF
from swellchart.gaps.session_gaps import FoundGap

# (15, instrument_id): session-gap writes. 6 is ingest, 7 swings, 11-12 the archive.
GAP_LOCK_NAMESPACE = 15


class _SessionTf:
    """`1d_session` is not an analysis timeframe (it is not in `Timeframe`), but the candle store
    only reads `.value` of the series it is given, and keeps the data version for it too."""

    value = SESSION_TF


_SESSION_TF = cast(Timeframe, _SessionTf())


@dataclass(frozen=True, slots=True)
class Scope:
    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class SessionBarsWrite:
    start: datetime
    end: datetime
    bars: pl.DataFrame  # 1d_session rows to replace that range with


@dataclass(frozen=True, slots=True)
class ReconcileResult:
    breaks_inserted: int = 0
    breaks_updated: int = 0
    breaks_deleted: int = 0
    gaps_inserted: int = 0
    gaps_revised: int = 0
    gaps_deleted: int = 0
    events: int = 0
    session_bars: int = 0

    @property
    def changed(self) -> bool:
        return bool(
            self.breaks_inserted
            or self.breaks_updated
            or self.breaks_deleted
            or self.gaps_inserted
            or self.gaps_revised
            or self.gaps_deleted
        )


@dataclass(frozen=True, slots=True)
class GapSummary:
    breaks: dict[BreakKind, int]
    gaps: dict[tuple[GapTier, GapStatus], int]
    newest_break: datetime | None
    newest_gap: datetime | None
    session_bars: int


class GapStore(Protocol):
    def apply(
        self,
        instrument: Instrument,
        scope: Scope,
        desired: Sequence[Desired],
        bars: SessionBarsWrite | None,
        *,
        emit_events: bool,
    ) -> ReconcileResult:
        """Reconciles the breaks (and their gaps) with ts_close in the scope and replaces the
        1d_session bars in the bars range, in one transaction under lock (15, instrument id)."""
        ...

    def summary(self, instrument_id: int) -> GapSummary: ...


_BREAK_COLUMNS = (
    "id, kind, ts_close, ts_reopen, contract_symbol, last_price_before, first_price_after, "
    "last_bar_at, first_bar_at, notes"
)
_GAP_COLUMNS = (
    "id, session_break_id, kind, tier, formed_at, direction, zone_low, zone_high, fill_target, "
    "contract_symbol, basis_at_formation"
)


def _break(r: Sequence[Any]) -> StoredBreak:
    return StoredBreak(
        r[0], FoundBreak(BreakKind(r[1]), r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9])
    )


def _gap(r: Sequence[Any]) -> StoredGap:
    return StoredGap(
        r[0],
        r[1],
        FoundGap(
            GapKind(r[2]), GapTier(r[3]), r[4], Direction(r[5]), r[6], r[7], r[8], r[9], r[10]
        ),
    )


def _break_params(b: FoundBreak) -> list[Any]:
    return [
        b.kind.value,
        b.ts_close,
        b.ts_reopen,
        b.contract_symbol,
        b.last_price_before,
        b.first_price_after,
        b.last_bar_at,
        b.first_bar_at,
        b.notes,
    ]


def _gap_params(g: FoundGap) -> list[Any]:
    return [
        g.kind.value,
        g.tier.value,
        g.formed_at,
        g.direction.value,
        g.zone_low,
        g.zone_high,
        g.fill_target,
        g.contract_symbol,
        g.basis_at_formation,
    ]


class PostgresGapStore:
    """`GapStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def apply(
        self,
        instrument: Instrument,
        scope: Scope,
        desired: Sequence[Desired],
        bars: SessionBarsWrite | None,
        *,
        emit_events: bool,
    ) -> ReconcileResult:
        # The breaks and gaps are reconciled in one short transaction under lock (15, instrument
        # id). The 1d_session bars follow in their own transaction through the candle store, which
        # keeps the candle data version and change log (#12) right. The two never overlap: no
        # transaction here ever holds a second pool connection. Everything is read before this call.
        counts = dict.fromkeys(ReconcileResult.__dataclass_fields__, 0)
        events: list[tuple[str, dict[str, Any]]] = []
        if scope.start < scope.end:
            with exact_connection(self._pool()) as conn, conn.transaction():
                conn.execute(
                    "select pg_advisory_xact_lock(%s::int, %s::int)",
                    [GAP_LOCK_NAMESPACE, instrument.id],
                )
                self._reconcile(conn, instrument, scope, desired, emit_events, counts, events)
                for ref_id, payload in events:
                    conn.execute(
                        "insert into event (type, ref_id, payload) values ('gap', %s, %s)",
                        [ref_id, Jsonb(payload)],
                    )
            counts["events"] = len(events)
        if bars is not None:
            with PostgresCandleStore(self._pool()).session() as s:
                s.lock_instruments([instrument.id])
                s.replace_range(instrument.id, _SESSION_TF, bars.start, bars.end, bars.bars)
            counts["session_bars"] = bars.bars.height
        return ReconcileResult(**counts)

    def _reconcile(
        self,
        conn: Any,
        instrument: Instrument,
        scope: Scope,
        desired: Sequence[Desired],
        emit_events: bool,
        counts: dict[str, int],
        events: list[tuple[str, dict[str, Any]]],
    ) -> None:
        stored = [
            _break(r)
            for r in conn.execute(
                f"select {_BREAK_COLUMNS} from session_break "  # noqa: S608
                "where instrument_id = %s and ts_close >= %s and ts_close < %s "
                "order by ts_close, id",
                [instrument.id, scope.start, scope.end],
            ).fetchall()
        ]
        gaps = (
            [
                _gap(r)
                for r in conn.execute(
                    f"select {_GAP_COLUMNS} from gap where session_break_id = any(%s)",  # noqa: S608
                    [[s.id for s in stored]],
                ).fetchall()
            ]
            if stored
            else []
        )
        ch = diff_scope(stored, gaps, desired)
        kind_of = {s.id: s.row.kind for s in stored}
        for bid, b in ch.update_breaks:
            kind_of[bid] = b.kind

        def emit(action: Any, gap_id: int, kind: BreakKind, gap: FoundGap) -> None:
            if emit_events and gap.tier is GapTier.PRIMARY:
                events.append((str(gap_id), gap_event_payload(action, instrument.key, kind, gap)))

        for g in ch.delete_gaps:
            emit("removed", g.id, kind_of[g.session_break_id], g.row)
        if ch.delete_gaps:
            conn.execute("delete from gap where id = any(%s)", [[g.id for g in ch.delete_gaps]])
        if ch.delete_breaks:
            conn.execute(
                "delete from session_break where id = any(%s)", [[s.id for s in ch.delete_breaks]]
            )
        for bid, b in ch.update_breaks:
            conn.execute(
                "update session_break set kind = %s, ts_close = %s, ts_reopen = %s, "
                "contract_symbol = %s, last_price_before = %s, first_price_after = %s, "
                "last_bar_at = %s, first_bar_at = %s, notes = %s where id = %s",
                [*_break_params(b), bid],
            )
        for d in ch.insert:
            row = conn.execute(
                "insert into session_break (instrument_id, kind, ts_close, ts_reopen, "
                "contract_symbol, last_price_before, first_price_after, last_bar_at, "
                "first_bar_at, notes) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
                [instrument.id, *_break_params(d.brk)],
            ).fetchone()
            if row is None:
                raise RuntimeError("session_break insert returned no id")
            if d.gap is not None:
                gid = self._insert_gap(conn, instrument.id, row[0], d.gap)
                counts["gaps_inserted"] += 1
                emit("formed", gid, d.brk.kind, d.gap)
        for bid, new_gap in ch.insert_gaps:
            gid = self._insert_gap(conn, instrument.id, bid, new_gap)
            counts["gaps_inserted"] += 1
            emit("formed", gid, kind_of[bid], new_gap)
        for old, new in ch.revise_gaps:
            conn.execute(
                "update gap set kind = %s, tier = %s, formed_at = %s, direction = %s, "
                "zone_low = %s, zone_high = %s, fill_target = %s, contract_symbol = %s, "
                "basis_at_formation = %s, status = 'open', fill_pct = 0, filled_at = null, "
                "max_excursion = null where id = %s",
                [*_gap_params(new), old.id],
            )
            primary = old.row.tier is GapTier.PRIMARY or new.tier is GapTier.PRIMARY
            if emit_events and primary:
                events.append(
                    (
                        str(old.id),
                        gap_event_payload(
                            "revised", instrument.key, kind_of[old.session_break_id], new
                        ),
                    )
                )
        for gid, basis in ch.rebase_gaps:
            conn.execute("update gap set basis_at_formation = %s where id = %s", [basis, gid])
        counts["breaks_inserted"] = len(ch.insert)
        counts["breaks_updated"] = len(ch.update_breaks)
        counts["breaks_deleted"] = len(ch.delete_breaks)
        counts["gaps_revised"] = len(ch.revise_gaps)
        counts["gaps_deleted"] = len(ch.delete_gaps)

    @staticmethod
    def _insert_gap(conn: Any, instrument_id: int, break_id: int, g: FoundGap) -> int:
        row = conn.execute(
            "insert into gap (instrument_id, kind, tier, formed_at, direction, zone_low, "
            "zone_high, fill_target, contract_symbol, basis_at_formation, tf, source, hidden, "
            "session_break_id) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, null, 'computed', "
            "false, %s) returning id",
            [instrument_id, *_gap_params(g), break_id],
        ).fetchone()
        if row is None:
            raise RuntimeError("gap insert returned no id")
        return int(row[0])

    def summary(self, instrument_id: int) -> GapSummary:
        with exact_connection(self._pool()) as conn:
            kinds = conn.execute(
                "select kind, count(*) from session_break where instrument_id = %s group by kind",
                [instrument_id],
            ).fetchall()
            gaps = conn.execute(
                "select tier, status, count(*) from gap where instrument_id = %s "
                "and session_break_id is not null group by tier, status",
                [instrument_id],
            ).fetchall()
            newest = conn.execute(
                "select (select max(ts_close) from session_break where instrument_id = %s), "
                "(select max(formed_at) from gap where instrument_id = %s "
                "and session_break_id is not null), "
                "(select count(*) from candle where instrument_id = %s and tf = %s)",
                [instrument_id, instrument_id, instrument_id, SESSION_TF],
            ).fetchone()
        if newest is None:
            raise RuntimeError("summary returned no row")
        return GapSummary(
            {BreakKind(k): n for k, n in kinds},
            {(GapTier(t), GapStatus(s)): n for t, s, n in gaps},
            newest[0],
            newest[1],
            newest[2],
        )
