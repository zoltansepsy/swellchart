# ruff: noqa: S608
# The f-strings below splice in only module constants (column lists); every value goes through
# query parameters.
"""Where road maps are stored (#105; spec: Core tables > road_map, road_map_stage).

Every personal method takes the user id as a required argument and filters on it, so no code path
can read or change another user's rows by forgetting a filter. `following` is the one read across
users: the worker's job starts from it.

`PostgresRoadMapStore` opens one `exact_connection` per method and never a second one inside it,
and every write is one transaction. `advance`, `update` and `set_stage` lock the road map's row,
apply a pure rule to the locked state and write the result and its events together. That makes
the worker idempotent: a repeated batch of bars is folded over a state that is already past them.
`MemoryRoadMapStore` mirrors it for tests.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from swellchart.db import exact_connection, get_pool
from swellchart.domain import Direction, RoadMapDoneBy, RoadMapStatus
from swellchart.roadmap import rules, text
from swellchart.roadmap.model import (
    MAX_ROAD_MAPS,
    Crossed,
    Following,
    MinuteBar,
    Progress,
    RoadMap,
    RoadMapDraft,
    Stage,
    State,
    Transition,
)


class TooManyRoadMapsError(Exception):
    """The member already has `MAX_ROAD_MAPS`."""


class KeyReusedError(Exception):
    """The create key already stored a road map with other content."""

    def __init__(self, road_map_id: int) -> None:
        super().__init__(road_map_id)
        self.road_map_id = road_map_id


class RevisionConflictError(Exception):
    """The road map was edited since the caller read it."""


class RoadMapStore(Protocol):
    def following(self) -> list[Following]:
        """Every active road map: the worker's one read across users."""
        ...

    def advance(
        self, user_id: UUID, road_map_id: int, bars: Sequence[MinuteBar], through: datetime
    ) -> tuple[Transition, ...]:
        """Folds `bars` (oldest first, ending at or before `through`) into an active map."""
        ...

    def list_maps(self, user_id: UUID, instrument_id: int | None = None) -> list[RoadMap]:
        """Newest first."""
        ...

    def get(self, user_id: UUID, road_map_id: int) -> RoadMap | None: ...

    def create(
        self, user_id: UUID, instrument_id: int, draft: RoadMapDraft, now: datetime, key: UUID
    ) -> RoadMap:
        """A key the user has used returns that map if the content is the same, else raises
        KeyReusedError. Raises TooManyRoadMapsError."""
        ...

    def update(
        self, user_id: UUID, road_map_id: int, draft: RoadMapDraft, revision: int, now: datetime
    ) -> RoadMap | None:
        """None when the user has no such map; RevisionConflictError when `revision` is old."""
        ...

    def set_stage(
        self, user_id: UUID, road_map_id: int, stage: int, now: datetime
    ) -> RoadMap | None:
        """`stage` is 0-based; the stage count marks all done. ValueError past that."""
        ...

    def delete(self, user_id: UUID, road_map_id: int) -> bool: ...


# Postgres ---------------------------------------------------------------------------------------

_COLUMNS = (
    "id, m.user_id, instrument_id, name, reversal, status, status_at, active_stage, visit, "
    "evaluated_through, cancel_level, cancel_side, cancel_own, revision, created_at, updated_at"
)
_STAGE_COLUMNS = (
    "road_map_id, position, direction, zone_low, zone_high, window_from, window_to, note, "
    "cancel_below, cancel_above, entered_at, extreme, extreme_at, done_at, done_by"
)
_EVENT = "insert into event (type, ref_id, user_id, payload) values ('road_map', %s, %s, %s)"
_INSERT_STAGE = (
    "insert into road_map_stage (user_id, road_map_id, position, direction, zone_low, zone_high, "
    "window_from, window_to, note, cancel_below, cancel_above, entered_at, extreme, extreme_at, "
    "done_at, done_by) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)
_UPDATE_PROGRESS = (
    "update road_map_stage set entered_at = %s, extreme = %s, extreme_at = %s, done_at = %s, "
    "done_by = %s where road_map_id = %s and user_id = %s and position = %s"
)


def _stage(row: Mapping[str, Any]) -> Stage:
    return Stage(
        Direction(row["direction"]),
        row["zone_low"],
        row["zone_high"],
        row["window_from"],
        row["window_to"],
        row["note"],
        row["cancel_below"],
        row["cancel_above"],
    )


def _progress(row: Mapping[str, Any]) -> Progress:
    done_by = row["done_by"]
    return Progress(
        row["entered_at"],
        row["extreme"],
        row["extreme_at"],
        row["done_at"],
        None if done_by is None else RoadMapDoneBy(done_by),
    )


def _road_map(row: Mapping[str, Any], stages: Sequence[Mapping[str, Any]]) -> RoadMap:
    crossed = None
    if row["cancel_level"] is not None:
        crossed = Crossed(row["cancel_side"], row["cancel_level"], row["cancel_own"])
    state = State(
        status=RoadMapStatus(row["status"]),
        active=row["active_stage"] - 1,
        progress=tuple(_progress(s) for s in stages),
        evaluated_through=row["evaluated_through"],
        visit=row["visit"],
        status_at=row["status_at"],
        cancelled=crossed,
    )
    return RoadMap(
        row["id"],
        row["user_id"],
        row["instrument_id"],
        row["name"],
        row["reversal"],
        tuple(_stage(s) for s in stages),
        state,
        row["revision"],
        row["created_at"],
        row["updated_at"],
    )


def _same_content(road_map: RoadMap, instrument_id: int, draft: RoadMapDraft) -> bool:
    stored = (road_map.instrument_id, road_map.name, road_map.reversal, road_map.stages)
    return stored == (instrument_id, draft.name, draft.reversal, draft.stages)


def _read(
    conn: Connection[Any], user_id: UUID, where: str, params: list[Any], tail: str = "m.id"
) -> list[RoadMap]:
    """One statement, so that maps and stages come from one snapshot: read apart, an edit
    committed in between would leave a map pointing at a stage that is gone."""
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            f"select {_COLUMNS}, {_STAGE_COLUMNS} from road_map m "
            "join road_map_stage s on s.road_map_id = m.id and s.user_id = m.user_id "
            f"where m.user_id = %s and {where} order by {tail}, position",
            [user_id, *params],
        ).fetchall()
    maps: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        maps.setdefault(row["id"], []).append(row)
    return [_road_map(stages[0], stages) for stages in maps.values()]


def _locked(
    conn: Connection[Any], user_id: UUID, road_map_id: int
) -> tuple[RoadMap, str, float] | None:
    """The road map, its row locked until the transaction ends, and its instrument's key and
    tick size."""
    row = conn.execute(
        "select i.key, i.tick_size from road_map m join instrument i on i.id = m.instrument_id "
        "where m.id = %s and m.user_id = %s for update of m",
        [road_map_id, user_id],
    ).fetchone()
    if row is None:
        return None
    found = _read(conn, user_id, "id = %s", [road_map_id])
    return found[0], row[0], row[1]


def _write_state(
    conn: Connection[Any], user_id: UUID, road_map_id: int, state: State, updated: datetime | None
) -> None:
    crossed = state.cancelled
    conn.execute(
        "update road_map set status = %s, status_at = %s, active_stage = %s, visit = %s, "
        "evaluated_through = %s, cancel_level = %s, cancel_side = %s, cancel_own = %s, "
        "updated_at = greatest(updated_at, %s::timestamptz) where id = %s and user_id = %s",
        [
            state.status.value,
            state.status_at,
            state.active + 1,
            state.visit,
            state.evaluated_through,
            None if crossed is None else crossed.price,
            None if crossed is None else crossed.side,
            None if crossed is None else crossed.own,
            updated,
            road_map_id,
            user_id,
        ],
    )


def _write_progress(
    conn: Connection[Any],
    user_id: UUID,
    road_map_id: int,
    before: Sequence[Progress],
    after: Sequence[Progress],
) -> None:
    for position, (old, new) in enumerate(zip(before, after, strict=True), 1):
        if old != new:
            conn.execute(
                _UPDATE_PROGRESS,
                [
                    new.entered_at,
                    new.extreme,
                    new.extreme_at,
                    new.done_at,
                    None if new.done_by is None else new.done_by.value,
                    road_map_id,
                    user_id,
                    position,
                ],
            )


def _insert_stages(
    conn: Connection[Any],
    user_id: UUID,
    road_map_id: int,
    stages: Sequence[Stage],
    progress: Sequence[Progress],
) -> None:
    for position, (s, p) in enumerate(zip(stages, progress, strict=True), 1):
        conn.execute(
            _INSERT_STAGE,
            [
                user_id,
                road_map_id,
                position,
                s.direction.value,
                s.low,
                s.high,
                s.window_from,
                s.window_to,
                s.note,
                s.cancel_below,
                s.cancel_above,
                p.entered_at,
                p.extreme,
                p.extreme_at,
                p.done_at,
                None if p.done_by is None else p.done_by.value,
            ],
        )


def _event(conn: Connection[Any], user_id: UUID, road_map_id: int, payload: dict[str, Any]) -> None:
    conn.execute(_EVENT, [str(road_map_id), user_id, Jsonb(payload)])


class PostgresRoadMapStore:
    """`RoadMapStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def following(self) -> list[Following]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select user_id, id, instrument_id, evaluated_through from road_map "
                "where status = 'active' order by instrument_id, id"
            ).fetchall()
        return [Following(*row) for row in rows]

    def advance(
        self, user_id: UUID, road_map_id: int, bars: Sequence[MinuteBar], through: datetime
    ) -> tuple[Transition, ...]:
        with exact_connection(self._pool()) as conn, conn.transaction():
            found = _locked(conn, user_id, road_map_id)
            if found is None or found[0].state.status is not RoadMapStatus.ACTIVE:
                return ()
            road_map, instrument, tick = found
            before = road_map.state
            after, transitions = rules.fold(
                road_map.stages, road_map.reversal, before, bars, through
            )
            if after == before:
                return ()
            updated = transitions[-1].at if transitions else None
            _write_state(conn, user_id, road_map_id, after, updated)
            _write_progress(conn, user_id, road_map_id, before.progress, after.progress)
            for t in transitions:
                _event(
                    conn,
                    user_id,
                    road_map_id,
                    text.payload(road_map_id, road_map.name, road_map.stages, instrument, tick, t),
                )
        return transitions

    def list_maps(self, user_id: UUID, instrument_id: int | None = None) -> list[RoadMap]:
        where, params = "true", []
        if instrument_id is not None:
            where, params = "instrument_id = %s", [instrument_id]
        with exact_connection(self._pool()) as conn:
            return _read(conn, user_id, where, params, "m.id desc")

    def get(self, user_id: UUID, road_map_id: int) -> RoadMap | None:
        with exact_connection(self._pool()) as conn:
            found = _read(conn, user_id, "id = %s", [road_map_id])
        return found[0] if found else None

    def create(
        self, user_id: UUID, instrument_id: int, draft: RoadMapDraft, now: datetime, key: UUID
    ) -> RoadMap:
        state = rules.start(len(draft.stages), now)
        with exact_connection(self._pool()) as conn, conn.transaction():
            # One member's creates one at a time: the count and the key are read, then written.
            conn.execute(
                "select pg_advisory_xact_lock(hashtextextended('road_map:' || %s::text, 0))",
                [user_id],
            )
            same = _read(conn, user_id, "created_key = %s", [key])
            if same:
                if not _same_content(same[0], instrument_id, draft):
                    raise KeyReusedError(same[0].id)
                return same[0]
            row = conn.execute(
                "select count(*) from road_map where user_id = %s", [user_id]
            ).fetchone()
            assert row is not None  # noqa: S101
            if row[0] >= MAX_ROAD_MAPS:
                raise TooManyRoadMapsError
            row = conn.execute(
                "insert into road_map (user_id, instrument_id, name, reversal, status_at, "
                "evaluated_through, created_key, created_at, updated_at) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
                [
                    user_id,
                    instrument_id,
                    draft.name,
                    draft.reversal,
                    now,
                    state.evaluated_through,
                    key,
                    now,
                    now,
                ],
            ).fetchone()
            assert row is not None  # noqa: S101
            road_map_id = int(row[0])
            _insert_stages(conn, user_id, road_map_id, draft.stages, state.progress)
            _event(conn, user_id, road_map_id, text.changed(road_map_id))
            made = _read(conn, user_id, "id = %s", [road_map_id])[0]
        return made

    def update(
        self, user_id: UUID, road_map_id: int, draft: RoadMapDraft, revision: int, now: datetime
    ) -> RoadMap | None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            found = _locked(conn, user_id, road_map_id)
            if found is None:
                return None
            road_map = found[0]
            if road_map.revision != revision:
                raise RevisionConflictError
            state = rules.edited(road_map.stages, draft, road_map.state, now)
            conn.execute(
                "update road_map set name = %s, reversal = %s, revision = revision + 1 "
                "where id = %s and user_id = %s",
                [draft.name, draft.reversal, road_map_id, user_id],
            )
            _write_state(conn, user_id, road_map_id, state, now)
            conn.execute(
                "delete from road_map_stage where road_map_id = %s and user_id = %s",
                [road_map_id, user_id],
            )
            _insert_stages(conn, user_id, road_map_id, draft.stages, state.progress)
            _event(conn, user_id, road_map_id, text.changed(road_map_id))
            made = _read(conn, user_id, "id = %s", [road_map_id])[0]
        return made

    def set_stage(
        self, user_id: UUID, road_map_id: int, stage: int, now: datetime
    ) -> RoadMap | None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            found = _locked(conn, user_id, road_map_id)
            if found is None:
                return None
            road_map = found[0]
            state = rules.set_stage(road_map.state, stage, now)
            if state is road_map.state:
                return road_map
            _write_state(conn, user_id, road_map_id, state, now)
            _write_progress(conn, user_id, road_map_id, road_map.state.progress, state.progress)
            _event(conn, user_id, road_map_id, text.changed(road_map_id))
            made = _read(conn, user_id, "id = %s", [road_map_id])[0]
        return made

    def delete(self, user_id: UUID, road_map_id: int) -> bool:
        with exact_connection(self._pool()) as conn, conn.transaction():
            row = conn.execute(
                "delete from road_map where id = %s and user_id = %s returning id",
                [road_map_id, user_id],
            ).fetchone()
            if row is None:
                return False
            _event(conn, user_id, road_map_id, text.changed(road_map_id))
        return True


def get_road_map_store() -> RoadMapStore:
    return PostgresRoadMapStore()


# Memory -----------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MemoryEvent:
    user_id: UUID
    ref_id: str
    payload: dict[str, Any]


class MemoryRoadMapStore:
    """`RoadMapStore` in memory. `instruments` gives the key and tick size by instrument id."""

    def __init__(self, instruments: Mapping[int, tuple[str, float]] | None = None) -> None:
        self.instruments = dict(instruments or {})
        self.maps: dict[int, RoadMap] = {}
        self.keys: dict[tuple[UUID, UUID], int] = {}
        self.events: list[MemoryEvent] = []
        self._next = 0
        self._lock = threading.RLock()

    def _emit(self, user_id: UUID, road_map_id: int, payload: dict[str, Any]) -> None:
        self.events.append(MemoryEvent(user_id, str(road_map_id), payload))

    def following(self) -> list[Following]:
        with self._lock:
            found = [
                Following(m.user_id, m.id, m.instrument_id, m.state.evaluated_through)
                for m in self.maps.values()
                if m.state.status is RoadMapStatus.ACTIVE
            ]
        return sorted(found, key=lambda f: (f.instrument_id, f.road_map_id))

    def advance(
        self, user_id: UUID, road_map_id: int, bars: Sequence[MinuteBar], through: datetime
    ) -> tuple[Transition, ...]:
        with self._lock:
            road_map = self.get(user_id, road_map_id)
            if road_map is None or road_map.state.status is not RoadMapStatus.ACTIVE:
                return ()
            after, transitions = rules.fold(
                road_map.stages, road_map.reversal, road_map.state, bars, through
            )
            instrument, tick = self.instruments.get(road_map.instrument_id, ("", 0.01))
            for t in transitions:
                self._emit(
                    user_id,
                    road_map_id,
                    text.payload(road_map_id, road_map.name, road_map.stages, instrument, tick, t),
                )
            updated = max([road_map.updated_at, *(t.at for t in transitions)])
            self.maps[road_map_id] = replace(road_map, state=after, updated_at=updated)
        return transitions

    def list_maps(self, user_id: UUID, instrument_id: int | None = None) -> list[RoadMap]:
        with self._lock:
            found = [
                m
                for m in self.maps.values()
                if m.user_id == user_id and instrument_id in (None, m.instrument_id)
            ]
        return sorted(found, key=lambda m: m.id, reverse=True)

    def get(self, user_id: UUID, road_map_id: int) -> RoadMap | None:
        found = self.maps.get(road_map_id)
        return found if found is not None and found.user_id == user_id else None

    def create(
        self, user_id: UUID, instrument_id: int, draft: RoadMapDraft, now: datetime, key: UUID
    ) -> RoadMap:
        with self._lock:
            same = self.keys.get((user_id, key))
            if same is not None and same in self.maps:
                if not _same_content(self.maps[same], instrument_id, draft):
                    raise KeyReusedError(same)
                return self.maps[same]
            if len(self.list_maps(user_id)) >= MAX_ROAD_MAPS:
                raise TooManyRoadMapsError
            self._next += 1
            made = RoadMap(
                self._next,
                user_id,
                instrument_id,
                draft.name,
                draft.reversal,
                draft.stages,
                rules.start(len(draft.stages), now),
                1,
                now,
                now,
            )
            self._emit(user_id, made.id, text.changed(made.id))
            self.maps[made.id] = made
            self.keys[user_id, key] = made.id
        return made

    def update(
        self, user_id: UUID, road_map_id: int, draft: RoadMapDraft, revision: int, now: datetime
    ) -> RoadMap | None:
        with self._lock:
            road_map = self.get(user_id, road_map_id)
            if road_map is None:
                return None
            if road_map.revision != revision:
                raise RevisionConflictError
            made = replace(
                road_map,
                name=draft.name,
                reversal=draft.reversal,
                stages=draft.stages,
                state=rules.edited(road_map.stages, draft, road_map.state, now),
                revision=revision + 1,
                updated_at=now,
            )
            self._emit(user_id, road_map_id, text.changed(road_map_id))
            self.maps[road_map_id] = made
        return made

    def set_stage(
        self, user_id: UUID, road_map_id: int, stage: int, now: datetime
    ) -> RoadMap | None:
        with self._lock:
            road_map = self.get(user_id, road_map_id)
            if road_map is None:
                return None
            state = rules.set_stage(road_map.state, stage, now)
            if state is road_map.state:
                return road_map
            made = replace(road_map, state=state, updated_at=now)
            self._emit(user_id, road_map_id, text.changed(road_map_id))
            self.maps[road_map_id] = made
        return made

    def delete(self, user_id: UUID, road_map_id: int) -> bool:
        with self._lock:
            if self.get(user_id, road_map_id) is None:
                return False
            self._emit(user_id, road_map_id, text.changed(road_map_id))
            del self.maps[road_map_id]
        return True
