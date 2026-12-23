"""Counts what Postgres sends back to a pool, per statement, so tests can bound it."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Self

from psycopg import Cursor
from psycopg_pool import ConnectionPool


@dataclass
class Traffic:
    rows: dict[str, int] = field(default_factory=dict)  # by SQL text
    bytes: dict[str, int] = field(default_factory=dict)  # of the values, without protocol bytes

    def total_rows(self, *, without: Sequence[str] = ()) -> int:
        """Rows returned by all statements whose text holds none of `without`."""
        return sum(n for sql, n in self.rows.items() if not any(w in sql for w in without))

    def clear(self) -> None:
        self.rows.clear()
        self.bytes.clear()


def traffic_pool(url: str, traffic: Traffic, max_size: int = 3) -> ConnectionPool:
    class CountingCursor(Cursor[Any]):
        def execute(self, query: Any, params: Any = None, **kwargs: Any) -> Self:
            super().execute(query, params, **kwargs)
            result = self.pgresult
            if self.description is not None and result is not None:
                sql = str(query)
                traffic.rows[sql] = traffic.rows.get(sql, 0) + self.rowcount
                traffic.bytes[sql] = traffic.bytes.get(sql, 0) + sum(
                    len(result.get_value(r, c) or b"")
                    for r in range(result.ntuples)
                    for c in range(result.nfields)
                )
            return self

    return ConnectionPool(
        url, min_size=1, max_size=max_size, kwargs={"cursor_factory": CountingCursor}, open=True
    )
