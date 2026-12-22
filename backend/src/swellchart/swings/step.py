"""The pipeline's `swings` step: pivots per sensitivity for the bar that just closed (spec: Core
loop; Swing detection › Incremental updates).

Each level resumes from its stored ZigZag state and feeds only the new bars. A level is recomputed
from the start (a rebuild) when its stored state cannot be trusted: no state, other settings, a
window that does not reach the last processed bar, or bars it used were revised or filled in (the
candle data version moved, or the last processed bar changed). A bucket dispatched again with
unchanged data costs nothing.

The step does all its reads on the session's own connection, under the (instrument, timeframe)
lock, so it never waits for a second pool connection while it holds the lock.
"""

from __future__ import annotations

import logging
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

import polars as pl

from swellchart.data.frame import Instrument
from swellchart.data.step import BarData, history_series, load_closed_bars
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.data.timeframes import bucket_end
from swellchart.domain import PivotKind, Sensitivity, Timeframe
from swellchart.settings import DataSettings
from swellchart.swings.intrabar import DecidedOrders, MinuteOrder
from swellchart.swings.levels import LevelSpec, level_specs
from swellchart.swings.model import Pivot
from swellchart.swings.store import (
    BarFingerprint,
    LevelWrite,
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


# (candle reader, instrument, timeframe, orders already decided, end of the range to feed)
OrderFactory = Callable[[MarketReader, Instrument, Timeframe, DecidedOrders, datetime], OrderSource]


def _minute_order(
    reader: MarketReader,
    instrument: Instrument,
    tf: Timeframe,
    decided: DecidedOrders,
    end: datetime,
) -> OrderSource:
    return MinuteOrder(reader, instrument, tf, decided, end)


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
            version = _data_version(reader, instrument, tf, bar.settings.data)
            processed = [
                lv.state.processed_through
                for lv in stored.values()
                if lv.state.processed_through is not None
            ]
            # How far the stored levels got. A dispatch as of an older bar still feeds up to there,
            # so the stored table never moves backwards.
            reach = max([bar.as_of, *(bucket_end(p, tf) for p in processed)])
            decided = DecidedOrders(lambda: session.load_orders(instrument.id, tf))
            order = self._order_factory(reader, instrument, tf, decided, reach)
            full: pl.DataFrame | None = None
            columns: BarColumns | None = None
            split = 0

            for spec in specs:
                level = stored.get(spec.sensitivity)
                reason = _rebuild_reason(spec, level, window, version)
                if level is not None and reason is None:
                    through = level.state.processed_through
                    if through is None or last_window_bar <= through:
                        # Nothing new, and nothing the level used has changed.
                        done[spec.sensitivity] = _Done(None, (), False, True, level.state)
                        continue
                    zz = ZigZag(spec, order, level.state)
                    fresh = window.filter(pl.col("ts_open") > through)
                    new = tuple(zz.feed(fresh))
                    session.save(
                        instrument.id,
                        tf,
                        LevelWrite(
                            spec.sensitivity,
                            StoredLevel(
                                spec.key,
                                level.first_bar,
                                zz.state,
                                version,
                                _fingerprint(fresh),
                            ),
                            False,
                            new,
                            zz.provisional,
                        ),
                    )
                    done[spec.sensitivity] = _Done(zz.provisional, new, False, False, zz.state)
                    continue
                log.info(
                    "swings rebuild %s %s %s: %s",
                    instrument.key,
                    tf.value,
                    spec.sensitivity.value,
                    reason,
                )
                if full is None:
                    full = load_closed_bars(
                        reader, instrument.key, tf, reach, bar.settings.data, lookback=None
                    ).bars
                if columns is None:
                    columns = BarColumns.of(full)
                    split = bisect_right(columns.ts, last_window_bar)
                zz = ZigZag(spec, order)
                confirmed = zz.feed(columns.slice(0, split))
                as_of_provisional = zz.provisional
                confirmed += zz.feed(columns.slice(split, len(columns)))
                session.save(
                    instrument.id,
                    tf,
                    LevelWrite(
                        spec.sensitivity,
                        StoredLevel(
                            spec.key, full["ts_open"][0], zz.state, version, _fingerprint(full)
                        ),
                        True,
                        tuple(confirmed),
                        zz.provisional,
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


def _data_version(
    reader: MarketReader, instrument: Instrument, tf: Timeframe, data: DataSettings
) -> int:
    """The version of every series the bars are built from, summed: each only grows, so the sum
    changes exactly when one of them does."""
    version = reader.data_version(instrument.id, tf)
    history = history_series(instrument.key, tf, data)
    if history is not None:
        by_key = {i.key: i.id for i in reader.instruments()}
        if history in by_key:
            version += reader.data_version(by_key[history], tf)
    return version


def _rebuild_reason(
    spec: LevelSpec, level: StoredLevel | None, window: pl.DataFrame, version: int
) -> str | None:
    """Why the level must be recomputed from the start; None means update it incrementally."""
    if level is None or level.state.processed_through is None:
        return "new"
    if level.key != spec.key:
        return "settings"
    if level.data_version != version:
        return "data"  # bars it used were revised or filled in
    through = level.state.processed_through
    first, last = window["ts_open"][0], window["ts_open"][-1]
    if last > through and first > through:
        return "gap"  # the window does not reach the processed bars: some may have been missed
    if first <= through <= last:
        # Covers the newest stored bar, which a version bump does not (it is still forming
        # or just closed).
        tail = window.filter(pl.col("ts_open") == through)
        if tail.is_empty() or _fingerprint(tail) != level.tail:
            return "data"
    return None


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
