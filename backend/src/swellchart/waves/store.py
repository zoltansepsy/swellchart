"""Scenario snapshots, heads, events and the search state on Postgres (spec: Core tables;
Elliott Wave engine › Lifecycle), psycopg 3.

`ScenarioStore.session` is the transactional write path of the pipeline's waves step: one
connection, one transaction, the (instrument, timeframe) advisory lock held, and everything the
step reads and writes goes through it (a second pool connection under the lock could deadlock a
small pool). The API reads without the lock. `MemoryScenarioStore` mirrors the SQL for tests and
the backtester.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any, Protocol

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.data.timeframes import ORDER
from swellchart.db import exact_connection, get_pool
from swellchart.domain import (
    Direction,
    Pattern,
    ScenarioEventType,
    ScenarioStatus,
    Sensitivity,
    Timeframe,
)
from swellchart.swings.store import lock_key
from swellchart.waves.lifecycle import TERMINAL, EventRow, HeadRow, WaveWrite
from swellchart.waves.search import LevelState, Partial
from swellchart.waves.snapshot import Snapshot, pivot_from_json, pivot_to_json

# Advisory-lock namespace for wave writes, one lock per (instrument, timeframe). Used so far: 6
# ingest, 7 swings, 11 and 12 archive, 15 session gaps.
WAVE_LOCK_NAMESPACE = 20


@dataclass(frozen=True, slots=True)
class WaveState:
    as_of: datetime  # the newest as_of the step ran for
    engine_version: str
    settings_hash: str
    restarted_on: date  # UTC date of the last full restart
    timed_out: bool
    last_pivot: dict[Sensitivity, datetime | None]  # newest confirmed pivot ts per level
    levels: dict[Sensitivity, LevelState]  # coarse, medium
    # Hash of the other timeframes' counts and the open gaps the last search read (#22).
    nest_fingerprint: str | None = None


class WaveSession(Protocol):
    """One connection and transaction with the (instrument, timeframe) lock held."""

    def load_state(self, instrument_id: int, tf: Timeframe) -> WaveState | None: ...

    def save_state(self, instrument_id: int, tf: Timeframe, state: WaveState) -> None: ...

    def touch_state(self, instrument_id: int, tf: Timeframe, as_of: datetime) -> None:
        """Only the as_of moved (nothing was searched); the stored search is not rewritten."""
        ...

    def current(
        self, instrument_id: int, tf: Timeframe, instrument: str
    ) -> tuple[list[Snapshot], dict[str, HeadRow]]:
        """The stored set (rank order) and its heads."""
        ...

    def departed(
        self, instrument_id: int, tf: Timeframe, since: datetime
    ) -> tuple[list[Snapshot], dict[str, HeadRow]]:
        """Scenarios that left the stored set without ending (not current, not invalidated or
        superseded) and whose latest snapshot is `since` or newer, with their heads."""
        ...

    def next_id(self, instrument: str, tf: Timeframe) -> str: ...

    def write(self, instrument_id: int, tf: Timeframe, write: WaveWrite) -> None: ...


class ScenarioStore(Protocol):
    def session(self, instrument_id: int, tf: Timeframe) -> AbstractContextManager[WaveSession]: ...

    def list_current(
        self, instrument_id: int, instrument: str, tfs: Sequence[Timeframe]
    ) -> list[Snapshot]:
        """The stored set per timeframe (ORDER), then rank."""
        ...

    def list_by_status(
        self,
        instrument_id: int,
        instrument: str,
        tfs: Sequence[Timeframe],
        statuses: Sequence[ScenarioStatus],
        limit: int,
    ) -> list[Snapshot]:
        """The latest snapshots of scenarios in these statuses, newest as_of first."""
        ...

    def get(self, scenario_id: str) -> Snapshot | None: ...

    def history(self, scenario_id: str, limit: int) -> tuple[list[Snapshot], bool]:
        """The latest `limit` snapshots, oldest first, and whether older ones exist."""
        ...

    def events(self, scenario_id: str, limit: int) -> list[EventRow]:
        """The latest `limit` events, oldest first."""
        ...


def scenario_id(instrument: str, tf: Timeframe, n: int) -> str:
    return f"{instrument.lower().replace('@', '-')}-{tf.value}-{n:06d}"


# State (de)serialization ----


def _partial_to_json(e: Partial) -> dict[str, Any]:
    return {
        "pattern": e.pattern.value,
        "direction": e.direction.value,
        "points": [pivot_to_json(p) for p in e.points],
        "extreme": pivot_to_json(e.extreme) if e.extreme is not None else None,
        "complete": e.complete,
        "closed_by": pivot_to_json(e.closed_by) if e.closed_by is not None else None,
        "score": e.score,
    }


def _partial_from_json(raw: dict[str, Any]) -> Partial:
    return Partial(
        Pattern(raw["pattern"]),
        Direction(raw["direction"]),
        tuple(pivot_from_json(p) for p in raw["points"]),
        pivot_from_json(raw["extreme"]) if raw["extreme"] is not None else None,
        bool(raw["complete"]),
        pivot_from_json(raw["closed_by"]) if raw["closed_by"] is not None else None,
        float(raw["score"]),
    )


def _iso(ts: datetime | None) -> str | None:
    return ts.isoformat() if ts is not None else None


def _ts(raw: str | None) -> datetime | None:
    return datetime.fromisoformat(raw) if raw is not None else None


def state_to_json(state: WaveState) -> dict[str, Any]:
    return {
        "nest_fingerprint": state.nest_fingerprint,
        "last_pivot": {s.value: _iso(ts) for s, ts in state.last_pivot.items()},
        "levels": {
            s.value: {
                "anchors": [a.isoformat() for a in lv.anchors],
                "frontier": _iso(lv.frontier),
                "history_hash": lv.history_hash,
                "beam": [_partial_to_json(e) for e in lv.beam],
            }
            for s, lv in state.levels.items()
        },
    }


def state_from_json(
    search: dict[str, Any],
    *,
    as_of: datetime,
    engine_version: str,
    settings_hash: str,
    restarted_on: date,
    timed_out: bool,
) -> WaveState:
    levels = {
        Sensitivity(k): LevelState(
            Sensitivity(k),
            tuple(datetime.fromisoformat(a) for a in v["anchors"]),
            _ts(v["frontier"]),
            v["history_hash"],
            tuple(_partial_from_json(e) for e in v["beam"]),
        )
        for k, v in search["levels"].items()
    }
    return WaveState(
        as_of,
        engine_version,
        settings_hash,
        restarted_on,
        timed_out,
        {Sensitivity(k): _ts(v) for k, v in search["last_pivot"].items()},
        levels,
        search.get("nest_fingerprint"),
    )


# Postgres ----

_SNAPSHOT_COLUMNS = (
    "id, as_of, instrument_id, tf, degree, pattern, direction, position, labels, status, rank, "
    "score, relative_confidence, score_breakdown, invalidation, targets, parent_id, "
    "engine_version, settings_hash"
)
_JSON_COLUMNS = ("labels", "score_breakdown", "invalidation", "targets")
_SELECT_SNAPSHOT = (
    "select s.id, s.as_of, s.instrument_id, s.tf, s.degree, s.pattern, s.direction, s.position, "
    "s.labels, s.status, s.rank, s.score, s.relative_confidence, s.score_breakdown, "
    "s.invalidation, s.targets, s.parent_id, s.engine_version, s.settings_hash, "
    "i.key as instrument_key, h.current as head_current, h.left_as_of as head_left_as_of "
    "from scenario s "
    "join instrument i on i.id = s.instrument_id join scenario_head h on h.id = s.id"
)


# A history row is a record of one moment: it is "current" unless the snapshot itself ended the
# scenario, so its stored rank is kept. (The head's flag is only for the latest row.)
_HISTORY_SELECT = _SELECT_SNAPSHOT.replace(
    "h.current as head_current, h.left_as_of as head_left_as_of",
    "s.status not in ('invalidated', 'superseded') as head_current, null as head_left_as_of",
)


def _snapshot(row: dict[str, Any]) -> Snapshot:
    return Snapshot.from_row(row, row["instrument_key"])


class _PgSession:
    def __init__(self, conn: Connection[Any]) -> None:
        self._conn = conn

    def load_state(self, instrument_id: int, tf: Timeframe) -> WaveState | None:
        row = self._conn.execute(
            "select as_of, engine_version, settings_hash, restarted_on, timed_out, search "
            "from wave_state where instrument_id = %s and tf = %s",
            [instrument_id, tf.value],
        ).fetchone()
        if row is None:
            return None
        return state_from_json(
            row[5],
            as_of=row[0],
            engine_version=row[1],
            settings_hash=row[2],
            restarted_on=row[3],
            timed_out=row[4],
        )

    def save_state(self, instrument_id: int, tf: Timeframe, state: WaveState) -> None:
        self._conn.execute(
            "insert into wave_state (instrument_id, tf, as_of, engine_version, settings_hash, "
            "restarted_on, timed_out, search) values (%s, %s, %s, %s, %s, %s, %s, %s) "
            "on conflict (instrument_id, tf) do update set as_of = excluded.as_of, "
            "engine_version = excluded.engine_version, settings_hash = excluded.settings_hash, "
            "restarted_on = excluded.restarted_on, timed_out = excluded.timed_out, "
            "search = excluded.search, updated_at = now()",
            [
                instrument_id,
                tf.value,
                state.as_of,
                state.engine_version,
                state.settings_hash,
                state.restarted_on,
                state.timed_out,
                Jsonb(state_to_json(state)),
            ],
        )

    def touch_state(self, instrument_id: int, tf: Timeframe, as_of: datetime) -> None:
        self._conn.execute(
            "update wave_state set as_of = %s, updated_at = now() "
            "where instrument_id = %s and tf = %s",
            [as_of, instrument_id, tf.value],
        )

    def departed(
        self, instrument_id: int, tf: Timeframe, since: datetime
    ) -> tuple[list[Snapshot], dict[str, HeadRow]]:
        where = (
            "h.instrument_id = %s and h.tf = %s and not h.current and h.left_as_of >= %s "
            "and h.status not in ('invalidated', 'superseded')"
        )
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                _SELECT_SNAPSHOT
                + " where h.as_of = s.as_of and "
                + where
                + " order by h.as_of desc, s.id",
                [instrument_id, tf.value, since],
            )
            snapshots = [_snapshot(r) for r in cur.fetchall()]
            cur.execute(
                "select h.id, h.status, h.rank, h.current, h.first_as_of, h.as_of, h.fingerprint, "
                "h.left_as_of "
                "from scenario_head h where " + where,
                [instrument_id, tf.value, since],
            )
            heads = {r["id"]: _head(r) for r in cur.fetchall()}
        return snapshots, heads

    def current(
        self, instrument_id: int, tf: Timeframe, instrument: str
    ) -> tuple[list[Snapshot], dict[str, HeadRow]]:
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                _SELECT_SNAPSHOT
                + " where h.as_of = s.as_of and h.instrument_id = %s and h.tf = %s "
                "and h.current order by h.rank",
                [instrument_id, tf.value],
            )
            snapshots = [_snapshot(r) for r in cur.fetchall()]
            cur.execute(
                "select id, status, rank, current, first_as_of, as_of, fingerprint, left_as_of "
                "from scenario_head where instrument_id = %s and tf = %s and current",
                [instrument_id, tf.value],
            )
            heads = {r["id"]: _head(r) for r in cur.fetchall()}
        return snapshots, heads

    def next_id(self, instrument: str, tf: Timeframe) -> str:
        row = self._conn.execute("select nextval('scenario_seq')").fetchone()
        if row is None:
            raise RuntimeError("scenario_seq returned nothing")
        return scenario_id(instrument, tf, int(row[0]))

    def write(self, instrument_id: int, tf: Timeframe, write: WaveWrite) -> None:
        conn = self._conn
        updates = ", ".join(
            f"{c} = excluded.{c}" for c in _SNAPSHOT_COLUMNS.split(", ") if c not in ("id", "as_of")
        )
        marks = ", ".join(["%s"] * len(_SNAPSHOT_COLUMNS.split(", ")))
        for s in write.snapshots:
            row = s.to_row()
            values = [Jsonb(row[c]) if c in _JSON_COLUMNS else row[c] for c in _columns()]
            conn.execute(
                f"insert into scenario ({_SNAPSHOT_COLUMNS}) values ({marks}) "  # noqa: S608
                f"on conflict (id, as_of) do update set {updates}",
                values,
            )
        for h in write.heads:
            conn.execute(
                "insert into scenario_head (id, instrument_id, tf, status, rank, current, "
                "first_as_of, as_of, fingerprint, left_as_of) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "on conflict (id) do update set status = excluded.status, rank = excluded.rank, "
                "current = excluded.current, as_of = excluded.as_of, "
                "fingerprint = excluded.fingerprint, left_as_of = excluded.left_as_of",
                [
                    h.id,
                    instrument_id,
                    tf.value,
                    h.status.value,
                    h.rank,
                    h.current,
                    h.first_as_of,
                    h.as_of,
                    h.fingerprint,
                    h.left_as_of,
                ],
            )
        for e in write.events:
            conn.execute(
                "insert into scenario_event (scenario_id, ts, type, payload) "
                "values (%s, %s, %s, %s)",
                [e.scenario_id, e.ts, e.type.value, Jsonb(e.payload)],
            )
        for f in write.feed:
            conn.execute(
                "insert into event (type, ref_id, payload) values ('scenario', %s, %s)",
                [f.ref_id, Jsonb(f.payload)],
            )


def _columns() -> list[str]:
    return _SNAPSHOT_COLUMNS.split(", ")


def _head(r: dict[str, Any]) -> HeadRow:
    return HeadRow(
        r["id"],
        ScenarioStatus(r["status"]),
        r["rank"],
        r["current"],
        r["first_as_of"],
        r["as_of"],
        r["fingerprint"],
        r["left_as_of"],
    )


class PostgresScenarioStore:
    """`ScenarioStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    @property
    def pool(self) -> ConnectionPool | None:
        """The pool given at construction (None: the shared one, looked up on use)."""
        return self._given

    @contextmanager
    def session(self, instrument_id: int, tf: Timeframe) -> Iterator[_PgSession]:
        with exact_connection(self._pool()) as conn, conn.transaction():
            conn.execute(
                "select pg_advisory_xact_lock(%s::int, %s::int)",
                [WAVE_LOCK_NAMESPACE, lock_key(instrument_id, tf)],
            )
            yield _PgSession(conn)

    def _query(self, sql: str, params: list[Any]) -> list[dict[str, Any]]:
        with exact_connection(self._pool()) as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    def list_current(
        self, instrument_id: int, instrument: str, tfs: Sequence[Timeframe]
    ) -> list[Snapshot]:
        rows = self._query(
            _SELECT_SNAPSHOT
            + " where h.as_of = s.as_of and h.instrument_id = %s and h.tf = any(%s) and h.current",
            [instrument_id, [t.value for t in tfs]],
        )
        snaps = [_snapshot(r) for r in rows]
        return sorted(snaps, key=lambda s: (ORDER.index(s.timeframe), s.rank or 0))

    def list_by_status(
        self,
        instrument_id: int,
        instrument: str,
        tfs: Sequence[Timeframe],
        statuses: Sequence[ScenarioStatus],
        limit: int,
    ) -> list[Snapshot]:
        rows = self._query(
            _SELECT_SNAPSHOT
            + " where h.as_of = s.as_of and h.instrument_id = %s and h.tf = any(%s) "
            "and h.status = any(%s) "
            "and (h.current or h.status in ('invalidated', 'superseded')) "
            "order by h.as_of desc, s.id limit %s",
            [instrument_id, [t.value for t in tfs], [s.value for s in statuses], limit],
        )
        return [_snapshot(r) for r in rows]

    def get(self, scenario_id: str) -> Snapshot | None:
        rows = self._query(
            _SELECT_SNAPSHOT + " where s.id = %s order by s.as_of desc limit 1", [scenario_id]
        )
        return _snapshot(rows[0]) if rows else None

    def history(self, scenario_id: str, limit: int) -> tuple[list[Snapshot], bool]:
        rows = self._query(
            _HISTORY_SELECT + " where s.id = %s order by s.as_of desc limit %s",
            [scenario_id, limit + 1],
        )
        snaps = [_snapshot(r) for r in rows]
        return snaps[:limit][::-1], len(snaps) > limit

    def events(self, scenario_id: str, limit: int) -> list[EventRow]:
        rows = self._query(
            "select scenario_id, ts, type, payload from scenario_event where scenario_id = %s "
            "order by ts desc, id desc limit %s",
            [scenario_id, limit],
        )
        return [
            EventRow(r["scenario_id"], r["ts"], ScenarioEventType(r["type"]), r["payload"])
            for r in rows
        ][::-1]


# Memory ----


class _MemorySession:
    def __init__(self, store: MemoryScenarioStore) -> None:
        self._s = store

    def load_state(self, instrument_id: int, tf: Timeframe) -> WaveState | None:
        return self._s.states.get((instrument_id, tf))

    def save_state(self, instrument_id: int, tf: Timeframe, state: WaveState) -> None:
        self._s.states[(instrument_id, tf)] = state

    def touch_state(self, instrument_id: int, tf: Timeframe, as_of: datetime) -> None:
        state = self._s.states.get((instrument_id, tf))
        if state is not None:
            self._s.states[(instrument_id, tf)] = replace(state, as_of=as_of)

    def departed(
        self, instrument_id: int, tf: Timeframe, since: datetime
    ) -> tuple[list[Snapshot], dict[str, HeadRow]]:
        s = self._s
        gone = {
            h.id: h
            for h in s.heads.values()
            if not h.current
            and h.left_as_of is not None
            and h.left_as_of >= since
            and h.status not in (ScenarioStatus.INVALIDATED, ScenarioStatus.SUPERSEDED)
            and s.series[h.id] == (instrument_id, tf)
        }
        snaps = sorted(
            (replace(s.snapshots[(h.id, h.as_of)], current=False) for h in gone.values()),
            key=lambda x: x.id,
        )
        return snaps, gone

    def current(
        self, instrument_id: int, tf: Timeframe, instrument: str
    ) -> tuple[list[Snapshot], dict[str, HeadRow]]:
        s = self._s
        mine = {
            h.id: h for h in s.heads.values() if h.current and s.series[h.id] == (instrument_id, tf)
        }
        snaps = sorted(
            (s.snapshots[(h.id, h.as_of)] for h in mine.values()), key=lambda x: x.rank or 0
        )
        return snaps, mine

    def next_id(self, instrument: str, tf: Timeframe) -> str:
        self._s.counter += 1
        return scenario_id(instrument, tf, self._s.counter)

    def write(self, instrument_id: int, tf: Timeframe, write: WaveWrite) -> None:
        s = self._s
        for snap in write.snapshots:
            s.snapshots[(snap.id, snap.as_of)] = snap
        for h in write.heads:
            old = s.heads.get(h.id)
            first = old.first_as_of if old is not None else h.first_as_of
            s.heads[h.id] = HeadRow(
                h.id, h.status, h.rank, h.current, first, h.as_of, h.fingerprint, h.left_as_of
            )
            s.series[h.id] = (instrument_id, tf)
        for e in write.events:
            if e.scenario_id not in s.heads:
                raise ValueError(f"unknown scenario {e.scenario_id}")
            s.event_rows.append(e)
        s.feed.extend(write.feed)


class MemoryScenarioStore:
    """`ScenarioStore` in memory, mirroring the SQL of `PostgresScenarioStore`."""

    def __init__(self) -> None:
        self.snapshots: dict[tuple[str, datetime], Snapshot] = {}
        self.heads: dict[str, HeadRow] = {}
        self.series: dict[str, tuple[int, Timeframe]] = {}
        self.event_rows: list[EventRow] = []
        self.feed: list[Any] = []
        self.states: dict[tuple[int, Timeframe], WaveState] = {}
        self.counter = 0
        self.locks: list[tuple[int, Timeframe]] = []

    @contextmanager
    def session(self, instrument_id: int, tf: Timeframe) -> Iterator[_MemorySession]:
        self.locks.append((instrument_id, tf))
        yield _MemorySession(self)

    def _latest(self, h: HeadRow) -> Snapshot:
        return replace(self.snapshots[(h.id, h.as_of)], current=h.current, left_as_of=h.left_as_of)

    def list_current(
        self, instrument_id: int, instrument: str, tfs: Sequence[Timeframe]
    ) -> list[Snapshot]:
        snaps = [
            self._latest(h)
            for h in self.heads.values()
            if h.current and self.series[h.id][0] == instrument_id and self.series[h.id][1] in tfs
        ]
        return sorted(snaps, key=lambda s: (ORDER.index(s.timeframe), s.rank or 0))

    def list_by_status(
        self,
        instrument_id: int,
        instrument: str,
        tfs: Sequence[Timeframe],
        statuses: Sequence[ScenarioStatus],
        limit: int,
    ) -> list[Snapshot]:
        snaps = [
            self._latest(h)
            for h in self.heads.values()
            if h.status in statuses
            and (h.current or h.status in TERMINAL)
            and self.series[h.id][0] == instrument_id
            and self.series[h.id][1] in tfs
        ]
        snaps.sort(key=lambda s: s.id)
        snaps.sort(key=lambda s: s.as_of, reverse=True)
        return snaps[:limit]

    def get(self, scenario_id: str) -> Snapshot | None:
        h = self.heads.get(scenario_id)
        return self._latest(h) if h is not None else None

    def history(self, scenario_id: str, limit: int) -> tuple[list[Snapshot], bool]:
        snaps = sorted(
            (
                replace(s, current=s.status not in TERMINAL)
                for (i, _), s in self.snapshots.items()
                if i == scenario_id
            ),
            key=lambda s: s.as_of,
            reverse=True,
        )
        return snaps[:limit][::-1], len(snaps) > limit

    def events(self, scenario_id: str, limit: int) -> list[EventRow]:
        rows = [e for e in self.event_rows if e.scenario_id == scenario_id]
        rows.sort(key=lambda e: e.ts)
        return rows[-limit:]


def get_scenario_store() -> ScenarioStore:
    return PostgresScenarioStore()
