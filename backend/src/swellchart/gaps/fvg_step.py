"""The pipeline's `fvgs` step (spec: Core loop, gaps and FVGs) and the FVG history runner."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

import polars as pl

from swellchart.data.frame import Instrument
from swellchart.data.step import BarData, _closed_tail, history_series
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.domain import Timeframe
from swellchart.gaps.fill_tracker import FillReport, FillTracker
from swellchart.gaps.fvg import FVG_RESCAN, find_fvgs, fvg_instruments, hide_through
from swellchart.gaps.fvg_store import FvgChanges, FvgScope, FvgStore, Hide
from swellchart.settings import AnalysisSettings

if TYPE_CHECKING:
    from swellchart.pipeline import BarClose

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class FvgResult:
    timeframe: Timeframe
    as_of: datetime
    skipped: str | None = None
    changes: FvgChanges | None = None
    fills: FillReport | None = None


class DetectFvgs:
    """Detects the FVGs of the bar's series that closed in the last 7 days, hides the old ones and,
    on the newest bar, tracks the fills of every gap of the instrument. Only the BTC wave series
    and the BTC plan instrument have FVGs: any other series returns at once, building nothing."""

    name: str = "fvgs"

    def __init__(
        self,
        store: FvgStore | None = None,
        tracker: FillTracker | None = None,
        reader: MarketReader | None = None,
    ) -> None:
        self._store = store
        self._tracker = tracker
        self._reader = reader

    def _parts(self) -> tuple[FvgStore, FillTracker, MarketReader]:
        from swellchart.data.store import PostgresCandleStore
        from swellchart.gaps.fill_store import PostgresFillStore
        from swellchart.gaps.fvg_store import PostgresFvgStore
        from swellchart.gaps.job import StoreMinutes

        reader = self._reader or get_market_reader()
        store = self._store or PostgresFvgStore()
        if self._tracker is None:
            candles = PostgresCandleStore()
            self._tracker = FillTracker(PostgresFillStore(), StoreMinutes(candles), reader)
        return store, self._tracker, reader

    def __call__(self, bar: BarClose) -> FvgResult:
        settings = bar.settings
        tf = bar.timeframe
        if bar.instrument not in fvg_instruments(settings.data):
            return FvgResult(tf, bar.as_of, skipped="not an FVG instrument")
        if tf not in settings.gaps.fvg_timeframes:
            return FvgResult(tf, bar.as_of, skipped="not an FVG timeframe")
        data = bar.results.get("data")
        if not isinstance(data, BarData):
            raise RuntimeError("the fvgs step needs the data step's BarData in results['data']")
        store, tracker, reader = self._parts()
        instrument = data.instrument
        bars = own_bars(reader, data, bar.as_of, settings)
        wm = tracker.watermark(instrument.id)
        newest = wm is None or bar.as_of >= wm
        after = bar.as_of - FVG_RESCAN
        desired = [
            f
            for f in find_fvgs(bars, tf, settings.gaps.min_fvg_atr_multiple)
            if after < f.formed_at <= bar.as_of
        ]
        hide = (
            Hide(hide_through(bars, tf, settings.gaps.fvg_max_age_bars.get(tf))) if newest else None
        )
        changes = store.reconcile(instrument, tf, FvgScope(after, bar.as_of), desired, hide)
        fills = None
        if newest:
            try:
                fills = tracker.track(instrument, bar.as_of, emit_events=True)
            except Exception:
                # Fill tracking must not stop the swing step behind it: the next bar close retries.
                log.exception("gap fills for %s failed", instrument.key)
        return FvgResult(tf, bar.as_of, changes=changes, fills=fills)


def own_bars(
    reader: MarketReader, data: BarData, as_of: datetime, settings: AnalysisSettings
) -> pl.DataFrame:
    """The step's bars without the older series the data step splices before them (Bitstamp before
    the Binance daily bars): FVGs and their ATR are the instrument's own, so for such a series the
    instrument's own bars are read (no Bitstamp bar stays at the overlap)."""
    if history_series(data.instrument.key, data.timeframe, settings.data) is None:
        return data.bars
    return _closed_tail(
        reader,
        data.instrument.id,
        data.timeframe,
        as_of,
        settings.data.analysis_lookback_bars,
        end=as_of,
    )


def run_fvg_history(
    store: FvgStore,
    reader: MarketReader,
    instrument: Instrument,
    tf: Timeframe,
    as_of: datetime,
    settings: AnalysisSettings,
    *,
    dry_run: bool,
) -> tuple[int, int, FvgChanges | None]:
    """Detects the FVGs of the instrument's whole stored series on `tf` up to `as_of` and
    reconciles them: (found, hidden, changes). No events."""
    bars = _closed_tail(reader, instrument.id, tf, as_of, None, end=as_of)
    found = find_fvgs(bars, tf, settings.gaps.min_fvg_atr_multiple)
    through = hide_through(bars, tf, settings.gaps.fvg_max_age_bars.get(tf))
    hidden = sum(1 for f in found if through is not None and f.formed_at <= through)
    changes = None
    if not dry_run:
        changes = store.reconcile(instrument, tf, FvgScope(None, as_of), found, Hide(through))
    return len(found), hidden, changes
