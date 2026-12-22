"""Loads the seed list of BTC CME gap levels into the `gap` table (source = 'seed')."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from psycopg_pool import ConnectionPool

from swellchart.db import exact_connection, get_pool
from swellchart.domain import GapStatus
from swellchart.gaps.seed import SeedRow, diff_seed


@dataclass(frozen=True, slots=True)
class SeedSync:
    inserted: int
    updated: int
    deleted: int
    total: int  # seed rows of the instrument after the sync


class SeedStore(Protocol):
    def sync(self, instrument_id: int, rows: Sequence[SeedRow], *, dry_run: bool) -> SeedSync:
        """Makes the instrument's stored seed rows equal `rows`: inserts, updates and deletes."""
        ...


class PostgresSeedStore:
    """The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def sync(self, instrument_id: int, rows: Sequence[SeedRow], *, dry_run: bool) -> SeedSync:
        # One connection, one short transaction; nothing else is opened while it is held.
        pool = self._given or get_pool()
        with exact_connection(pool) as conn, conn.transaction():
            stored = conn.execute(
                "select id, formed_at, fill_target, status, fill_pct, notes from gap "
                "where instrument_id = %s and source = 'seed' order by formed_at for update",
                [instrument_id],
            ).fetchall()
            existing: dict[datetime, tuple[int, SeedRow]] = {
                r[1]: (r[0], SeedRow(r[1], r[2], GapStatus(r[3]), r[4], r[5] or "")) for r in stored
            }
            diff = diff_seed(existing, rows)
            if not dry_run:
                for r in diff.insert:
                    conn.execute(
                        "insert into gap (instrument_id, kind, tier, formed_at, fill_target, "
                        "status, fill_pct, notes, source) "
                        "values (%s, 'cme_session', 'primary', %s, %s, %s, %s, %s, 'seed')",
                        [
                            instrument_id,
                            r.formed_at,
                            r.fill_target,
                            r.status.value,
                            r.fill_pct,
                            r.notes,
                        ],
                    )
                for gid, r in diff.update:
                    conn.execute(
                        "update gap set fill_target = %s, status = %s, fill_pct = %s, notes = %s "
                        "where id = %s and source = 'seed'",
                        [r.fill_target, r.status.value, r.fill_pct, r.notes, gid],
                    )
                if diff.delete:
                    conn.execute(
                        "delete from gap where id = any(%s) and source = 'seed'",
                        [list(diff.delete)],
                    )
        return SeedSync(
            len(diff.insert),
            len(diff.update),
            len(diff.delete),
            len(existing) + len(diff.insert) - len(diff.delete),
        )
