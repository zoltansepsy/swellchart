"""Follows every active road map over the closed 1m bars it has not seen (#105).

Run every minute by the worker, not as a pipeline step: the backtester runs those, and a road map
is personal. Each instrument's bars are read once for all its maps, oldest first, in windows.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import polars as pl

from swellchart.data.store import MarketReader
from swellchart.domain import Timeframe
from swellchart.roadmap.model import Following, MinuteBar
from swellchart.roadmap.store import RoadMapStore

log = logging.getLogger("swellchart.roadmap")

# A window holds at most 2,880 minutes, under the limit: the read keeps the NEWEST rows, so a
# window with more would silently lose its oldest bars.
WINDOW, MAX_WINDOWS, LIMIT = timedelta(days=2), 30, 3000
_MINUTE = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class RoadMapReport:
    followed: int = 0
    advanced: int = 0  # maps given bars
    transitions: int = 0
    failed: int = 0


def minute_bars(newest_first: pl.DataFrame) -> list[MinuteBar]:
    """The closed bars oldest first, spikes left out."""
    real = newest_first.filter(~pl.col("is_spike")).sort("ts_open")
    return [
        MinuteBar(ts_open + _MINUTE, high, low, close)
        for ts_open, high, low, close in real.select("ts_open", "h", "l", "c").iter_rows()
    ]


class RoadMapJob:
    def __init__(self, store: RoadMapStore, candles: MarketReader) -> None:
        self._store = store
        self._candles = candles

    def run(self) -> RoadMapReport:
        by_instrument: dict[int, list[Following]] = defaultdict(list)
        for following in self._store.following():
            by_instrument[following.instrument_id].append(following)
        advanced: set[int] = set()
        failed: set[int] = set()
        transitions = 0
        for instrument_id, maps in by_instrument.items():
            try:
                transitions += self._follow(instrument_id, maps, advanced, failed)
            except Exception:
                log.exception("Could not read the bars of instrument %s", instrument_id)
                failed.update(m.road_map_id for m in maps)
        return RoadMapReport(
            sum(map(len, by_instrument.values())), len(advanced), transitions, len(failed)
        )

    def _follow(
        self,
        instrument_id: int,
        maps: Sequence[Following],
        advanced: set[int],
        failed: set[int],
    ) -> int:
        newest = self._candles.latest_bar(instrument_id, Timeframe.M1)
        if newest is None:
            return 0
        # Never past the newest stored bar: CME bars arrive 8 hours late and must still be read.
        end: datetime = newest.ts_open + _MINUTE
        cursor = min(m.evaluated_through for m in maps)
        transitions = 0
        windows = 0
        while windows < MAX_WINDOWS:
            live = [m for m in maps if m.road_map_id not in failed]
            if not live:
                break
            # Past what only a failed map still needs: its backlog must not use up the windows.
            cursor = max(cursor, min(m.evaluated_through for m in live))
            if cursor >= end:
                break
            stop = min(cursor + WINDOW, end)
            bars = minute_bars(
                self._candles.read_candles(
                    instrument_id, Timeframe.M1, start=cursor, end=stop, limit=LIMIT
                )
            )
            followed = False
            for m in maps:
                # One that failed earlier is left alone: a later window would skip its bars.
                if m.road_map_id in failed or m.evaluated_through >= stop:
                    continue
                try:
                    found = self._store.advance(m.user_id, m.road_map_id, bars, stop)
                except Exception as exc:
                    # The id and the kind of error only: the message can quote the member's row.
                    log.error("Could not follow road map %s: %s", m.road_map_id, type(exc).__name__)
                    failed.add(m.road_map_id)
                    continue
                followed = True
                advanced.add(m.road_map_id)
                transitions += len(found)
            cursor = stop
            windows += followed
        return transitions
