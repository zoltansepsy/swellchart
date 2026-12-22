"""Session gap detection: the detector, the job that runs it after each CME poll, and the history
runner (spec: Gap module). The detector reads minutes first and writes in one short transaction at
the end; it never reads while holding a lock."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import polars as pl

from swellchart.data.cme_live import CmePollReport
from swellchart.data.cme_store import StoredContract
from swellchart.data.frame import Instrument
from swellchart.data.sessions import SessionCalendar
from swellchart.data.store import CandleStore
from swellchart.domain import BreakKind, GapTier, Timeframe
from swellchart.gaps.breaks import Anomaly, FoundBreak, find_breaks
from swellchart.gaps.reconcile import Desired
from swellchart.gaps.session_bars import session_bars
from swellchart.gaps.session_gaps import BASIS_LOOKBACK, basis_at, session_gap, spot_key_for
from swellchart.gaps.store import GapStore, ReconcileResult, Scope, SessionBarsWrite
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)

# Longer than the longest closure (Thursday 16:00 to Sunday 17:00 is 73 h) plus the CME poll's
# 3-day catch-up.
LIVE_RESCAN = timedelta(days=7)
LOOKAHEAD = timedelta(days=7)  # history chunks read this far past their end for "after" trades
_PAD = timedelta(days=8)
_MIN = timedelta(minutes=1)


class MinuteSource(Protocol):
    def read(self, instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        """1m candles, start <= ts_open < end, oldest first."""
        ...


class StoreMinutes:
    """Postgres only: the last `one_minute_days_in_postgres` days."""

    def __init__(self, store: CandleStore) -> None:
        self._store = store

    def read(self, instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        with self._store.session() as s:
            return s.read_range(instrument.id, Timeframe.M1, start, end)


class ContractSource(Protocol):
    def contracts(self, continuous_id: int) -> list[StoredContract]: ...

    def fills(self, instrument_id: int, start: datetime, end: datetime) -> list[datetime]: ...


@dataclass(frozen=True, slots=True)
class RunReport:
    key: str
    scope: Scope | None
    breaks: dict[BreakKind, int]
    gaps_primary: int
    gaps_minor: int
    unscheduled: int
    pending: int
    anomalies: tuple[Anomaly, ...]
    roll_skips: tuple[FoundBreak, ...]
    changes: ReconcileResult | None  # None for a dry run or a skipped run
    skipped: str | None = None


def _skipped(key: str, why: str) -> RunReport:
    return RunReport(key, None, {}, 0, 0, 0, 0, (), (), None, why)


class SessionGapDetector:
    def __init__(
        self,
        calendar: SessionCalendar,
        minutes: MinuteSource,
        contracts: ContractSource,
        store: GapStore,
        settings: Callable[[], AnalysisSettings],
        instruments: Callable[[], list[Instrument]],
    ) -> None:
        self._calendar = calendar
        self._minutes = minutes
        self._contracts = contracts
        self._store = store
        self._settings = settings
        self._instruments = instruments
        self._logged: set[tuple[int, datetime]] = set()  # anomalies and roll skips already warned

    def run(
        self,
        instrument: Instrument,
        start: datetime,
        end: datetime,
        *,
        data_end: datetime,
        emit_events: bool,
        dry_run: bool = False,
    ) -> RunReport:
        schedule = self._calendar.schedule_for(instrument)
        if schedule is None:
            return _skipped(instrument.key, "no session profile")
        settings = self._settings()
        if instrument.symbol not in settings.gaps.markets:
            return _skipped(instrument.key, "not in gaps.markets")
        read_end = min(end + LOOKAHEAD, data_end)
        closures = schedule.closed_between(start - _PAD, read_end + _PAD)
        # Read from the end of the closure before the first one that is not over at `start`: when
        # `start` falls inside a closure, the bars before it are needed too.
        first_open = next((i for i, c in enumerate(closures) if c.end > start), None)
        read_start = closures[first_open - 1].end if first_open else start - _PAD
        read_start = min(read_start, start)
        bars = self._minutes.read(instrument, read_start, read_end)
        if bars.is_empty():
            return _skipped(instrument.key, "no 1m data")
        # Retention guard: rows before the first bar we can see are never touched.
        scope_start = max(start, bars["ts_open"][0])
        scope_end = min(end, data_end)
        fills = set(self._contracts.fills(instrument.id, read_start, read_end))
        contract_instruments: dict[str, Instrument] | None = None

        def contract_bars(symbol: str, s: datetime, e: datetime) -> pl.DataFrame | None:
            nonlocal contract_instruments
            if contract_instruments is None:
                contract_instruments = {
                    c.info.contract_symbol: c.instrument
                    for c in self._contracts.contracts(instrument.id)
                }
            inst = contract_instruments.get(symbol)
            return None if inst is None else self._minutes.read(inst, s, e)

        scan = find_breaks(
            bars,
            fills,
            closures,
            scope_start=scope_start,
            scope_end=scope_end,
            data_end=data_end,
            contract_bars=contract_bars,
        )
        spot_key = spot_key_for(instrument, settings)
        spot_instrument = (
            next((i for i in self._instruments() if i.key == spot_key), None) if spot_key else None
        )
        desired: list[Desired] = []
        primary = minor = 0
        for b in scan.breaks:
            gap = session_gap(b, settings.gaps, None)
            if (
                gap is not None
                and spot_instrument is not None
                and b.first_bar_at is not None
                and b.first_price_after is not None
            ):
                minute = b.first_bar_at
                spot = self._minutes.read(spot_instrument, minute - BASIS_LOOKBACK, minute + _MIN)
                gap = session_gap(b, settings.gaps, basis_at(b.first_price_after, minute, spot))
            if gap is not None:
                if gap.tier is GapTier.PRIMARY:
                    primary += 1
                else:
                    minor += 1
            desired.append(Desired(b, gap))
        desired.extend(Desired(u, None) for u in scan.unscheduled)
        bars_1d = session_bars(bars, closures, start=scope_start, end=scope_end)
        scope = Scope(scope_start, max(scan.settled_until, scope_start))
        changes: ReconcileResult | None = None
        if not dry_run:
            changes = self._store.apply(
                instrument,
                scope,
                desired,
                SessionBarsWrite(scope_start, scope_end, bars_1d),
                emit_events=emit_events,
            )
        self._warn(instrument, scan.anomalies, scan.roll_skips)
        if changes is not None and changes.changed:
            log.info("session gaps %s: %s", instrument.key, changes)
        return RunReport(
            instrument.key,
            scope,
            dict(Counter(b.kind for b in scan.breaks)),
            primary,
            minor,
            len(scan.unscheduled),
            len(scan.pending),
            scan.anomalies,
            scan.roll_skips,
            changes,
        )

    def _warn(
        self, instrument: Instrument, anomalies: Sequence[Anomaly], skips: Sequence[FoundBreak]
    ) -> None:
        """One warning per anomaly and roll skip, not one per rescan."""
        for a in anomalies:
            if (instrument.id, a.closure.start) not in self._logged:
                self._logged.add((instrument.id, a.closure.start))
                log.warning(
                    "%s: %d bar(s) inside the scheduled closure %s to %s (%s), first at %s: the "
                    "schedule disagrees with the data",
                    instrument.key, a.bars, a.closure.start, a.closure.end,
                    a.closure.kind.value, a.first_ts,
                )  # fmt: skip
        for b in skips:
            if (instrument.id, b.ts_close) not in self._logged:
                self._logged.add((instrument.id, b.ts_close))
                log.warning("%s: break at %s skipped: %s", instrument.key, b.ts_close, b.notes)


class SessionGapJob:
    def __init__(self, detector: SessionGapDetector, instruments: Sequence[Instrument]) -> None:
        self._detector = detector
        self._by_key = {i.key: i for i in instruments}

    def after_poll(self, reports: list[CmePollReport], now: datetime) -> None:
        """Rescans the last LIVE_RESCAN of each series a poll stored, filled or rolled anything in.
        One instrument's failure is logged and the rest run."""
        for report in reports:
            instrument = self._by_key.get(report.key)
            if instrument is None or not (report.stored or report.filled or report.rolls):
                continue
            try:
                self._detector.run(
                    instrument,
                    report.end - LIVE_RESCAN,
                    report.end,
                    data_end=report.end,
                    emit_events=True,
                )
            except Exception:
                log.exception("session gaps for %s failed", report.key)


def _next_month(m: datetime) -> datetime:
    return datetime(m.year + (m.month == 12), m.month % 12 + 1, 1, tzinfo=UTC)


def history_chunks(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """[start, end) cut at calendar months, oldest first."""
    chunks = []
    month = datetime(start.year, start.month, 1, tzinfo=UTC)
    while month < end:
        upper = _next_month(month)
        chunks.append((max(start, month), min(end, upper)))
        month = upper
    return chunks


def run_history(
    detector: SessionGapDetector,
    instrument: Instrument,
    start: datetime,
    end: datetime,
    *,
    data_end: datetime,
    dry_run: bool,
) -> Iterator[RunReport]:
    """Calendar month by month; history writes no events."""
    for lo, hi in history_chunks(start, end):
        yield detector.run(
            instrument, lo, hi, data_end=data_end, emit_events=False, dry_run=dry_run
        )
