"""The ingest service (spec: Data layer): validate, flag spikes, store, resample, report.

Live feeds (#9, #10) call `ingest` with closed 1m bars, then `FeedHealth.record`, then dispatch
`IngestResult.closed()` and `rechecked[*].changes` to the pipeline. Backfills call
`ingest(..., resample=False)` in chunks and then `rebuild`.

Every ingest runs in one transaction that holds advisory locks on the instrument and on the
instruments whose spike checks use it as a peer, taken in id order.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import polars as pl

from swellchart.data.exchanges import FeedError, FeedUnavailable
from swellchart.data.frame import CANDLE_COLUMNS, Instrument, conform
from swellchart.data.hours import TradingHours, trading_hours_for
from swellchart.data.quality import (
    SPIKE_HISTORY_BARS,
    HoleRange,
    contradicted,
    flag_spikes,
    to_ranges,
    validate_bars,
)
from swellchart.data.resample import BarChanges, classify_buckets
from swellchart.data.store import CandleSession, CandleStore
from swellchart.data.timeframes import (
    DURATION,
    ORDER,
    Bucket,
    bucket_end,
    bucket_start,
    higher_timeframes,
)
from swellchart.domain import Timeframe
from swellchart.settings import DataSettings

log = logging.getLogger(__name__)

# Provided by #9 (ccxt) and #10 (Databento): bars for [start, end) of one instrument.
Refetch = Callable[[Instrument, datetime, datetime], pl.DataFrame]
_MAX_FAILED_RANGES = 3  # a `keep_going` repair stops here

_MINUTE = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class RejectedBar:
    ts_open: datetime
    reason: str


@dataclass(frozen=True, slots=True)
class PeerUpdate:
    instrument: str
    minutes: tuple[datetime, ...]
    changes: Mapping[Timeframe, BarChanges]


@dataclass(frozen=True, slots=True)
class RepairResult:
    holes: list[HoleRange]  # the holes that remain
    # The ingests the re-fetches caused: dispatch their closed() and rechecked like any ingest.
    ingests: tuple[IngestResult, ...] = ()
    # With `keep_going`: the re-fetches that failed, in the order tried. Their minutes are neither
    # filled nor recorded, so a later run asks for them again.
    failures: tuple[tuple[HoleRange, FeedError], ...] = ()
    gave_up: bool = False  # too many failed: the ranges after the last one were not tried

    @property
    def failure(self) -> FeedError | None:
        """The one to report: the first permanent error, as it will not pass by itself, else the
        first."""
        errors = [error for _, error in self.failures]
        permanent = (e for e in errors if not isinstance(e, FeedUnavailable))
        return next(permanent, errors[0] if errors else None)


@dataclass(frozen=True, slots=True)
class IngestResult:
    instrument: str
    stored: int
    rejected: tuple[RejectedBar, ...]
    spikes: tuple[datetime, ...]  # new bars flagged in this call
    last_bar_close: datetime | None  # max(ts_open) + DURATION[tf] of the stored bars
    changes: Mapping[Timeframe, BarChanges]  # empty when resample=False
    rechecked: tuple[PeerUpdate, ...]  # instruments whose spike flags these bars changed
    # Already stored minutes of this instrument whose flag flipped because these bars arrived late.
    reflagged: tuple[datetime, ...] = ()

    def closed(self) -> list[tuple[Timeframe, Bucket]]:
        """The bars to dispatch to the pipeline, sorted by (bucket end, timeframe order)."""
        out = [(tf, b) for tf, c in self.changes.items() for b in c.closed]
        return sorted(out, key=lambda item: (item[1].end, ORDER.index(item[0])))


def _datetimes(series: pl.Series) -> list[datetime]:
    return [ts for ts in series.to_list() if isinstance(ts, datetime)]


def _bucket_runs(starts: Sequence[datetime], tf: Timeframe) -> list[tuple[datetime, datetime]]:
    """Runs [lo, hi) of consecutive buckets of `tf`; a run can span many weeks."""
    runs: list[tuple[datetime, datetime]] = []
    for start in sorted(set(starts)):
        if runs and runs[-1][1] == start:
            runs[-1] = (runs[-1][0], bucket_end(start, tf))
        else:
            runs.append((start, bucket_end(start, tf)))
    return runs


class CandleService:
    def __init__(self, store: CandleStore, settings: DataSettings) -> None:
        self._store = store
        self._settings = settings
        self._warned: set[str] = set()

    # Ingest ------------------------------------------------------------------------------------

    def ingest(
        self,
        instrument: Instrument,
        bars: pl.DataFrame,
        *,
        tf: Timeframe = Timeframe.M1,
        now: datetime | None = None,
        resample: bool = True,
    ) -> IngestResult:
        now = now or datetime.now(UTC)
        valid, rejected = validate_bars(bars, tf, now=now)
        rejects = tuple(
            RejectedBar(ts, reason)
            for ts, reason in rejected.select("ts_open", "reason").iter_rows()
        )
        if rejects:
            counts: dict[str, int] = defaultdict(int)
            for r in rejects:
                counts[r.reason] += 1
            log.warning("Rejected bars for %s %s: %s", instrument.key, tf.value, dict(counts))
        if valid.is_empty():
            return IngestResult(instrument.key, 0, rejects, (), None, {}, ())

        is_base = tf is Timeframe.M1
        # Loaded before the session: a second pool connection inside it could starve the pool.
        by_key = {i.key: i for i in self._store.instruments()}
        dependents = self._dependents(instrument, by_key) if is_base else []
        with self._store.session() as s:
            s.lock_instruments([instrument.id, *(d.id for d in dependents)])
            prev_last = s.latest_ts(instrument.id, tf)
            changed: pl.DataFrame | None = None
            if is_base and self._flags_late_bars(instrument, valid, prev_last):
                valid, changed = self._flag_late(s, instrument, valid, by_key)
            elif is_base:
                valid = self._flag(s, instrument, valid, by_key)
            spikes = tuple(_datetimes(valid.filter(pl.col("is_spike"))["ts_open"]))
            stored = s.upsert(instrument.id, tf, valid)
            minutes = _datetimes(valid["ts_open"])
            reflagged: tuple[datetime, ...] = ()
            if changed is not None and not changed.is_empty():
                s.upsert(instrument.id, tf, changed)
                reflagged = tuple(_datetimes(changed["ts_open"]))
            if is_base:
                s.clear_holes(instrument.id, minutes)
            changes: Mapping[Timeframe, BarChanges] = {}
            if resample:
                changes = self._resample(s, instrument, tf, [*minutes, *reflagged], prev_last, now)
            rechecked: tuple[PeerUpdate, ...] = ()
            if is_base:
                rechecked = self._recheck_dependents(s, minutes, dependents, resample, now, by_key)
        return IngestResult(
            instrument.key,
            stored,
            rejects,
            spikes,
            max(minutes) + DURATION[tf],
            changes,
            rechecked,
            reflagged,
        )

    def _dependents(
        self, instrument: Instrument, by_key: Mapping[str, Instrument]
    ) -> list[Instrument]:
        return [
            by_key[key]
            for key, peers in self._settings.spike_peers.items()
            if instrument.key in peers and key in by_key
        ]

    def _flag(
        self,
        s: CandleSession,
        inst: Instrument,
        bars: pl.DataFrame,
        by_key: Mapping[str, Instrument],
    ) -> pl.DataFrame:
        peer_keys = self._settings.spike_peers.get(inst.key)
        if not peer_keys:
            return bars.with_columns(pl.lit(False).alias("is_spike"))
        peers: list[Instrument] = []
        for key in peer_keys:
            if key in by_key:
                peers.append(by_key[key])
            elif key not in self._warned:
                self._warned.add(key)
                log.warning("Unknown spike peer %s for %s: skipped", key, inst.key)
        first, last = bars["ts_open"].min(), bars["ts_open"].max()
        if not isinstance(first, datetime) or not isinstance(last, datetime):
            return bars
        peer_frames = [s.read_range(p.id, Timeframe.M1, first, last + _MINUTE) for p in peers]
        ratio = self._settings.spike_confirm_ratio
        # Without a bar its peers contradict nothing can be flagged, whatever the ATR is.
        history = (
            s.read_tail(inst.id, Timeframe.M1, first, SPIKE_HISTORY_BARS)
            if any(contradicted(bars, peer_frames, ratio))
            else None
        )
        return flag_spikes(
            bars,
            peers=peer_frames,
            history=history,
            atr_multiple=self._settings.spike_atr_multiple,
            confirm_ratio=ratio,
        )

    def _recheck_dependents(
        self,
        s: CandleSession,
        minutes: Sequence[datetime],
        dependents: Sequence[Instrument],
        resample_bars: bool,
        now: datetime,
        by_key: Mapping[str, Instrument],
    ) -> tuple[PeerUpdate, ...]:
        """Recompute the dependents' spike flags over the minutes just ingested, so the result
        does not depend on which venue's bar arrived first. Only a flip reads further forward (a
        flipped flag changes the ATR of the bars after it), so a chunk that flips nothing touches
        only its own minutes."""
        updates: list[PeerUpdate] = []
        first, last = min(minutes), max(minutes)
        for d in dependents:
            base = s.read_range(d.id, Timeframe.M1, first, last + _MINUTE)
            if base.is_empty():
                continue
            prior = dict(base.select("ts_open", "is_spike").iter_rows())
            flagged, flips = self._reflag(s, d, base, prior, frozenset(), None, by_key)
            if not flips:
                continue
            changed = flagged.filter(pl.col("ts_open").is_in(flips))
            s.upsert(d.id, Timeframe.M1, changed)
            changes: Mapping[Timeframe, BarChanges] = {}
            if resample_bars:
                prev_last = s.latest_ts(d.id, Timeframe.M1)
                changes = self._resample(s, d, Timeframe.M1, flips, prev_last, now)
            updates.append(PeerUpdate(d.key, tuple(flips), changes))
        return tuple(updates)

    def _flags_late_bars(
        self, inst: Instrument, bars: pl.DataFrame, prev_last: datetime | None
    ) -> bool:
        """True when `bars` start before the newest stored bar of an instrument that has peers:
        the stored later bars were judged without them."""
        if prev_last is None or not self._settings.spike_peers.get(inst.key):
            return False
        first = bars["ts_open"].min()
        return isinstance(first, datetime) and first < prev_last

    def _flag_late(
        self,
        s: CandleSession,
        inst: Instrument,
        bars: pl.DataFrame,
        by_key: Mapping[str, Instrument],
    ) -> tuple[pl.DataFrame, pl.DataFrame]:
        """Flag late `bars` together with the stored bars after them. Returns the new bars with
        their flags and the stored bars whose flag flipped (the new bars win over stored rows for
        the same minute)."""
        new_ts = frozenset(_datetimes(bars["ts_open"]))
        first, last = min(new_ts), max(new_ts)
        stored = s.read_range(inst.id, Timeframe.M1, first, last + _MINUTE)
        prior = dict(stored.select("ts_open", "is_spike").iter_rows())
        kept = stored.filter(~pl.col("ts_open").is_in(list(new_ts)))
        base = conform(pl.concat([kept, bars.select(CANDLE_COLUMNS)]))
        flagged, flips = self._reflag(s, inst, base, prior, new_ts, last, by_key)
        return (
            flagged.filter(pl.col("ts_open").is_in(list(new_ts))),
            flagged.filter(pl.col("ts_open").is_in(flips)),
        )

    def _reflag(
        self,
        s: CandleSession,
        inst: Instrument,
        base: pl.DataFrame,
        prior: Mapping[datetime, bool],
        new_ts: frozenset[datetime],
        floor: datetime | None,
        by_key: Mapping[str, Instrument],
    ) -> tuple[pl.DataFrame, list[datetime]]:
        """Re-flag `base`, then keep reading stored bars forward while flags flip: a flipped flag
        changes the ATR of the bars after it, until SPIKE_HISTORY_BARS bars later. `prior` holds
        the stored flags; `floor` (the last new minute) also needs that many bars after it.
        Returns the flagged frame and the stored minutes whose flag flipped."""
        known = dict(prior)
        cur = base
        while True:
            flagged = self._flag(s, inst, cur, by_key)
            flips = [
                ts
                for ts, flag in flagged.select("ts_open", "is_spike").iter_rows()
                if ts in known and ts not in new_ts and known[ts] != flag
            ]
            anchors = [*flips, *([floor] if floor is not None else [])]
            if not anchors:
                return flagged, flips
            after = flagged.filter(pl.col("ts_open") > max(anchors)).height
            if after >= SPIKE_HISTORY_BARS:
                return flagged, flips
            end = cur["ts_open"].max()
            if not isinstance(end, datetime):
                return flagged, flips
            more = s.read_head(inst.id, Timeframe.M1, end + _MINUTE, SPIKE_HISTORY_BARS - after)
            if more.is_empty():
                return flagged, flips
            known.update(more.select("ts_open", "is_spike").iter_rows())
            cur = pl.concat([cur, more])

    def _resample(
        self,
        s: CandleSession,
        inst: Instrument,
        base: Timeframe,
        touched: Sequence[datetime],
        prev_last: datetime | None,
        now: datetime,
    ) -> dict[Timeframe, BarChanges]:
        """Rebuild the higher bars containing the touched base bars and classify them."""
        new_last = s.latest_ts(inst.id, base)
        if new_last is None:
            return {}
        cutoff = (
            now - timedelta(days=self._settings.one_minute_days_in_postgres)
            if base is Timeframe.M1
            else None
        )
        touched_buckets: dict[Timeframe, set[datetime]] = {}
        for tf in higher_timeframes(base):
            starts = {bucket_start(ts, tf) for ts in touched}
            if cutoff is not None:
                skipped = {b for b in starts if b < cutoff}
                if skipped:
                    log.info(
                        "Not rebuilding %d %s bars of %s older than the 1m retention",
                        len(skipped),
                        tf.value,
                        inst.key,
                    )
                starts -= skipped
            # The database builds the bars, so a poll reads one row per bar, not the week's minutes.
            for lo, hi in _bucket_runs(sorted(starts), tf):
                s.replace_range(inst.id, tf, lo, hi, s.resampled(inst.id, base, tf, lo, hi))
            touched_buckets[tf] = starts
        return {
            tf: classify_buckets(tf, sorted(starts), prev_last, new_last, base)
            for tf, starts in touched_buckets.items()
        }

    # Backfill ----------------------------------------------------------------------------------

    def rebuild(
        self,
        instrument: Instrument,
        start: datetime,
        end: datetime,
        *,
        tf: Timeframe = Timeframe.M1,
    ) -> int:
        """Rebuild every higher bar of [start, end) from the stored `tf` bars, one week per
        transaction; returns the number of weeks visited. A week without base bars is left as it
        is (its higher bars may outlive archived 1m bars). For backfills
        (`ingest(..., resample=False)`), and only for ranges whose 1m bars are all in Postgres.
        A partly archived week (its 1m bars are gone at the start or at the end) keeps the
        higher bars that the remaining base bars do not cover completely.
        Dispatches nothing."""
        week = bucket_start(start, Timeframe.W1)
        weeks = 0
        while week < end:
            week_end = week + DURATION[Timeframe.W1]
            with self._store.session() as s:
                s.lock_instruments([instrument.id])
                # One row each: a week's higher bars are built by the database, as on ingest.
                bounds = s.bar_bounds(instrument.id, tf, week, week_end)
                if bounds is None:
                    # Never empty the higher bars of a week whose base bars are gone (archived).
                    log.warning(
                        "Not rebuilding %s higher bars for the week of %s: no %s bars stored",
                        instrument.key,
                        week.date(),
                        tf.value,
                    )
                    weeks += 1
                    week = week_end
                    continue
                first, last = bounds
                lowest = higher_timeframes(tf)[0]
                # Partly archived: a stored higher bar lies wholly before the first base bar's
                # bucket, or wholly after the last base bar's bucket (the later 1m bars are gone).
                # A new listing, or minutes missing at either end, leave no such bar.
                archived_before = (
                    s.bar_bounds(instrument.id, lowest, week, bucket_start(first, lowest))
                    is not None
                )
                archived_after = (
                    s.bar_bounds(instrument.id, lowest, bucket_end(last, lowest), week_end)
                    is not None
                )
                covered_end = last + DURATION[tf]
                for higher in higher_timeframes(tf):
                    lo, hi = week, week_end
                    if archived_before:
                        # The earlier bars exist only as higher bars. Replace the buckets that
                        # start at or after the first base bar; a bucket that straddles it (the
                        # week's 1w bar) is left as it is.
                        lo = bucket_start(first, higher)
                        if lo < first:
                            lo += DURATION[higher]
                    if archived_after:
                        # Likewise at the end: only buckets that base bars cover completely.
                        hi = bucket_start(covered_end, higher)
                    if lo >= hi:
                        continue
                    part = s.resampled(instrument.id, tf, higher, lo, hi)
                    s.replace_range(instrument.id, higher, lo, hi, part)
                # Each query above saw its own snapshot. The lock keeps the service's writers out,
                # not a delete by hand: then roll the week back, not replace bars from what is left.
                if s.bar_bounds(instrument.id, tf, week, week_end) != bounds:
                    raise RuntimeError(
                        f"{instrument.key}: the {tf.value} bars of the week of {week.date()} "
                        "changed while it was rebuilt; nothing of that week was written"
                    )
            weeks += 1
            week = week_end
        return weeks

    # Holes -------------------------------------------------------------------------------------

    def repair_holes(
        self,
        instrument: Instrument,
        start: datetime,
        end: datetime,
        refetch: Refetch | None,
        *,
        hours: TradingHours | None = None,
        now: datetime | None = None,
        keep_going: bool = False,
        start_after: datetime | None = None,
    ) -> RepairResult:
        """Re-fetch the missing minutes of [start, end) once; returns the holes that remain and
        the ingests of the re-fetched bars (their changes must reach the pipeline).

        Only liquid instruments with known trading hours are checked, and only between the first
        and the newest stored bar: a feed that stopped is a stale-feed matter. A minute is
        re-fetched at most once, ever: those the re-fetch could not fill are recorded.

        `start` and `end` are cut down to whole minutes. The worker passes the wall clock, and a
        grid that starts at 11:00:25 matches no stored bar: every minute would look missing.

        A failing re-fetch raises, and nothing is recorded. With `keep_going` the other ranges are
        still fetched and recorded, and the errors are returned as `failures`: one range an
        exchange keeps failing on does not block the rest. It gives up after a few failures, as
        the exchange is then probably down.

        Ranges starting after `start_after` are fetched first, then the others, both oldest first:
        ranges that always fail cannot keep the newer ones waiting."""
        if instrument.key not in self._settings.hole_check_instruments:
            return RepairResult([])
        hours = hours or trading_hours_for(instrument)
        if hours is None:
            return RepairResult([])
        now = now or datetime.now(UTC)
        start, end = bucket_start(start, Timeframe.M1), bucket_start(end, Timeframe.M1)
        with self._store.session() as s:
            first = s.first_ts(instrument.id, Timeframe.M1)
            latest = s.latest_ts(instrument.id, Timeframe.M1)
            if first is None or latest is None:
                return RepairResult([])
            span = (max(start, first), min(end, latest + _MINUTE))
            if span[1] <= span[0]:
                return RepairResult([])
            missing = self._missing(s, instrument, span, hours)
            to_fetch = sorted(set(missing) - set(s.recorded_holes(instrument.id, *span)))
        if refetch is None or not to_fetch:
            return RepairResult(self._remaining(instrument, span))
        ingests: list[IngestResult] = []
        fetched_ranges: list[HoleRange] = []
        failures: list[tuple[HoleRange, FeedError]] = []
        gave_up = False
        ranges = to_ranges(to_fetch)
        if start_after is not None:
            ranges.sort(key=lambda r: r.start <= start_after)  # stable: each half stays in order
        for rng in ranges:
            try:
                fetched = refetch(instrument, rng.start, rng.end)
            except FeedError as exc:
                if not keep_going:
                    raise
                failures.append((rng, exc))
                if len(failures) == _MAX_FAILED_RANGES:
                    gave_up = True
                    break
                continue
            fetched_ranges.append(rng)
            if not fetched.is_empty():
                ingests.append(self.ingest(instrument, fetched, now=now))
        with self._store.session() as s:
            still_missing = self._missing(s, instrument, span, hours)
            s.record_holes(
                instrument.id,
                [m for m in still_missing if any(r.start <= m < r.end for r in fetched_ranges)],
            )
        return RepairResult(
            self._remaining(instrument, span),
            tuple(ingests),
            tuple(failures),
            gave_up,
        )

    def _missing(
        self,
        s: CandleSession,
        instrument: Instrument,
        span: tuple[datetime, datetime],
        hours: TradingHours,
    ) -> list[datetime]:
        return [m for m in s.missing_minutes(instrument.id, *span) if hours.is_open(m)]

    def _remaining(
        self, instrument: Instrument, span: tuple[datetime, datetime]
    ) -> list[HoleRange]:
        with self._store.session() as s:
            return to_ranges(s.recorded_holes(instrument.id, *span))
