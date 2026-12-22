"""FVG rows of the `gap` table: reconcile a scope with what detection found."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from psycopg_pool import ConnectionPool

from swellchart.data.frame import Instrument
from swellchart.db import exact_connection, get_pool
from swellchart.domain import Direction, Timeframe
from swellchart.gaps.fill_store import FILL_LOCK_NAMESPACE
from swellchart.gaps.fvg import FoundFvg


@dataclass(frozen=True, slots=True)
class FvgScope:
    after: datetime | None  # the FVGs with after < formed_at <= through are reconciled
    through: datetime


@dataclass(frozen=True, slots=True)
class Hide:
    through: datetime | None  # FVGs with formed_at <= through are hidden; None hides nothing


@dataclass(frozen=True, slots=True)
class FvgChanges:
    inserted: int = 0
    revised: int = 0
    deleted: int = 0
    hidden: int = 0
    shown: int = 0

    @property
    def changed(self) -> bool:
        return bool(self.inserted or self.revised or self.deleted or self.hidden or self.shown)


@dataclass(frozen=True, slots=True)
class StoredFvg:
    id: int
    formed_at: datetime
    identity: tuple[object, ...]


@dataclass(frozen=True, slots=True)
class FvgDiff:
    delete: list[int]
    revise: list[tuple[int, FoundFvg]]
    insert: list[FoundFvg]


def diff_fvgs(stored: Sequence[StoredFvg], desired: Sequence[FoundFvg]) -> FvgDiff:
    """By formed_at, with exact identity equality."""
    by_time = {s.formed_at: s for s in stored}
    wanted = {d.formed_at: d for d in desired}
    delete = [s.id for s in stored if s.formed_at not in wanted]
    revise = [
        (by_time[t].id, d)
        for t, d in wanted.items()
        if t in by_time and by_time[t].identity != d.identity()
    ]
    insert = [d for t, d in wanted.items() if t not in by_time]
    return FvgDiff(delete, revise, insert)


def is_hidden(formed_at: datetime, hide: Hide | None) -> bool:
    return hide is not None and hide.through is not None and formed_at <= hide.through


class FvgStore(Protocol):
    def reconcile(
        self,
        instrument: Instrument,
        tf: Timeframe,
        scope: FvgScope,
        desired: Sequence[FoundFvg],
        hide: Hide | None,
    ) -> FvgChanges:
        """Makes the stored FVGs of (instrument, tf) in the scope equal `desired`: deletes the
        vanished ones, revises (and resets the fill state of) those whose identity changed,
        inserts the new ones. With `hide`, also sets `hidden` on every FVG of the series formed up
        to the scope's end."""
        ...


class PostgresFvgStore:
    """`FvgStore` on Postgres, in one transaction under lock (16, instrument id)."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def reconcile(
        self,
        instrument: Instrument,
        tf: Timeframe,
        scope: FvgScope,
        desired: Sequence[FoundFvg],
        hide: Hide | None,
    ) -> FvgChanges:
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute(
                "select pg_advisory_xact_lock(%s::int, %s::int)",
                [FILL_LOCK_NAMESPACE, instrument.id],
            )
            rows = conn.execute(
                "select id, formed_at, direction, zone_low, zone_high, fill_target, "
                "contract_symbol from gap where instrument_id = %s and kind = 'fvg' and tf = %s "
                "and (%s::timestamptz is null or formed_at > %s) and formed_at <= %s",
                [instrument.id, tf.value, scope.after, scope.after, scope.through],
            ).fetchall()
            stored = [
                StoredFvg(r[0], r[1], (Direction(r[2]), r[3], r[4], r[5], r[6])) for r in rows
            ]
            d = diff_fvgs(stored, desired)
            if d.delete:
                conn.execute("delete from gap where id = any(%s)", [d.delete])
            if d.revise:
                ids = [i for i, _ in d.revise]
                conn.execute("delete from gap_fill where gap_id = any(%s)", [ids])
                with conn.cursor() as cur:
                    cur.executemany(
                        "update gap set direction = %s, zone_low = %s, zone_high = %s, "
                        "fill_target = %s, contract_symbol = %s, status = 'open', fill_pct = 0, "
                        "filled_at = null, max_excursion = null where id = %s",
                        [
                            [
                                f.direction.value,
                                f.zone_low,
                                f.zone_high,
                                f.fill_target,
                                f.contract_symbol,
                                i,
                            ]
                            for i, f in d.revise
                        ],
                    )
            if d.insert:
                with conn.cursor() as cur:
                    cur.executemany(
                        "insert into gap (instrument_id, kind, tier, tf, formed_at, direction, "
                        "zone_low, zone_high, fill_target, contract_symbol, source, hidden) "
                        "values (%s, 'fvg', 'minor', %s, %s, %s, %s, %s, %s, %s, 'computed', %s)",
                        [
                            [
                                instrument.id,
                                tf.value,
                                f.formed_at,
                                f.direction.value,
                                f.zone_low,
                                f.zone_high,
                                f.fill_target,
                                f.contract_symbol,
                                is_hidden(f.formed_at, hide),
                            ]
                            for f in d.insert
                        ],
                    )
            hidden = shown = 0
            if hide is not None:
                hidden, shown = self._hide(conn, instrument, tf, scope, hide)
        return FvgChanges(len(d.insert), len(d.revise), len(d.delete), hidden, shown)

    @staticmethod
    def _hide(
        conn: Any, instrument: Instrument, tf: Timeframe, scope: FvgScope, hide: Hide
    ) -> tuple[int, int]:
        rows = conn.execute(
            "update gap set hidden = (%s::timestamptz is not null and formed_at <= %s) "
            "where instrument_id = %s and kind = 'fvg' and tf = %s and formed_at <= %s "
            "and hidden is distinct from (%s::timestamptz is not null and formed_at <= %s) "
            "returning hidden",
            [hide.through, hide.through, instrument.id, tf.value, scope.through,
             hide.through, hide.through],
        ).fetchall()  # fmt: skip
        hidden = sum(1 for r in rows if r[0])
        return hidden, len(rows) - hidden
