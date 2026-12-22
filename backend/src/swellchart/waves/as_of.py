"""The stored counts as they stood at a past time (replay): read from the append-only snapshots.

`scenario` holds one row per change of a count (primary key `(id, as_of)`) and every change of
rank or status writes one, because rank is part of the fingerprint. So the set at T is, per
count, its newest snapshot at or before T, for the counts that had started, had not ended and had
not left the top ranks by T. No migration and no new table.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any, Protocol

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from swellchart.data.timeframes import ORDER
from swellchart.db import exact_connection, get_pool
from swellchart.domain import Timeframe
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.store import MemoryScenarioStore

# The snapshot columns of `store._SELECT_SNAPSHOT`, with the head columns fixed: a replayed count
# is current by definition. A test keeps the two lists equal.
_COLUMNS = (
    "s.id, s.as_of, s.instrument_id, s.tf, s.degree, s.pattern, s.direction, s.position, "
    "s.labels, s.status, s.rank, s.score, s.relative_confidence, s.score_breakdown, "
    "s.invalidation, s.targets, s.parent_id, s.engine_version, s.settings_hash, "
    "i.key as instrument_key"
)
_HEAD_COLUMNS = "true as head_current, null::timestamptz as head_left_as_of"

_AS_OF_SQL = (
    f"select {_COLUMNS}, {_HEAD_COLUMNS} "  # noqa: S608 - constants only
    "from scenario_head h "
    "join instrument i on i.id = h.instrument_id "
    "cross join lateral ("
    "select * from scenario x where x.id = h.id and x.as_of <= %(as_of)s "
    "order by x.as_of desc limit 1"
    ") s "
    "where h.instrument_id = %(instrument_id)s "
    "and h.tf = any(%(tfs)s) "
    "and h.first_as_of <= %(as_of)s "
    "and (h.left_as_of is null or h.left_as_of > %(as_of)s) "
    # A count that ended (not current, no `left_as_of`) ended at `h.as_of` with a rank-less
    # snapshot: from then on it cannot show, so its history is not probed.
    "and (h.current or h.left_as_of is not null or h.as_of > %(as_of)s) "
    "and s.rank is not null"
)


class AsOfReader(Protocol):
    def list_as_of(
        self, instrument_id: int, instrument: str, tfs: Sequence[Timeframe], as_of: datetime
    ) -> list[Snapshot]:
        """The stored set per timeframe (ORDER), then rank, as it stood at `as_of`."""
        ...


def set_as_of(snaps: Iterable[Snapshot]) -> list[Snapshot]:
    """Per timeframe, one count per rank: the newest snapshot holding it. Drops rank None.
    Returns copies with current=True and left_as_of=None, sorted like `list_current`."""
    best: dict[tuple[Timeframe, int], Snapshot] = {}
    for s in snaps:
        if s.rank is None:
            continue
        key = (s.timeframe, s.rank)
        held = best.get(key)
        if held is None or (s.as_of, s.id) > (held.as_of, held.id):
            best[key] = s
    out = [replace(s, current=True, left_as_of=None) for s in best.values()]
    return sorted(out, key=lambda s: (ORDER.index(s.timeframe), s.rank or 0))


class PostgresAsOfReader:
    """`AsOfReader` on Postgres. The pool is looked up lazily, so tests can pass their own.

    One primary-key lookup per head of the instrument and timeframes after the filters on
    `first_as_of` and `left_as_of`; if it gets slow with months of history, add an index on
    `scenario_head (instrument_id, tf)`."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def list_as_of(
        self, instrument_id: int, instrument: str, tfs: Sequence[Timeframe], as_of: datetime
    ) -> list[Snapshot]:
        params: dict[str, Any] = {
            "as_of": as_of,
            "instrument_id": instrument_id,
            "tfs": [t.value for t in tfs],
        }
        with (
            exact_connection(self._given or get_pool()) as conn,
            conn.cursor(row_factory=dict_row) as cur,
        ):
            cur.execute(_AS_OF_SQL, params)
            rows = cur.fetchall()
        return set_as_of(Snapshot.from_row(r, r["instrument_key"]) for r in rows)


class MemoryAsOfReader:
    """The same rules over a `MemoryScenarioStore`, for tests."""

    def __init__(self, store: MemoryScenarioStore) -> None:
        self._store = store

    def list_as_of(
        self, instrument_id: int, instrument: str, tfs: Sequence[Timeframe], as_of: datetime
    ) -> list[Snapshot]:
        s = self._store
        found: list[Snapshot] = []
        for h in s.heads.values():
            iid, tf = s.series[h.id]
            if iid != instrument_id or tf not in tfs:
                continue
            if h.first_as_of > as_of:
                continue
            if h.left_as_of is not None and h.left_as_of <= as_of:
                continue
            if not h.current and h.left_as_of is None and h.as_of <= as_of:
                continue  # ended by `as_of`
            times = [t for (i, t) in s.snapshots if i == h.id and t <= as_of]
            if not times:
                continue
            found.append(s.snapshots[(h.id, max(times))])
        return set_as_of(found)


def get_as_of_reader() -> AsOfReader:
    return PostgresAsOfReader()
