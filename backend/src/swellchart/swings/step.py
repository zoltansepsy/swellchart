"""The pipeline's `swings` step: pivots per sensitivity for the bar that just closed (spec: Core
loop; Swing detection › Incremental updates).

Each level resumes from its stored ZigZag state and feeds only the new bars. When bars it already
processed were revised or filled in (the candle data version moved, or the last processed bar
changed), the candle change log says where the oldest change is:
- after the last processed bar: nothing it used changed, and the level goes on incrementally;
- else, if a checkpoint (the level's state after the last bar of a UTC day, kept 30 days) lies
  before it: the level restores the latest such checkpoint and replays the bars after it;
- else (no checkpoint reaches back that far, no state, other settings, a window that does not
  reach the last processed bar): a rebuild from the first bar.
A bucket dispatched again with unchanged data costs nothing.

The step does all its reads on the session's own connection, under the (instrument, timeframe)
lock, so it never waits for a second pool connection while it holds the lock.
"""

from __future__ import annotations

import logging
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import polars as pl

from swellchart.data.frame import Instrument
from swellchart.data.step import BarData, history_series, load_closed_bars
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.data.timeframes import bucket_end, bucket_start
from swellchart.domain import PivotKind, Sensitivity, Timeframe
from swellchart.settings import DataSettings
from swellchart.swings.intrabar import DecidedOrders, MinuteOrder
from swellchart.swings.levels import LevelSpec, level_specs
from swellchart.swings.model import Pivot
from swellchart.swings.store import (
    CHECKPOINT_KEEP,
    BarFingerprint,
    Checkpoint,
    LevelWrite,
    PivotSession,
    PivotStore,
    StoredLevel,
    get_pivot_store,
)
from swellchart.swings.zigzag import (
    BarColumns,
    OrderSource,
    ZigZag,
    ZigZagState,
    provisional_of,
)

if TYPE_CHECKING:
    from swellchart.pipeline import BarClose

log = logging.getLogger(__name__)

_ALL_BARS = 2**31 - 1


@dataclass(frozen=True, slots=True)
class SwingLevel:
    spec: LevelSpec
    # Confirmed by as_of, with ts >= the data window's first bar, oldest first.
    pivots: tuple[Pivot, ...]
    provisional: Pivot | None  # the unconfirmed extreme as of as_of (None while searching)
    # Incremental run: the pivots the bars of this run confirmed; () when rebuilt.
    new_confirmed: tuple[Pivot, ...]
    rebuilt: bool  # recomputed from the start this run: consumers restart


@dataclass(frozen=True, slots=True)
class SwingResult:
    instrument: Instrument
    timeframe: Timeframe
    as_of: datetime
    levels: dict[Sensitivity, SwingLevel]  # coarse, medium, fine; empty for 1m or with no bars

    @property
    def any_new_pivot(self) -> bool:
        """The wave search reruns only when this is true."""
        return any(lv.new_confirmed or lv.rebuilt for lv in self.levels.values())


# (candle reader, instrument, timeframe, orders already decided)
OrderFactory = Callable[[MarketReader, Instrument, Timeframe, DecidedOrders], OrderSource]


def _minute_order(
    reader: MarketReader, instrument: Instrument, tf: Timeframe, decided: DecidedOrders
) -> OrderSource:
    return MinuteOrder(reader, instrument, tf, decided)


def _fingerprint(frame: pl.DataFrame) -> BarFingerprint:
    o, h, low, c, spike = frame.select("o", "h", "l", "c", "is_spike").row(-1)
    return BarFingerprint(o, h, low, c, spike)


class DetectSwings:
    name: str = "swings"

    def __init__(
        self,
        store: PivotStore | None = None,
        reader: MarketReader | None = None,
        order_factory: OrderFactory = _minute_order,
    ) -> None:
        self._store = store
        self._reader = reader
        self._order_factory = order_factory

    def __call__(self, bar: BarClose) -> SwingResult:
        data = bar.results.get("data")
        if not isinstance(data, BarData):
            raise RuntimeError("the swings step needs the data step's bars")
        tf = bar.timeframe
        specs = level_specs(tf, bar.settings)
        window = data.bars
        if not specs or window.is_empty():
            return SwingResult(data.instrument, tf, bar.as_of, {})
        store = self._store or get_pivot_store()
        instrument = data.instrument
        first_window_bar: datetime = window["ts_open"][0]
        last_window_bar: datetime = window["ts_open"][-1]
        done: dict[Sensitivity, _Done] = {}

        with store.session(instrument.id, tf) as session:
            reader = session.reader or self._reader or get_market_reader()
            stored = session.load(instrument.id, tf)
            # Read before the bars: a write in between only makes the next run rebuild.
            version = _versions(reader, instrument, tf, bar.settings.data)
            processed = [
                lv.state.processed_through
                for lv in stored.values()
                if lv.state.processed_through is not None
            ]
            # How far the stored levels got. A dispatch as of an older bar still feeds up to there,
            # so the stored table never moves backwards.
            reach = max([bar.as_of, *(bucket_end(p, tf) for p in processed)])
            decided = DecidedOrders(lambda: session.load_orders(instrument.id, tf))
            order = self._order_factory(reader, instrument, tf, decided)
            full: pl.DataFrame | None = None
            columns: BarColumns | None = None
            split = 0
            resumed: dict[datetime, tuple[pl.DataFrame, BarColumns, int]] = {}
            keep_from = reach - CHECKPOINT_KEEP

            for spec in specs:
                level = stored.get(spec.sensitivity)
                plan = _plan(session, reader, instrument, tf, spec, level, window, version)
                if level is not None and plan.kind == "incremental":
                    through = level.state.processed_through
                    if through is None or last_window_bar <= through:
                        # Nothing new, and nothing the level used has changed.
                        done[spec.sensitivity] = _Done(None, (), False, True, level.state)
                        continue
                    # Read now, after the version: bars written since the data step read its
                    # window are in the stored version and must be in the feed.
                    fresh = load_closed_bars(
                        reader,
                        instrument.key,
                        tf,
                        bar.as_of,
                        bar.settings.data,
                        lookback=None,
                        after=through,
                    ).bars
                    if fresh.is_empty():
                        done[spec.sensitivity] = _Done(None, (), False, True, level.state)
                        continue
                    zz = ZigZag(spec, order, level.state)
                    cols = BarColumns.of(fresh)
                    new: list[Pivot] = []
                    points: list[Checkpoint] = []
                    _feed(tf, zz, cols, 0, len(cols), level.first_bar, keep_from, new, points)
                    session.save(
                        instrument.id,
                        tf,
                        LevelWrite(
                            spec.sensitivity,
                            StoredLevel(
                                spec.key,
                                level.first_bar,
                                zz.state,
                                version.main,
                                _fingerprint(fresh),
                                version.history,
                            ),
                            False,
                            tuple(new),
                            zz.provisional,
                            checkpoints=tuple(points),
                        ),
                    )
                    done[spec.sensitivity] = _Done(
                        zz.provisional, tuple(new), False, False, zz.state
                    )
                    continue
                start = None if plan.checkpoint is None else plan.checkpoint.state.processed_through
                if plan.checkpoint is not None:
                    if start is None:
                        raise RuntimeError("a checkpoint without a processed bar")
                    if start not in resumed:
                        after = load_closed_bars(
                            reader,
                            instrument.key,
                            tf,
                            reach,
                            bar.settings.data,
                            lookback=None,
                            after=start,
                        ).bars
                        part = BarColumns.of(after)
                        resumed[start] = (after, part, bisect_right(part.ts, last_window_bar))
                    if resumed[start][0].is_empty():
                        # The bars after the checkpoint were removed: nothing to replay.
                        plan = _Plan("rebuild", "no bar after the checkpoint")
                if plan.checkpoint is not None and start is not None:
                    point = plan.checkpoint
                    after, part, cut = resumed[start]
                    log.info(
                        "swings resume %s %s %s from %s: %s",
                        instrument.key,
                        tf.value,
                        spec.sensitivity.value,
                        start,
                        plan.reason,
                    )
                    zz = ZigZag(spec, order, point.state)
                    confirmed: list[Pivot] = []
                    points = []
                    _feed(tf, zz, part, 0, cut, point.first_bar, keep_from, confirmed, points)
                    as_of_provisional = zz.provisional
                    _feed(
                        tf, zz, part, cut, len(part), point.first_bar, keep_from, confirmed, points
                    )
                    session.save(
                        instrument.id,
                        tf,
                        LevelWrite(
                            spec.sensitivity,
                            StoredLevel(
                                spec.key,
                                point.first_bar,
                                zz.state,
                                version.main,
                                _fingerprint(after),
                                version.history,
                            ),
                            False,
                            tuple(confirmed),
                            zz.provisional,
                            resume_from=start,
                            checkpoints=tuple(points),
                        ),
                    )
                    done[spec.sensitivity] = _Done(as_of_provisional, (), True, False, zz.state)
                    continue
                log.info(
                    "swings rebuild %s %s %s: %s",
                    instrument.key,
                    tf.value,
                    spec.sensitivity.value,
                    plan.reason,
                )
                if full is None:
                    full = load_closed_bars(
                        reader, instrument.key, tf, reach, bar.settings.data, lookback=None
                    ).bars
                if columns is None:
                    columns = BarColumns.of(full)
                    split = bisect_right(columns.ts, last_window_bar)
                zz = ZigZag(spec, order)
                first_bar: datetime = full["ts_open"][0]
                confirmed = []
                points = []
                _feed(tf, zz, columns, 0, split, first_bar, keep_from, confirmed, points)
                as_of_provisional = zz.provisional
                _feed(tf, zz, columns, split, len(columns), first_bar, keep_from, confirmed, points)
                session.save(
                    instrument.id,
                    tf,
                    LevelWrite(
                        spec.sensitivity,
                        StoredLevel(
                            spec.key,
                            first_bar,
                            zz.state,
                            version.main,
                            _fingerprint(full),
                            version.history,
                        ),
                        True,
                        tuple(confirmed),
                        zz.provisional,
                        checkpoints=tuple(points),
                    ),
                )
                done[spec.sensitivity] = _Done(as_of_provisional, (), True, False, zz.state)
            session.save_orders(instrument.id, tf, decided.new)

        read = store.read(
            instrument.id,
            tf,
            sensitivities=[s.sensitivity for s in specs],
            start=first_window_bar,
            end=None,
            confirmed_by=bar.as_of,
            limit=window.height + 1,
        )
        # Levels nothing was fed to hold their state as of their own last bar. If that is not
        # this bar's (an older bucket dispatched again), the extreme as of this bar comes from the
        # last pivot confirmed by it and the bars since.
        older = [
            s.sensitivity
            for s in specs
            if done[s.sensitivity].untouched
            and done[s.sensitivity].state.processed_through != last_window_bar
        ]
        latest = (
            store.read(
                instrument.id,
                tf,
                sensitivities=older,
                start=None,
                end=None,
                confirmed_by=bar.as_of,
                limit=1,
            )
            if older
            else {}
        )
        since: pl.DataFrame | None = None
        earliest = min(
            (lv.pivots[-1].ts for lv in latest.values() if lv.pivots), default=first_window_bar
        )
        if earliest < first_window_bar:
            # A level's last pivot lies before the window: its bars since are read once.
            since = (
                (self._reader or get_market_reader())
                .read_candles(instrument.id, tf, start=earliest, end=None, limit=_ALL_BARS)
                .reverse()
                .filter(pl.col("ts_open") <= last_window_bar)
            )
        levels = {}
        for spec in specs:
            result = done[spec.sensitivity]
            pivots = tuple(read[spec.sensitivity].pivots)
            if not result.untouched:
                provisional = result.provisional
            elif spec.sensitivity not in latest:
                provisional = provisional_of(result.state)
            else:
                last_pivots = latest[spec.sensitivity].pivots
                bars = window if since is None else since
                provisional = _provisional_at(bars, tuple(last_pivots))
            levels[spec.sensitivity] = SwingLevel(
                spec, pivots, provisional, result.new, result.rebuilt
            )
        return SwingResult(instrument, tf, bar.as_of, levels)


@dataclass(frozen=True, slots=True)
class _Done:
    provisional: Pivot | None
    new: tuple[Pivot, ...]
    rebuilt: bool
    # Nothing was fed: the level's stored state is as of its own last bar, not necessarily as_of.
    untouched: bool
    state: ZigZagState


@dataclass(frozen=True, slots=True)
class _Versions:
    """The candle data versions of the series the bars are built from: the instrument's own and,
    where one precedes it (Bitstamp before BTC on 1d and 1w), the history series'."""

    main_id: int
    main: int
    history_id: int | None
    history: int


def _versions(
    reader: MarketReader, instrument: Instrument, tf: Timeframe, data: DataSettings
) -> _Versions:
    main = reader.data_version(instrument.id, tf)
    history_id: int | None = None
    history = 0
    key = history_series(instrument.key, tf, data)
    if key is not None:
        by_key = {i.key: i.id for i in reader.instruments()}
        history_id = by_key.get(key)
        if history_id is not None:
            history = reader.data_version(history_id, tf)
    return _Versions(instrument.id, main, history_id, history)


# "Everything changed": a change log that does not reach back to the stored version.
_EVERYTHING = datetime.min.replace(tzinfo=UTC)


def _first_change(
    reader: MarketReader, tf: Timeframe, level: StoredLevel, v: _Versions
) -> datetime | None:
    """The oldest bar changed since the level's stored versions; None when nothing the composed
    series uses changed. The history series is used only up to the instrument's first stored bar
    (`compose_history`), so its later changes do not count."""
    firsts: list[datetime] = []
    for series, stored_version, now in (
        (v.main_id, level.data_version, v.main),
        (v.history_id, level.history_version, v.history),
    ):
        if series is None or stored_version == now:
            continue
        changes = reader.changes_since(series, tf, stored_version)
        if not changes:
            # What changed is unknown, in either series: it may be a bar that is used.
            return _EVERYTHING
        if series == v.history_id:
            # Each entry is a bump's oldest bar: one past the bound changed nothing used.
            used_to = reader.first_ts(v.main_id, tf)
            if used_to is not None:
                changes = [ts for ts in changes if ts <= used_to]
        firsts.extend(changes)
    return min(firsts) if firsts else None


@dataclass(frozen=True, slots=True)
class _Plan:
    kind: str  # incremental | resume | rebuild
    reason: str = ""
    checkpoint: Checkpoint | None = None


def _plan(
    session: PivotSession,
    reader: MarketReader,
    instrument: Instrument,
    tf: Timeframe,
    spec: LevelSpec,
    level: StoredLevel | None,
    window: pl.DataFrame,
    v: _Versions,
) -> _Plan:
    """How to bring the level up to date: feed the new bars, replay from a checkpoint, or start
    over."""
    if level is None or level.state.processed_through is None:
        return _Plan("rebuild", "new")
    if level.key != spec.key:
        return _Plan("rebuild", "settings")
    through = level.state.processed_through
    first_w, last_w = window["ts_open"][0], window["ts_open"][-1]
    if last_w > through and first_w > through:
        return _Plan("rebuild", "gap")  # the window does not reach the processed bars
    changed = _first_change(reader, tf, level, v)  # bars it used were revised or filled in
    reason = "data"
    if first_w <= through <= last_w:
        # The newest stored bar is rewritten while it forms, which a version bump does not count.
        tail = window.filter(pl.col("ts_open") == through)
        if tail.is_empty() or _fingerprint(tail) != level.tail:
            changed = through if changed is None else min(changed, through)
    if changed is None or changed > through:
        return _Plan("incremental")
    point = session.checkpoint(
        instrument.id,
        tf,
        spec.sensitivity,
        before=changed,
        at_most=last_w,
    )
    if point is None:
        return _Plan("rebuild", f"{reason}, no checkpoint before {changed:%Y-%m-%d %H:%M}")
    return _Plan("resume", f"{reason} changed from {changed:%Y-%m-%d %H:%M}", point)


def _feed(
    tf: Timeframe,
    zz: ZigZag,
    cols: BarColumns,
    start: int,
    stop: int,
    first_bar: datetime,
    keep_from: datetime,
    confirmed: list[Pivot],
    points: list[Checkpoint],
) -> None:
    """Feed cols[start:stop]. In the last 30 days (from `keep_from`) the state after the last bar
    of each UTC day is kept as a checkpoint: the feed stops at every day boundary to take it."""
    i = start
    if i < stop:
        # Everything before the checkpointed days goes in one call.
        j = bisect_left(cols.ts, keep_from, i, stop)
        if j > i:
            confirmed.extend(zz.feed(cols.slice(i, j)))
            i = j
    while i < stop:
        day = cols.ts[i].toordinal()
        j = i + 1
        while j < stop and cols.ts[j].toordinal() == day:
            j += 1
        through = zz.state.processed_through
        # Never between two bars of one bucket (a roll week has two segments in one): a restore
        # would split the bucket, and the replay's bar-by-bar feed would differ from a cold one.
        if (
            through is not None
            and through.toordinal() != day
            and through >= keep_from
            and bucket_start(cols.ts[i], tf) != bucket_start(through, tf)
        ):
            points.append(Checkpoint(first_bar, zz.state))
        confirmed.extend(zz.feed(cols.slice(i, j)))
        i = j


def _provisional_at(window: pl.DataFrame, pivots: tuple[Pivot, ...]) -> Pivot | None:
    """The unconfirmed extreme as of the window's last bar, from the last pivot confirmed by
    then: the highest high (after a low) or the lowest low (after a high) since that pivot, the
    first bar to reach it."""
    if not pivots:
        return None
    last = pivots[-1]
    after = window.filter(~pl.col("is_spike") & (pl.col("ts_open") > last.ts))
    if after.is_empty():
        return None
    want_high = last.kind is PivotKind.LOW
    values = after["h" if want_high else "l"].to_list()
    stamps = after["ts_open"].to_list()
    best = 0
    for i, v in enumerate(values):
        if (v > values[best]) if want_high else (v < values[best]):
            best = i
    return Pivot(stamps[best], values[best], PivotKind.HIGH if want_high else PivotKind.LOW, None)
