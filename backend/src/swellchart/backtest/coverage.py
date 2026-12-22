"""Which time has 1m data for a backtest (spec: Walk-forward replay).

Without 1m bars of the analysed series there is no price basis, so no plan can be made or
simulated; the same holds after the perpetual's history begins wherever its own bars are missing.
Before that the analysed series stands in for it. A run is trimmed to the covered days when it is
queued. The report counts each month's minutes against the ones that should exist (crypto trades
all the time, CME by its session calendar), and the simulation marks a plan `unknown` when a long
hole keeps its result from being known. The functions are pure; `PostgresCoverageReader` reads.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol

import numpy as np
import numpy.typing as npt
import polars as pl
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from swellchart.data.archive import next_month
from swellchart.data.archive_store import PostgresArchiveStore
from swellchart.data.frame import Instrument
from swellchart.data.hours import TradingHours, trading_hours_for
from swellchart.data.session_store import load_session_calendar
from swellchart.data.store import PostgresCandleStore
from swellchart.db import exact_connection, get_pool

_MINUTE = timedelta(minutes=1)
# More trading time than this without a 1m bar is a long hole: what the price did in it could have
# filled or stopped a plan, so its result is not known. Shorter gaps (a missing minute, a brief
# exchange outage) are read over.
LONG_HOLE = timedelta(minutes=60)


@dataclass(frozen=True, slots=True)
class MonthSpan:
    """The 1m bars of one month: from the first bar's open to the newest bar's close."""

    month: date
    first: datetime
    last: datetime
    minutes: int | None = None  # how many bars; None: every minute between the two


@dataclass(frozen=True, slots=True)
class SeriesCoverage:
    key: str
    spans: list[MonthSpan]
    hours: TradingHours | None  # None: unknown, so nothing counts as missing


class CoverageReader(Protocol):
    def minute_spans(self, key: str) -> list[MonthSpan]:
        """Every month with 1m bars of the instrument, in Postgres or archived, oldest first."""
        ...

    def trading_hours(self, key: str) -> TradingHours | None: ...


def series_coverage(
    reader: CoverageReader, wave: str, perp: str
) -> tuple[SeriesCoverage, SeriesCoverage]:
    """The analysed series and the perpetual, as `build_report` takes them."""
    w, p = (
        SeriesCoverage(k, reader.minute_spans(k), reader.trading_hours(k)) for k in (wave, perp)
    )
    return w, p


def merge_spans(spans: Sequence[MonthSpan]) -> list[MonthSpan]:
    """One span per month, from parts that share no minute."""
    by_month: dict[date, MonthSpan] = {}
    for s in spans:
        old = by_month.get(s.month)
        if old is None:
            by_month[s.month] = s
            continue
        counted = old.minutes is not None and s.minutes is not None
        by_month[s.month] = MonthSpan(
            s.month,
            min(old.first, s.first),
            max(old.last, s.last),
            (old.minutes or 0) + (s.minutes or 0) if counted else None,
        )
    return [by_month[m] for m in sorted(by_month)]


class PostgresCoverageReader:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _instrument(self, key: str) -> Instrument | None:
        found = PostgresCandleStore(self._given).instruments()
        return next((i for i in found if i.key == key), None)

    def trading_hours(self, key: str) -> TradingHours | None:
        instrument = self._instrument(key)
        if instrument is None:
            return None
        if instrument.session_profile_id is None:
            return trading_hours_for(instrument)
        return load_session_calendar(self._given).hours_for(instrument)

    def minute_spans(self, key: str) -> list[MonthSpan]:
        instrument = self._instrument(key)
        if instrument is None:
            return []
        archived = {m.month: m for m in PostgresArchiveStore(self._given).archived(instrument.id)}
        # A month can be in both places until its archived rows are deleted: of the rows in
        # Postgres, the ones inside the archived range are the same minutes.
        ranges = {"months": list(archived)}
        ranges["firsts"] = [m.first_ts for m in archived.values()]
        ranges["lasts"] = [m.last_ts for m in archived.values()]
        with (
            exact_connection(self._given or get_pool()) as conn,
            conn.cursor(row_factory=dict_row) as cur,
        ):
            cur.execute(
                "with a as (select * from unnest(%(months)s::date[], %(firsts)s::timestamptz[], "
                "%(lasts)s::timestamptz[]) as t(month, first_ts, last_ts)), "
                "live as (select date_trunc('month', ts_open at time zone 'UTC')::date as month, "
                "ts_open from candle where instrument_id = %(id)s and tf = '1m') "
                "select month, min(ts_open) as lo, max(ts_open) as hi, "
                "count(*) filter (where a.month is not null "
                "  and ts_open between a.first_ts and a.last_ts) as inside, "
                "count(*) filter (where a.month is null "
                "  or ts_open not between a.first_ts and a.last_ts) as outside "
                "from live left join a using (month) group by month",
                {"id": instrument.id, **ranges},
            )
            live = {r["month"]: r for r in cur.fetchall()}
        out = []
        for month in sorted({*archived, *live}):
            a, r = archived.get(month), live.get(month)
            firsts: list[datetime] = [a.first_ts] if a else []
            lasts: list[datetime] = [a.last_ts] if a else []
            inside = outside = 0
            if r:
                firsts.append(r["lo"])
                lasts.append(r["hi"])
                inside, outside = r["inside"], r["outside"]
            minutes = max(a.row_count if a else 0, inside) + outside
            out.append(MonthSpan(month, min(firsts), max(lasts) + _MINUTE, minutes))
        return out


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


def _share(span: MonthSpan, hours: TradingHours | None) -> float:
    """How much of the trading time between the month's first and last bar has its bar."""
    if span.minutes is None or hours is None:
        return 1.0
    expected = hours.trading_time_between(span.first, span.last) / _MINUTE
    return min(1.0, span.minutes / expected) if expected > 0 else 1.0


def covered_days(wave: SeriesCoverage, perp: SeriesCoverage, lo: datetime, hi: datetime) -> float:
    """The days of [lo, hi) with data, each month weighted by the share of its minutes there are
    (the lesser of the two series', where both are needed)."""
    shares = {s.month: _share(s, wave.hours) for s in wave.spans}
    begins = perp.spans[0].month if perp.spans else None
    for p in perp.spans:
        if p.month in shares and begins is not None and p.month > begins:
            shares[p.month] = min(shares[p.month], _share(p, perp.hours))
    total = timedelta()
    for s in covered(wave.spans, perp.spans):
        overlap = min(hi, s.last) - max(lo, s.first)
        if overlap > timedelta():
            total += overlap * shares[s.month]
    return total / timedelta(days=1)


def missing_minutes(series: SeriesCoverage, lo: datetime, hi: datetime, until: datetime) -> int:
    """Trading minutes of [lo, hi) without a bar, from the series' first bar to `until`."""
    if series.hours is None or not series.spans:
        return 0
    a, b = max(lo, series.spans[0].first), min(hi, until)
    if b <= a:
        return 0
    present = timedelta()
    for s in series.spans:
        x, y = max(a, s.first), min(b, s.last)
        if x < y:
            present += series.hours.trading_time_between(x, y) * _share(s, series.hours)
    return max(0, round((series.hours.trading_time_between(a, b) - present) / _MINUTE))


Hole = tuple[datetime, datetime]  # [the last bar's close, the next bar's open)


class HoleFinder:
    """The long holes of a 1m series read in order, from `start`."""

    def __init__(self, start: datetime, hours: TradingHours | None) -> None:
        self._cursor = start
        self._hours = hours
        self.holes: list[Hole] = []

    def add(self, opens: npt.NDArray[np.datetime64]) -> None:
        """Naive UTC `ts_open` of the next bars, ascending, spikes included."""
        if self._hours is None or not len(opens):
            return
        closes = opens + np.timedelta64(1, "m")
        start = np.datetime64(self._cursor.astimezone(UTC).replace(tzinfo=None), "us")
        before = np.concatenate((np.array([start], dtype=closes.dtype), closes[:-1]))
        for i in np.nonzero(opens - before > np.timedelta64(LONG_HOLE))[0]:
            self._check(_aware(before[i]), _aware(opens[i]))
        self._cursor = _aware(closes[-1])

    def close(self, end: datetime) -> None:
        """No more bars before `end`."""
        if self._hours is not None:
            self._check(self._cursor, end)

    def _check(self, a: datetime, b: datetime) -> None:
        assert self._hours is not None  # noqa: S101
        if b > a and self._hours.trading_time_between(a, b) > LONG_HOLE:
            self.holes.append((a, b))


def _aware(value: np.datetime64) -> datetime:
    found: datetime = value.astype("datetime64[us]").item()
    return found.replace(tzinfo=UTC)


def opens_of(frame: pl.DataFrame) -> npt.NDArray[np.datetime64]:
    return frame["ts_open"].dt.replace_time_zone(None).to_numpy()


def long_holes(
    frames: Iterator[pl.DataFrame], start: datetime, end: datetime, hours: TradingHours | None
) -> list[Hole]:
    """The long holes of [start, end) in 1m frames of that range, oldest first."""
    finder = HoleFinder(start, hours)
    for frame in frames:
        finder.add(opens_of(frame))
    finder.close(end)
    return finder.holes


def months_in(lo: datetime, hi: datetime) -> list[date]:
    """The months [lo, hi) intersects."""
    out: list[date] = []
    month = lo.astimezone(UTC).date().replace(day=1)
    while _midnight(month) < hi:
        out.append(month)
        month = next_month(_midnight(month)).date()
    return out
