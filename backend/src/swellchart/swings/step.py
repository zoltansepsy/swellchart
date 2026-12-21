"""The pipeline's `swings` step: pivots per sensitivity for the bar that just closed (spec: Core
loop; Swing detection › Incremental updates).

Each level resumes from its stored ZigZag state and feeds only the new bars. A level is recomputed
from the start (a rebuild) when its stored state cannot be trusted: no state, other settings, the
same bar dispatched again (a revision), a window that does not reach the last processed bar, or
older history that appeared (a backfill).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

import polars as pl

from swellchart.data.frame import Instrument
from swellchart.data.step import BarData, history_series, load_closed_bars
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.domain import Sensitivity, Timeframe
from swellchart.swings.intrabar import MinuteOrder
from swellchart.swings.levels import LevelSpec, level_specs
from swellchart.swings.model import Pivot
from swellchart.swings.store import (
    LevelWrite,
    PivotStore,
    StoredLevel,
    get_pivot_store,
)
from swellchart.swings.zigzag import OrderSource, ZigZag, detect_pivots

if TYPE_CHECKING:
    from swellchart.pipeline import BarClose

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SwingLevel:
    spec: LevelSpec
    # Confirmed by as_of, with ts >= the data window's first bar, oldest first.
    pivots: tuple[Pivot, ...]
    provisional: Pivot | None  # the last, unconfirmed extreme (None while searching)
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


OrderFactory = Callable[[MarketReader, Instrument, Timeframe], OrderSource]


class DetectSwings:
    name: str = "swings"

    def __init__(
        self,
        store: PivotStore | None = None,
        reader: MarketReader | None = None,
        order_factory: OrderFactory = MinuteOrder,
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
        reader = self._reader or get_market_reader()
        store = self._store or get_pivot_store()
        instrument = data.instrument
        order = self._order_factory(reader, instrument, tf)
        first_window_bar: datetime = window["ts_open"][0]
        last_window_bar: datetime = window["ts_open"][-1]
        full: pl.DataFrame | None = None
        older: bool | None = None  # a backfill added bars before a stored first bar (lazy)
        done: dict[Sensitivity, tuple[tuple[Pivot, ...], Pivot | None, bool]] = {}

        with store.session(instrument.id) as session:
            stored = session.load(instrument.id, tf)
            for spec in specs:
                level = stored.get(spec.sensitivity)
                if level is not None and older is None:
                    older = _has_older_bars(reader, bar, instrument, level.first_bar)
                reason = _rebuild_reason(
                    spec, level, first_window_bar, last_window_bar, bool(older)
                )
                if reason is None and level is not None:
                    through = level.state.processed_through
                    zz = ZigZag(spec, order, level.state)
                    new = zz.feed(window.filter(pl.col("ts_open") > through))
                    write = LevelWrite(
                        spec.sensitivity,
                        StoredLevel(spec.key, level.first_bar, zz.state),
                        False,
                        tuple(new),
                        zz.provisional,
                    )
                    done[spec.sensitivity] = (tuple(new), zz.provisional, False)
                else:
                    log.info(
                        "swings rebuild %s %s %s: %s",
                        instrument.key,
                        tf.value,
                        spec.sensitivity.value,
                        reason,
                    )
                    if full is None:
                        full = load_closed_bars(
                            reader, instrument.key, tf, bar.as_of, bar.settings.data, lookback=None
                        ).bars
                    run = detect_pivots(full, spec, order)
                    write = LevelWrite(
                        spec.sensitivity,
                        StoredLevel(spec.key, full["ts_open"][0], run.state),
                        True,
                        run.pivots,
                        run.provisional,
                    )
                    done[spec.sensitivity] = ((), run.provisional, True)
                session.save(instrument.id, tf, write)

        read = store.read(
            instrument.id,
            tf,
            sensitivities=[s.sensitivity for s in specs],
            start=first_window_bar,
            end=None,
            confirmed_by=bar.as_of,
            limit=window.height + 1,
        )
        levels = {}
        for spec in specs:
            fresh, provisional, rebuilt = done[spec.sensitivity]
            levels[spec.sensitivity] = SwingLevel(
                spec, tuple(read[spec.sensitivity].pivots), provisional, fresh, rebuilt
            )
        return SwingResult(instrument, tf, bar.as_of, levels)


def _rebuild_reason(
    spec: LevelSpec,
    level: StoredLevel | None,
    first_window_bar: datetime,
    last_window_bar: datetime,
    older_bars: bool,
) -> str | None:
    """Why the level must be recomputed from the start; None means update it incrementally."""
    if level is None or level.state.processed_through is None:
        return "new"
    if level.key != spec.key:
        return "settings"
    if last_window_bar <= level.state.processed_through:
        return "revision"  # the same or an older bucket was dispatched again
    if first_window_bar > level.state.processed_through:
        return "gap"  # the window does not reach the processed bars: some may have been missed
    if older_bars:
        return "history"  # a backfill added bars before the first one processed
    return None


def _has_older_bars(
    reader: MarketReader, bar: BarClose, instrument: Instrument, first_bar: datetime
) -> bool:
    ids = [instrument.id]
    history = history_series(instrument.key, bar.timeframe, bar.settings.data)
    if history is not None:
        by_key = {i.key: i.id for i in reader.instruments()}
        if history in by_key:
            ids.append(by_key[history])
    return any(
        not reader.read_candles(i, bar.timeframe, start=None, end=first_bar, limit=1).is_empty()
        for i in ids
    )
