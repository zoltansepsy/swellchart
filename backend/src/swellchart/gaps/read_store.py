# ruff: noqa: S608
# The f-strings below splice in only module constants and `_where`, which builds `%s` placeholders;
# every value goes through parameters.
"""Read-only SQL behind `GET /gaps`, `/gaps/stats` and `/gaps/reconciliation`.

Every method opens one `exact_connection`, runs plain reads (no transaction, no lock) and never
takes a second pool connection.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol

from psycopg_pool import ConnectionPool

from swellchart.db import exact_connection, get_pool
from swellchart.domain import (
    BreakKind,
    Direction,
    GapKind,
    GapSource,
    GapStatus,
    GapTier,
    Timeframe,
)
from swellchart.gaps.seed_match import BreakInfo, CandidateGap, SeedInputs
from swellchart.gaps.stats import StatsRow

HiddenFilter = Literal["visible", "hidden", "all"]


@dataclass(frozen=True, slots=True)
class GapFilter:
    ids: tuple[int, ...] = ()  # empty: every gap
    instrument_ids: tuple[int, ...] = ()  # empty: every instrument
    kinds: tuple[GapKind, ...] = ()
    tiers: tuple[GapTier, ...] = ()
    statuses: tuple[GapStatus, ...] = ()
    tfs: tuple[Timeframe, ...] = ()  # FVG timeframes; given, session gaps drop out
    directions: tuple[Direction, ...] = ()
    hidden: HiddenFilter = "visible"
    source: GapSource | None = GapSource.COMPUTED  # None: both sources
    formed_from: datetime | None = None  # inclusive
    formed_to: datetime | None = None  # exclusive
    filled_from: datetime | None = None  # inclusive
    filled_to: datetime | None = None  # exclusive


@dataclass(frozen=True, slots=True)
class GapRow:
    id: int
    instrument_id: int
    kind: GapKind
    tier: GapTier
    tf: Timeframe | None
    source: GapSource
    formed_at: datetime
    direction: Direction | None
    zone_low: float | None
    zone_high: float | None
    fill_target: float
    contract_symbol: str | None
    basis_at_formation: float | None
    status: GapStatus
    fill_pct: float
    filled_at: datetime | None
    max_excursion: float | None
    hidden: bool
    notes: str | None
    tracked: bool


@dataclass(frozen=True, slots=True)
class GapPage:
    total: int
    rows: list[GapRow]


class GapReader(Protocol):
    def list_gaps(self, f: GapFilter, *, limit: int, offset: int) -> GapPage:
        """Newest first: formed_at desc, id desc."""
        ...

    def fill_observations(self, f: GapFilter, now: datetime) -> list[StatsRow]:
        """Computed gaps with a direction that match `f` (statuses and hidden are ignored)."""
        ...

    def stats_version(self) -> tuple[object, ...]:
        """Changes whenever the statistics can: a fill run, a detection, a deletion."""
        ...

    def watermarks(self) -> dict[int, datetime]: ...

    def seed_inputs(self, instrument_id: int, start: datetime, end: datetime) -> SeedInputs: ...

    def open_gap_ids(self, ids: Collection[int]) -> set[int]:
        """The ids among `ids` of gaps that are open now: not filled, with no fill time. An id
        that does not exist is not open. One query, whatever the count of ids; the wave engine's
        stored gap references (zones, `gaps_beyond`) are as of a count's last search, so readers
        check them here (spec: Gap module › Links to the wave engine). #25's open gap beyond the
        stop warning uses it too."""
        ...


# True when the gap's fill state (`gap_fill`) is for the gap as it is now. A copy of `valid` in
# `fill_store._SELECT`: keep the two in step. A gap #15 revised (its checkpoint is stale) or one
# never tracked is not tracked. The last clause is a safeguard: a final (filled) checkpoint whose
# gap row says otherwise is not a state to count, whatever wrote it.
_TRACKED = (
    "(f.gap_id is not null and f.formed_at = g.formed_at and f.direction = g.direction "
    "and f.zone_low = g.zone_low and f.zone_high = g.zone_high and f.fill_target = g.fill_target "
    "and f.contract_symbol is not distinct from g.contract_symbol "
    "and (f.filled_at is null or g.status = 'filled'))"
)


def _where(f: GapFilter) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    def any_of(column: str, values: tuple[Any, ...]) -> None:
        if values:
            clauses.append(f"{column} = any(%s)")
            params.append([getattr(v, "value", v) for v in values])

    any_of("g.id", f.ids)
    any_of("g.instrument_id", f.instrument_ids)
    any_of("g.kind", f.kinds)
    any_of("g.tier", f.tiers)
    any_of("g.status", f.statuses)
    any_of("g.tf", f.tfs)
    any_of("g.direction", f.directions)
    if f.hidden == "visible":
        clauses.append("not g.hidden")
    elif f.hidden == "hidden":
        clauses.append("g.hidden")
    if f.source is not None:
        clauses.append("g.source = %s")
        params.append(f.source.value)
    if f.formed_from is not None:
        clauses.append("g.formed_at >= %s")
        params.append(f.formed_from)
    if f.formed_to is not None:
        clauses.append("g.formed_at < %s")
        params.append(f.formed_to)
    if f.filled_from is not None:
        clauses.append("g.filled_at >= %s")
        params.append(f.filled_from)
    if f.filled_to is not None:
        clauses.append("g.filled_at < %s")
        params.append(f.filled_to)
    return (" and ".join(clauses) if clauses else "true"), params


_ROW = (
    "g.id, g.instrument_id, g.kind, g.tier, g.tf, g.source, g.formed_at, g.direction, g.zone_low, "
    "g.zone_high, g.fill_target, g.contract_symbol, g.basis_at_formation, g.status, g.fill_pct, "
    "g.filled_at, g.max_excursion, g.hidden, g.notes"
)


def _gap_row(r: Any) -> GapRow:
    return GapRow(
        r[0],
        r[1],
        GapKind(r[2]),
        GapTier(r[3]),
        Timeframe(r[4]) if r[4] else None,
        GapSource(r[5]),
        r[6],
        Direction(r[7]) if r[7] else None,
        r[8],
        r[9],
        r[10],
        r[11],
        r[12],
        GapStatus(r[13]),
        r[14],
        r[15],
        r[16],
        r[17],
        r[18],
        bool(r[19]),
    )


class PostgresGapReader:
    """The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def list_gaps(self, f: GapFilter, *, limit: int, offset: int) -> GapPage:
        where, params = _where(f)
        with exact_connection(self._pool()) as conn:
            total = conn.execute(f"select count(*) from gap g where {where}", params).fetchone()
            rows = conn.execute(
                f"select {_ROW}, {_TRACKED} from gap g left join gap_fill f on f.gap_id = g.id "
                f"where {where} order by g.formed_at desc, g.id desc limit %s offset %s",
                [*params, limit, offset],
            ).fetchall()
        if total is None:
            raise RuntimeError("count returned no row")
        return GapPage(int(total[0]), [_gap_row(r) for r in rows])

    def fill_observations(self, f: GapFilter, now: datetime) -> list[StatsRow]:
        where, params = _where(f)
        # `extract(epoch ...)` is numeric: floor it to whole seconds, never below 0.
        sql = (
            "select g.instrument_id, g.kind, g.tier, g.tf, g.direction, "
            "(g.zone_high - g.zone_low) / g.fill_target, "
            f"{_TRACKED}, g.status = 'filled', "
            "greatest(0, floor(extract(epoch from (case when g.status = 'filled' then g.filled_at "
            "else least(coalesce(w.tracked_until, %s), %s) end) - g.formed_at)))::bigint "
            "from gap g left join gap_fill f on f.gap_id = g.id "
            "left join gap_fill_watermark w on w.instrument_id = g.instrument_id "
            "where g.source = 'computed' and g.direction is not null and g.fill_target > 0 "
            f"and {where}"
        )
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(sql, [now, now, *params]).fetchall()
        return [
            StatsRow(
                r[0],
                GapKind(r[1]),
                GapTier(r[2]),
                Timeframe(r[3]) if r[3] else None,
                Direction(r[4]),
                float(r[5]),
                bool(r[6]),
                bool(r[7]),
                int(r[8]),
            )
            for r in rows
        ]

    def stats_version(self) -> tuple[object, ...]:
        with exact_connection(self._pool()) as conn:
            row = conn.execute(
                "select (select string_agg(instrument_id || ':' || updated_at::text, ',' "
                "order by instrument_id) from gap_fill_watermark), "
                "(select count(*) from gap where source = 'computed'), (select max(id) from gap)"
            ).fetchone()
        if row is None:
            raise RuntimeError("version query returned no row")
        return tuple(row)

    def watermarks(self) -> dict[int, datetime]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select instrument_id, tracked_until from gap_fill_watermark"
            ).fetchall()
        return {r[0]: r[1] for r in rows}

    def seed_inputs(self, instrument_id: int, start: datetime, end: datetime) -> SeedInputs:
        with exact_connection(self._pool()) as conn:
            gaps = conn.execute(
                "select g.id, g.kind, g.tier, g.formed_at, g.direction, g.zone_low, g.zone_high, "
                f"g.fill_target, g.contract_symbol, g.status, g.fill_pct, g.filled_at, {_TRACKED} "
                "from gap g left join gap_fill f on f.gap_id = g.id "
                "where g.instrument_id = %s and g.source = 'computed' and g.kind <> 'fvg' "
                "and g.direction is not null and g.formed_at >= %s and g.formed_at < %s "
                "order by g.formed_at, g.id",
                [instrument_id, start, end],
            ).fetchall()
            breaks = conn.execute(
                "select kind, ts_close, ts_reopen, last_price_before, first_price_after, notes "
                "from session_break where instrument_id = %s and kind <> 'unscheduled' "
                "and ts_reopen >= %s and ts_reopen < %s order by ts_reopen",
                [instrument_id, start, end],
            ).fetchall()
            span = conn.execute(
                "select min(ts_close), max(ts_close) from session_break where instrument_id = %s",
                [instrument_id],
            ).fetchone()
            seeds = conn.execute(
                "select formed_at, id from gap where instrument_id = %s and source = 'seed'",
                [instrument_id],
            ).fetchall()
            mark = conn.execute(
                "select tracked_until from gap_fill_watermark where instrument_id = %s",
                [instrument_id],
            ).fetchone()
        return SeedInputs(
            tuple(
                CandidateGap(
                    r[0],
                    GapKind(r[1]),
                    GapTier(r[2]),
                    r[3],
                    Direction(r[4]),
                    r[5],
                    r[6],
                    r[7],
                    r[8],
                    GapStatus(r[9]),
                    r[10],
                    r[11],
                    bool(r[12]),
                )
                for r in gaps
            ),
            tuple(BreakInfo(BreakKind(r[0]), r[1], r[2], r[3], r[4], r[5]) for r in breaks),
            (span[0], span[1]) if span is not None and span[0] is not None else None,
            {r[0]: r[1] for r in seeds},
            mark[0] if mark else None,
        )

    def open_gap_ids(self, ids: Collection[int]) -> set[int]:
        wanted = sorted(set(ids))
        if not wanted:
            return set()
        where, params = _where(
            GapFilter(
                ids=tuple(wanted),
                statuses=(GapStatus.OPEN, GapStatus.PARTIAL),
                hidden="all",
                source=None,
            )
        )
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                f"select g.id from gap g where {where} and g.filled_at is null",
                params,
            ).fetchall()
        return {int(r[0]) for r in rows}


def get_gap_reader() -> GapReader:
    return PostgresGapReader()
