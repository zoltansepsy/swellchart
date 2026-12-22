"""The fill tracker: folds an instrument's 1m bars into every computed gap's fill state, live
(resuming from a daily checkpoint and rescanning the last 7 days) and as a backfill (month by
month). Both give the same result. It reads before it writes and never holds a transaction while
reading."""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import polars as pl

from swellchart.data.cme_live import CmePollReport
from swellchart.data.frame import Instrument
from swellchart.data.store import CandleStore, MarketReader
from swellchart.domain import GapStatus, Timeframe
from swellchart.gaps.fill_store import FillStore, FillWrite, TrackedGap
from swellchart.gaps.fills import (
    FILL_RESCAN,
    FillResult,
    FillState,
    MinuteArrays,
    advance,
    checkpoint_time,
    result_of,
)
from swellchart.gaps.job import history_chunks

log = logging.getLogger(__name__)

_EARLIEST = datetime.min.replace(tzinfo=UTC)
_LATEST = datetime.max.replace(tzinfo=UTC)


class MinuteReader(Protocol):
    def read(self, instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        """1m candles, start <= ts_open < end, oldest first."""
        ...


class MonthSource(Protocol):
    def iter_months(
        self, instrument: Instrument, start: datetime, end: datetime
    ) -> Iterator[pl.DataFrame]:
        """One non-empty frame per calendar month, oldest first."""
        ...


@dataclass(frozen=True, slots=True)
class FillReport:
    key: str
    end: datetime
    tracked: int = 0
    changed: int = 0
    events: int = 0
    needs_history: int = 0
    filled: int = 0
    partial: int = 0
    open: int = 0
    skipped: str | None = None


def _count(results: Sequence[FillResult]) -> tuple[int, int, int]:
    n = [0, 0, 0]
    for r in results:
        n[(GapStatus.FILLED, GapStatus.PARTIAL, GapStatus.OPEN).index(r.status)] += 1
    return n[0], n[1], n[2]


class FillTracker:
    def __init__(self, store: FillStore, minutes: MinuteReader, reader: MarketReader) -> None:
        self._store = store
        self._minutes = minutes
        self._reader = reader
        self._warned: dict[int, int] = {}

    def watermark(self, instrument_id: int) -> datetime | None:
        return self._store.watermark(instrument_id)

    def track(self, instrument: Instrument, end: datetime, *, emit_events: bool) -> FillReport:
        """Brings every computed gap's fill state of the instrument up to `end` (exclusive: 1m
        data before it must be complete). Reads only Postgres's 1m bars."""
        wm = self._store.watermark(instrument.id)
        if wm is not None and end < wm:
            return FillReport(
                instrument.key, end, skipped=f"already tracked until {wm:%Y-%m-%d %H:%M}"
            )
        cp = checkpoint_time(end)
        first = self._reader.first_ts(instrument.id, Timeframe.M1)
        plan: list[tuple[TrackedGap, datetime, FillState]] = []
        needs = 0
        for t in self._store.trackable(instrument.id):
            problem = t.gap.problem()
            if problem:
                log.warning("%s: gap %d is not tracked: %s", instrument.key, t.gap.id, problem)
                continue
            resume, state = t.checkpoint or (t.gap.scan_from, FillState.start(t.gap))
            if first is None or resume < first:
                needs += 1
                continue
            plan.append((t, resume, state))
        self._warn(instrument, needs)
        writes: list[FillWrite] = []
        if plan:
            frame = self._minutes.read(instrument, min(p[1] for p in plan), end)
            bars = MinuteArrays.of(frame)
            for t, resume, state in plan:
                writes.append(self._fold(t, resume, state, bars, cp, end, wm))
        saved = self._store.save(instrument, writes, end, emit_events=emit_events)
        filled, partial, open_ = _count([w.result for w in writes])
        return FillReport(
            instrument.key, end, len(writes), saved.rows_changed, saved.events, needs,
            filled, partial, open_,
        )  # fmt: skip

    @staticmethod
    def _fold(
        t: TrackedGap,
        resume: datetime,
        state: FillState,
        bars: MinuteArrays,
        cp: datetime,
        end: datetime,
        wm: datetime | None,
    ) -> FillWrite:
        g = t.gap
        new_checkpoint = False
        checkpoint_at, checkpoint = resume, state
        if resume < cp:
            checkpoint = advance(g, state, bars, resume, cp)
            checkpoint_at, new_checkpoint = cp, True
            state = advance(g, checkpoint, bars, cp, end)
        else:
            state = advance(g, state, bars, resume, end)
            new_checkpoint = t.checkpoint is None
        # Announce the fills of gaps in the live window, where #15 announces formed and revised: a
        # gap it just revised (its checkpoint no longer matches) or formed after a failed poll is
        # new to this tracker but not old. No wm (a deploy) and no old gaps (a backfill, which ends
        # 7 days before the data) announce nothing.
        may_emit = t.tracked or (wm is not None and g.formed_at >= wm - FILL_RESCAN)
        read_at = t.checkpoint[0] if t.checkpoint else None
        return FillWrite(g, t.break_kind, result_of(g, state), checkpoint_at, checkpoint,
                         new_checkpoint, may_emit, True, read_at)  # fmt: skip

    def _warn(self, instrument: Instrument, needs: int) -> None:
        if self._warned.get(instrument.id, 0) != needs:
            self._warned[instrument.id] = needs
            if needs:
                log.warning(
                    "%s: %d gaps need `swellchart-data gaps fills %s`",
                    instrument.key, needs, instrument.key,
                )  # fmt: skip


def track_history(
    store: FillStore,
    months: MonthSource,
    instrument: Instrument,
    data_end: datetime,
    *,
    since: datetime | None,
    dry_run: bool,
    available_from: datetime | None = None,
) -> FillReport:
    """Every computed gap's fill state from its scan start to `data_end`, by month. Writes no
    events. Call it outside any transaction: `months` may open its own connections.
    `available_from` is the first minute `months` can supply (None: all of it). A gap that starts
    before it would get a wrong state, so it is reported as `needs_history` and not written, as
    the live tracker does."""
    gaps = [t.gap for t in store.computed(instrument.id, since)]
    gaps = [g for g in gaps if g.problem() is None]
    needs = 0
    if available_from is not None:
        needs = sum(1 for g in gaps if g.scan_from < available_from)
        gaps = [g for g in gaps if g.scan_from >= available_from]
    cp = checkpoint_time(data_end)
    states: dict[int, FillState] = {g.id: FillState.start(g) for g in gaps}
    checkpoints: dict[int, tuple[datetime, FillState]] = {
        g.id: (g.scan_from, states[g.id]) for g in gaps if g.scan_from >= cp
    }
    if gaps:
        for frame in months.iter_months(instrument, min(g.scan_from for g in gaps), data_end):
            bars = MinuteArrays.of(frame)
            if not len(bars):
                continue
            reaches = bars.ts[-1] >= cp
            for g in gaps:
                state = states[g.id]
                if g.id not in checkpoints and reaches:
                    state = advance(g, state, bars, _EARLIEST, cp)
                    checkpoints[g.id] = (cp, state)
                states[g.id] = advance(g, state, bars, _EARLIEST, _LATEST)
    for g in gaps:
        # No frame reached cp: nothing happened after it, so the final state is the state at cp.
        checkpoints.setdefault(g.id, (cp, states[g.id]))
    results = {g.id: result_of(g, states[g.id]) for g in gaps}
    writes = [
        FillWrite(g, None, results[g.id], checkpoints[g.id][0], checkpoints[g.id][1], True, False)
        for g in gaps
    ]
    filled, partial, open_ = _count(list(results.values()))
    changed = 0
    if not dry_run:
        changed = store.save(
            instrument, writes, data_end, emit_events=False, history=True
        ).rows_changed
    return FillReport(
        instrument.key, data_end, len(gaps), changed, 0, needs, filled, partial, open_
    )


class GapFillJob:
    def __init__(self, tracker: FillTracker, instruments: Sequence[Instrument]) -> None:
        self._tracker = tracker
        self._by_key = {i.key: i for i in instruments}

    def after_poll(self, reports: list[CmePollReport], now: datetime) -> None:
        """Tracks the series a poll stored, filled or rolled anything in. One instrument's failure
        is logged and the rest run."""
        for report in reports:
            instrument = self._by_key.get(report.key)
            if instrument is None or not (report.stored or report.filled or report.rolls):
                continue
            try:
                self._tracker.track(instrument, report.end, emit_events=True)
            except Exception:
                log.exception("gap fills for %s failed", report.key)


class PostgresMonths:
    """`MonthSource` on Postgres only, for when the archive's Storage is not configured."""

    def __init__(self, store: CandleStore) -> None:
        self._store = store

    def iter_months(
        self, instrument: Instrument, start: datetime, end: datetime
    ) -> Iterator[pl.DataFrame]:
        for lo, hi in history_chunks(start, end):
            with self._store.session() as s:
                frame = s.read_range(instrument.id, Timeframe.M1, lo, hi)
            if not frame.is_empty():
                yield frame
