"""Which time has 1m data for a backtest (spec: Walk-forward replay).

Without 1m bars of the analysed series there is no price basis, so no plan can be made or
simulated; the same holds after the perpetual's history begins wherever its own bars are missing.
Before that the analysed series stands in for it. A run is trimmed to the covered days when it is
queued, by the months' first and last bars. Each year's replay then counts, inside its own range,
the minutes that have no bar but should (crypto trades all the time, CME by its session calendar),
and the simulation marks a plan `unknown` when a long hole keeps its result from being known. The
functions are pure; `PostgresCoverageReader` reads.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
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
from swellchart.data.hours import TradingHours
from swellchart.data.store import PostgresCandleStore
from swellchart.db import exact_connection, get_pool

_MINUTE = timedelta(minutes=1)
# More trading time than this without a 1m bar is a long hole: what the price did in it could have
# filled or stopped a plan, so its result is not known. Shorter gaps (a missing minute, a brief
# exchange outage) are read over.
LONG_HOLE = timedelta(minutes=60)
# How far before the first plan and past the last order window holes are looked for, so one that
# crosses either end is measured: `LONG_HOLE` of trading time, across the longest CME closure.
HOLE_MARGIN = LONG_HOLE + timedelta(days=4)


@dataclass(frozen=True, slots=True)
class MonthSpan:
    """The 1m bars of one month: from the first bar's open to the newest bar's close."""

    month: date
    first: datetime
    last: datetime


@dataclass(frozen=True, slots=True)
class SeriesCoverage:
    key: str
    spans: list[MonthSpan]


class CoverageReader(Protocol):
    def minute_spans(self, key: str) -> list[MonthSpan]:
        """Every month with 1m bars of the instrument, in Postgres or archived, oldest first."""
        ...


def series_coverage(
    reader: CoverageReader, wave: str, perp: str
) -> tuple[SeriesCoverage, SeriesCoverage]:
    """The analysed series and the perpetual, as `build_report` takes them."""
    w, p = (SeriesCoverage(k, reader.minute_spans(k)) for k in (wave, perp))
    return w, p


def merge_spans(spans: Sequence[MonthSpan]) -> list[MonthSpan]:
    """One span per month."""
    by_month: dict[date, MonthSpan] = {}
    for s in spans:
        old = by_month.get(s.month, s)
        by_month[s.month] = MonthSpan(s.month, min(old.first, s.first), max(old.last, s.last))
    return [by_month[m] for m in sorted(by_month)]


class PostgresCoverageReader:
    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def minute_spans(self, key: str) -> list[MonthSpan]:
        found = PostgresCandleStore(self._given).instruments()
        instrument = next((i for i in found if i.key == key), None)
        if instrument is None:
            return []
        spans = [
            MonthSpan(m.month, m.first_ts, m.last_ts + _MINUTE)
            for m in PostgresArchiveStore(self._given).archived(instrument.id)
        ]
        with (
            exact_connection(self._given or get_pool()) as conn,
            conn.cursor(row_factory=dict_row) as cur,
        ):
            cur.execute(
                "select date_trunc('month', ts_open at time zone 'UTC')::date as month, "
                "min(ts_open) as lo, max(ts_open) as hi from candle "
                "where instrument_id = %s and tf = '1m' group by month",
                [instrument.id],
            )
            spans += [MonthSpan(r["month"], r["lo"], r["hi"] + _MINUTE) for r in cur.fetchall()]
        return merge_spans(spans)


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


Hole = tuple[datetime, datetime]  # [the last bar's close, the next bar's open)


class HoleFinder:
    """The holes of a 1m series read in order, from `start`: those with more than `longer_than` of
    trading time without a bar."""

    def __init__(
        self, start: datetime, hours: TradingHours | None, *, longer_than: timedelta = LONG_HOLE
    ) -> None:
        self._cursor = start
        self._hours = hours
        self._longer_than = longer_than
        self.holes: list[Hole] = []

    def add(self, opens: npt.NDArray[np.datetime64]) -> None:
        """Naive UTC `ts_open` of the next bars, ascending, spikes included."""
        if self._hours is None or not len(opens):
            return
        closes = opens + np.timedelta64(1, "m")
        start = np.datetime64(self._cursor.astimezone(UTC).replace(tzinfo=None), "us")
        before = np.concatenate((np.array([start], dtype=closes.dtype), closes[:-1]))
        for i in np.nonzero(opens - before > np.timedelta64(self._longer_than))[0]:
            self._check(_aware(before[i]), _aware(opens[i]))
        self._cursor = _aware(closes[-1])

    def close(self, end: datetime) -> None:
        """No more bars before `end`."""
        if self._hours is not None:
            self._check(self._cursor, end)

    def _check(self, a: datetime, b: datetime) -> None:
        assert self._hours is not None  # noqa: S101
        if b > a and self._hours.trading_time_between(a, b) > self._longer_than:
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


def _overlap(holes: Sequence[Hole], others: Sequence[Hole]) -> Iterator[Hole]:
    """The parts two ordered hole lists share."""
    i = j = 0
    while i < len(holes) and j < len(others):
        a, b = max(holes[i][0], others[j][0]), min(holes[i][1], others[j][1])
        if a < b:
            yield a, b
        if holes[i][1] <= others[j][1]:
            i += 1
        else:
            j += 1


@dataclass(frozen=True, slots=True)
class SeriesMinutes:
    """One series for `count_minutes`: its stored 1m frames or their opens, oldest first."""

    hours: TradingHours | None  # None: unknown, so nothing counts as missing
    first: datetime | None  # the open of its first bar anywhere
    opens: Iterable[npt.NDArray[np.datetime64]]  # ascending, naive UTC


@dataclass(frozen=True, slots=True)
class MinuteCount:
    covered_days: float  # of the range, less the trading time a needed series has no bar for
    missing_wave: int  # trading minutes without a bar, from the series' first bar on
    missing_perp: int


def count_minutes(
    wave: SeriesMinutes, perp: SeriesMinutes, lo: datetime, hi: datetime, until: datetime | None
) -> MinuteCount:
    """The 1m data of [lo, hi). Plans need the analysed series, and the perpetual too from its
    first minute on; `until` is the close of the newest bar of either."""
    if wave.first is None or until is None:
        return MinuteCount(0.0, 0, 0)
    end = min(hi, until)
    start = max(lo, wave.first)
    if end <= start:
        return MinuteCount(0.0, 0, 0)

    def holes(series: SeriesMinutes, begins: datetime) -> list[Hole]:
        if end <= begins:
            return []
        finder = HoleFinder(begins, series.hours, longer_than=timedelta())
        upper = np.datetime64(end.astimezone(UTC).replace(tzinfo=None), "us")
        lower = np.datetime64(begins.astimezone(UTC).replace(tzinfo=None), "us")
        for opens in series.opens:
            finder.add(opens[(opens >= lower) & (opens < upper)])
        finder.close(end)
        return finder.holes

    def trading(found: Iterable[Hole], hours: TradingHours | None) -> timedelta:
        if hours is None:
            return timedelta()
        return sum((hours.trading_time_between(a, b) for a, b in found), timedelta())

    wave_holes = holes(wave, start)
    perp_holes = [] if perp.first is None else holes(perp, max(start, perp.first))
    lost_wave = trading(wave_holes, wave.hours)
    lost_perp = trading(perp_holes, perp.hours)
    # What both lack is one lost minute, not two.
    lost = lost_wave + lost_perp - trading(_overlap(wave_holes, perp_holes), wave.hours)
    return MinuteCount(
        (end - start - lost) / timedelta(days=1),
        round(lost_wave / _MINUTE),
        round(lost_perp / _MINUTE),
    )


def months_in(lo: datetime, hi: datetime) -> list[date]:
    """The months [lo, hi) intersects."""
    out: list[date] = []
    month = lo.astimezone(UTC).date().replace(day=1)
    while _midnight(month) < hi:
        out.append(month)
        month = next_month(_midnight(month)).date()
    return out
