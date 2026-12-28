"""The moves found and the headlines beside them (`price_move`, `price_move_headline`). Both are
shared market data, the same for every member, and are kept for good."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from functools import lru_cache
from typing import Any, Protocol

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from swellchart.db import exact_connection, get_pool
from swellchart.moves.rule import Direction, Move


@dataclass(frozen=True, slots=True)
class StoredMove:
    id: int
    instrument_id: int
    move: Move
    detected_at: datetime
    tree_connected: bool | None  # None: Tree News not in use, or never connected


class MoveStore(Protocol):
    def add(
        self,
        instrument_id: int,
        move: Move,
        *,
        detected_at: datetime,
        tree_connected: bool | None,
        headline_ids: Sequence[int],
    ) -> int | None:
        """Stores a move with the headlines there are now; returns its id, or None where this
        market already has a move that ended then."""
        ...

    def link(self, move_id: int, headline_ids: Sequence[int]) -> int:
        """Puts headlines that have come since beside a move; returns how many are new."""
        ...

    def last(self, instrument_id: int) -> StoredMove | None: ...

    def detected_since(self, at: datetime) -> list[StoredMove]: ...

    def moves(
        self,
        *,
        limit: int,
        before: int | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[StoredMove]:
        """The newest first; `before` is the id of the last one of the page before. `since` and
        `until`: of those that ended then, both included."""
        ...

    def links(self, move_ids: Sequence[int]) -> dict[int, dict[int, bool]]:
        """Per move: headline id -> whether it was there when the move was found."""
        ...


_COLUMNS = (
    "id, instrument_id, direction, window_minutes, started_at, ended_at, from_price, to_price, "
    "size, usual, threshold, detected_at, tree_connected"
)
_LINK = (
    "insert into price_move_headline (move_id, headline_id, at_detection) "
    "select %s, id, %s from news_headline where id = any(%s) on conflict do nothing"
)


def _stored(row: dict[str, Any]) -> StoredMove:
    move = Move(
        direction=Direction(row["direction"]),
        window_minutes=row["window_minutes"],
        started_at=row["started_at"],
        ended_at=row["ended_at"],
        from_price=row["from_price"],
        to_price=row["to_price"],
        size=row["size"],
        usual=row["usual"],
        threshold=row["threshold"],
    )
    return StoredMove(
        row["id"], row["instrument_id"], move, row["detected_at"], row["tree_connected"]
    )


class PostgresMoveStore:
    """`MoveStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def add(
        self,
        instrument_id: int,
        move: Move,
        *,
        detected_at: datetime,
        tree_connected: bool | None,
        headline_ids: Sequence[int],
    ) -> int | None:
        with exact_connection(self._pool()) as conn, conn.transaction():
            found = conn.execute(
                "insert into price_move (instrument_id, direction, window_minutes, started_at, "
                "ended_at, from_price, to_price, size, usual, threshold, detected_at, "
                "tree_connected) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "on conflict (instrument_id, ended_at) do nothing returning id",
                [
                    instrument_id,
                    move.direction.value,
                    move.window_minutes,
                    move.started_at,
                    move.ended_at,
                    move.from_price,
                    move.to_price,
                    move.size,
                    move.usual,
                    move.threshold,
                    detected_at,
                    tree_connected,
                ],
            ).fetchone()
            if found is None:
                return None
            conn.execute(_LINK, [found[0], True, list(headline_ids)])
        return int(found[0])

    def link(self, move_id: int, headline_ids: Sequence[int]) -> int:
        with exact_connection(self._pool()) as conn:
            return conn.execute(_LINK, [move_id, False, list(headline_ids)]).rowcount

    def _select(self, rest: str, params: Sequence[Any]) -> list[StoredMove]:
        with exact_connection(self._pool()) as conn, conn.cursor(row_factory=dict_row) as cur:
            query = f"select {_COLUMNS} from price_move {rest}"  # noqa: S608 (our own text)
            rows = cur.execute(query, params).fetchall()
        return [_stored(r) for r in rows]

    def last(self, instrument_id: int) -> StoredMove | None:
        found = self._select("where instrument_id = %s order by id desc limit 1", [instrument_id])
        return found[0] if found else None

    def detected_since(self, at: datetime) -> list[StoredMove]:
        return self._select("where detected_at >= %s order by id", [at])

    def moves(
        self,
        *,
        limit: int,
        before: int | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[StoredMove]:
        return self._select(
            "where (%s::bigint is null or id < %s::bigint) "
            "and (%s::timestamptz is null or ended_at >= %s) "
            "and (%s::timestamptz is null or ended_at <= %s) order by id desc limit %s",
            [before, before, since, since, until, until, limit],
        )

    def links(self, move_ids: Sequence[int]) -> dict[int, dict[int, bool]]:
        found: dict[int, dict[int, bool]] = {i: {} for i in move_ids}
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select move_id, headline_id, at_detection from price_move_headline "
                "where move_id = any(%s)",
                [list(move_ids)],
            ).fetchall()
        for move_id, headline_id, at_detection in rows:
            found[move_id][headline_id] = at_detection
        return found


class MemoryMoveStore:
    """`MoveStore` in memory, for tests. `linked` is told of every headline put beside a move,
    as the news store must keep those."""

    def __init__(self, linked: set[int] | None = None) -> None:
        self.stored: list[StoredMove] = []
        self.headlines: dict[int, dict[int, bool]] = {}
        self._linked = set() if linked is None else linked
        self._lock = threading.Lock()

    def add(
        self,
        instrument_id: int,
        move: Move,
        *,
        detected_at: datetime,
        tree_connected: bool | None,
        headline_ids: Sequence[int],
    ) -> int | None:
        with self._lock:
            if any(
                s.instrument_id == instrument_id and s.move.ended_at == move.ended_at
                for s in self.stored
            ):
                return None
            number = len(self.stored) + 1
            self.stored.append(
                StoredMove(number, instrument_id, replace(move), detected_at, tree_connected)
            )
            self.headlines[number] = dict.fromkeys(headline_ids, True)
            self._linked.update(headline_ids)
        return number

    def link(self, move_id: int, headline_ids: Sequence[int]) -> int:
        with self._lock:
            new = [i for i in headline_ids if i not in self.headlines[move_id]]
            self.headlines[move_id].update(dict.fromkeys(new, False))
            self._linked.update(new)
        return len(new)

    def last(self, instrument_id: int) -> StoredMove | None:
        return next((s for s in reversed(self.stored) if s.instrument_id == instrument_id), None)

    def detected_since(self, at: datetime) -> list[StoredMove]:
        return [s for s in self.stored if s.detected_at >= at]

    def moves(
        self,
        *,
        limit: int,
        before: int | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[StoredMove]:
        found = [
            s
            for s in reversed(self.stored)
            if (before is None or s.id < before)
            and (since is None or s.move.ended_at >= since)
            and (until is None or s.move.ended_at <= until)
        ]
        return found[:limit]

    def links(self, move_ids: Sequence[int]) -> dict[int, dict[int, bool]]:
        return {i: dict(self.headlines.get(i, {})) for i in move_ids}


@lru_cache
def get_move_store() -> MoveStore:
    return PostgresMoveStore()
