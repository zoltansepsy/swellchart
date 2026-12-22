"""Which days have 1m data for a backtest (spec: Walk-forward replay).

Without 1m bars of the analysed series there is no price basis, so no plan can be made or
simulated; the same holds after the perpetual's history begins wherever its own bars are missing.
Before that the analysed series stands in for it. A run is trimmed to the covered days when it is
queued, and the report computes its per-month figures over them. The functions are pure;
`PostgresCoverageReader` reads the spans.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol

from psycopg_pool import ConnectionPool

from swellchart.data.archive import next_month
from swellchart.data.archive_store import PostgresArchiveStore
from swellchart.db import exact_connection, get_pool

_MINUTE = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class MonthSpan:
    """The 1m bars of one month: from the first bar's open to the newest bar's close."""

    month: date
    first: datetime
    last: datetime


class CoverageReader(Protocol):
    def minute_spans(self, key: str) -> list[MonthSpan]:
        """Every month with 1m bars of the instrument, in Postgres or archived, oldest first."""
        ...


def merge_spans(spans: Sequence[MonthSpan]) -> list[MonthSpan]:
    """One span per month (a month can be partly archived and partly still in Postgres)."""
    by_month: dict[date, MonthSpan] = {}
    for s in spans:
        old = by_month.get(s.month)
        by_month[s.month] = (
            s if old is None else MonthSpan(s.month, min(old.first, s.first), max(old.last, s.last))
        )
    return [by_month[m] for m in sorted(by_month)]


class PostgresCoverageReader:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def minute_spans(self, key: str) -> list[MonthSpan]:
        pool = self._given or get_pool()
        with exact_connection(pool) as conn:
            row = conn.execute("select id from instrument where key = %s", [key]).fetchone()
        if row is None:
            return []
        archived = [
            MonthSpan(m.month, m.first_ts, m.last_ts + _MINUTE)
            for m in PostgresArchiveStore(pool).archived(row[0])
        ]
        # One index probe per month between the oldest and the newest row, not a scan of them all.
        with exact_connection(pool) as conn:
            rows = conn.execute(
                "with ends as (select min(ts_open) lo, max(ts_open) hi from candle "
                "where instrument_id = %(id)s and tf = '1m'), "
                "months as (select generate_series(date_trunc('month', lo at time zone 'UTC'), "
                "date_trunc('month', hi at time zone 'UTC'), interval '1 month') m from ends "
                "where lo is not null) "
                "select m::date, x.lo, x.hi from months cross join lateral ("
                "select min(ts_open) lo, max(ts_open) hi from candle "
                "where instrument_id = %(id)s and tf = '1m' and ts_open >= m at time zone 'UTC' "
                "and ts_open < (m + interval '1 month') at time zone 'UTC') x "
                "where x.lo is not null",
                {"id": row[0]},
            ).fetchall()
        stored = [MonthSpan(r[0], r[1], r[2] + _MINUTE) for r in rows]
        return merge_spans([*archived, *stored])


def covered(wave: Sequence[MonthSpan], perp: Sequence[MonthSpan]) -> list[MonthSpan]:
    """The analysed series' spans where plans are possible: all of them up to the month the
    perpetual's history begins, and after it only where the perpetual has bars too."""
    if not perp:
        return list(wave)
    by_month = {p.month: p for p in perp}
    begins = min(by_month)
    out = []
    for w in wave:
        if w.month <= begins:
            out.append(w)
            continue
        p = by_month.get(w.month)
        if p is None:
            continue
        first, last = max(w.first, p.first), min(w.last, p.last)
        if first < last:
            out.append(MonthSpan(w.month, first, last))
    return out


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time(), UTC)


def trim(spans: Sequence[MonthSpan], start: date, end: date) -> tuple[date, date] | None:
    """[start, end) cut to the first and last covered day inside it; None when none is."""
    lo, hi = _midnight(start), _midnight(end)
    inside = [s for s in spans if s.last > lo and s.first < hi]
    if not inside:
        return None
    first = max(start, inside[0].first.astimezone(UTC).date())
    last = (inside[-1].last - _MINUTE).astimezone(UTC).date() + timedelta(days=1)
    return first, min(end, last)


def covered_days(spans: Sequence[MonthSpan], lo: datetime, hi: datetime) -> float:
    total = timedelta()
    for s in spans:
        overlap = min(hi, s.last) - max(lo, s.first)
        if overlap > timedelta():
            total += overlap
    return total / timedelta(days=1)


def months_in(lo: datetime, hi: datetime) -> list[date]:
    """The months [lo, hi) intersects."""
    out: list[date] = []
    month = lo.astimezone(UTC).date().replace(day=1)
    while _midnight(month) < hi:
        out.append(month)
        month = next_month(_midnight(month)).date()
    return out
