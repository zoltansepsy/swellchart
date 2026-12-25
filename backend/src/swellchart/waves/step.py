"""The pipeline's `waves` step: the stored counts of one instrument and timeframe, kept up to date
for the bar that just closed (spec: Core loop; Elliott Wave engine › Search, Lifecycle).

On every closed bar the step checks the stored counts against the new bars (invalidation, target
zones, soft levels). It searches again only when a pivot was confirmed at any level, the search
must restart, or one of those checks fires; otherwise nothing is written. A restart walks the
anchors again: when there is no state, the engine version, the settings, the anchors or the pivots
the beams were built from changed, and at the first run of each UTC day.

All reads and writes go through the store's session (one connection, one transaction, the
(instrument, timeframe) lock held): a second pool connection under the lock could deadlock a
small pool, and a failed run leaves nothing half-written.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

import polars as pl

import swellchart
from swellchart.data.step import BarData
from swellchart.data.timeframes import DURATION
from swellchart.domain import Sensitivity, Timeframe
from swellchart.settings import AnalysisSettings, WaveSettings
from swellchart.swings.model import Pivot
from swellchart.swings.step import SwingResult
from swellchart.waves.context import build_context
from swellchart.waves.lifecycle import RECENT_BARS, EventRow, reconcile, rerun_reasons
from swellchart.waves.nest_store import NestReader, nest_reader_for
from swellchart.waves.search import (
    PROPOSERS,
    SearchInput,
    history_hash,
    run_search,
    select_anchors,
)
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.store import ScenarioStore, WaveState, get_scenario_store

if TYPE_CHECKING:
    from swellchart.pipeline import BarClose

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class WaveResult:
    instrument: str
    timeframe: Timeframe
    as_of: datetime
    ran: Literal["skipped", "tracked", "searched"]
    reason: str  # why skipped, or why the search ran ("new pivot", "daily restart", ...)
    restarted: bool
    timed_out: bool
    scenarios: tuple[Snapshot, ...]  # the stored set after this run, rank order
    events: tuple[EventRow, ...]  # lifecycle changes written this run


# Settings added after hashes were stored: left out while off, so nothing restarts or goes stale.
# The off value stays, whatever the default becomes.
_OFF: dict[str, object] = {"move_on_retrace": 0.0, "time_windows": False}


def wave_content(waves: WaveSettings) -> dict[str, Any]:
    """The wave settings as they are hashed and compared."""
    data = waves.model_dump(mode="json")
    return {k: v for k, v in data.items() if k not in _OFF or v != _OFF[k]}


def settings_hash(settings: AnalysisSettings) -> str:
    """What a search depends on: the wave and swing settings and the window length."""
    content = {
        "waves": wave_content(settings.waves),
        "swings": settings.swings.model_dump(mode="json"),
        "lookback": settings.data.analysis_lookback_bars,
    }
    text = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _skipped(bar: BarClose, reason: str) -> WaveResult:
    return WaveResult(
        bar.instrument, bar.timeframe, bar.as_of, "skipped", reason, False, False, (), ()
    )


class SearchWaves:
    name: str = "waves"

    def __init__(
        self,
        store: ScenarioStore | None = None,
        clock: Callable[[], float] = time.monotonic,
        nest: NestReader | None = None,
    ) -> None:
        self._store = store
        self._clock = clock
        self._nest = nest

    def __call__(self, bar: BarClose) -> WaveResult:
        data = bar.results.get("data")
        swings = bar.results.get("swings")
        if not isinstance(data, BarData) or not isinstance(swings, SwingResult):
            raise RuntimeError("the waves step needs the data and swings steps' results")
        settings = bar.settings
        waves = settings.waves
        tf, as_of = bar.timeframe, bar.as_of
        if bar.instrument not in waves.instruments:
            return _skipped(bar, "not a wave instrument")
        if not swings.levels:
            return _skipped(bar, "no swing levels")
        store = self._store or get_scenario_store()
        instrument = data.instrument
        # What the other timeframes and the open gaps say, read before the locked session: the
        # reader takes its own pooled connections one at a time and returns them, so none is ever
        # taken under the lock.
        nest = self._nest or nest_reader_for(store)
        context = build_context(
            nest.load(instrument, tf, as_of, settings), instrument, tf, as_of, data.bars, settings
        )
        with store.session(instrument.id, tf) as s:
            state = s.load_state(instrument.id, tf)
            if state is not None and as_of < state.as_of:
                log.info(
                    "waves %s %s: skipped as of %s, already at %s",
                    bar.instrument,
                    tf.value,
                    as_of,
                    state.as_of,
                )
                return _skipped(bar, "older as_of")
            inp = SearchInput.of(swings, data, as_of)
            anchors = select_anchors(inp.levels, waves.max_anchors_per_timeframe)
            shash = settings_hash(settings)
            current, heads = s.current(instrument.id, tf, instrument.key)
            restart = _restart_reason(state, inp, anchors, shash, as_of)
            newest = {
                sens: (lv.pivots[-1].ts if lv.pivots else None) for sens, lv in inp.levels.items()
            }
            new_pivot = state is None or _newer(newest, state.last_pivot)
            reasons = rerun_reasons(
                current,
                _bars_since(data.bars, tf, state.as_of if state is not None else None),
                waves.invalidation_trigger,
            )
            nest_changed = state is not None and state.nest_fingerprint != context.fingerprint
            if restart is None and not new_pivot and not reasons and not nest_changed:
                if state is not None and as_of > state.as_of:
                    s.touch_state(instrument.id, tf, as_of)
                return WaveResult(
                    bar.instrument,
                    tf,
                    as_of,
                    "tracked",
                    "no change",
                    False,
                    False,
                    tuple(current),
                    (),
                )
            reason = restart or (
                "new pivot" if new_pivot else reasons[0] if reasons else "nesting changed"
            )
            started = self._clock()
            output = run_search(
                inp,
                waves,
                None if restart is not None or state is None else state.levels,
                anchors,
                clock=self._clock,
                deadline=started + waves.search_budget_seconds,
                rescore=context.rescore_within,
            )
            walked = self._clock() - started
            gone, gone_heads = s.departed(instrument.id, tf, as_of - RECENT_BARS * DURATION[tf])
            result = reconcile(
                current,
                {**gone_heads, **heads},
                output,
                data.bars,
                instrument=instrument,
                timeframe=tf,
                as_of=as_of,
                settings=waves,
                engine_version=swellchart.ENGINE_VERSION,
                settings_hash=shash,
                next_id=lambda: s.next_id(instrument.key, tf),
                departed=gone,
            )
            s.write(instrument.id, tf, result.write)
            s.save_state(
                instrument.id,
                tf,
                WaveState(
                    as_of,
                    swellchart.ENGINE_VERSION,
                    shash,
                    as_of.date() if restart is not None or state is None else state.restarted_on,
                    output.timed_out,
                    dict(newest),
                    output.levels,
                    context.fingerprint,
                ),
            )
        log.info(
            "waves %s %s as of %s: %s%s in %.2fs, %d stored, %d snapshots, %d events",
            bar.instrument,
            tf.value,
            as_of,
            "restarted, " if restart is not None else "",
            reason,
            walked,
            len(result.current),
            len(result.write.snapshots),
            len(result.write.events),
        )
        return WaveResult(
            bar.instrument,
            tf,
            as_of,
            "searched",
            reason,
            restart is not None,
            output.timed_out,
            result.current,
            result.write.events,
        )


def _bars_since(bars: pl.DataFrame, tf: Timeframe, since: datetime | None) -> pl.DataFrame:
    """The bars that closed after `since` (all of them when there is none)."""
    if since is None:
        return bars
    return bars.filter(pl.col("ts_open") + DURATION[tf] > since)


def _newer(
    newest: Mapping[Sensitivity, datetime | None], last: Mapping[Sensitivity, datetime | None]
) -> bool:
    """A pivot was confirmed at some level since the last run."""
    for sens, ts in newest.items():
        before = last.get(sens)
        if ts is not None and (before is None or ts > before):
            return True
    return False


def _restart_reason(
    state: WaveState | None,
    inp: SearchInput,
    anchors: Mapping[Sensitivity, tuple[Pivot, ...]],
    shash: str,
    as_of: datetime,
) -> str | None:
    """Why the search must start over from the anchors, or None when it can extend."""
    if state is None:
        return "no state"
    if state.engine_version != swellchart.ENGINE_VERSION:
        return "engine version changed"
    if state.settings_hash != shash:
        return "settings changed"
    if as_of.date() > state.restarted_on:
        return "daily restart"
    for sens, check in PROPOSERS:
        level = inp.levels.get(sens)
        if level is None:
            continue
        stored = state.levels.get(sens)
        mine = tuple(a.ts for a in anchors.get(sens, ()))
        if stored is None or stored.anchors != mine:
            return "anchors changed"
        start = mine[0] if mine else None
        if (
            history_hash(level, inp.levels.get(check), start, stored.frontier)
            != stored.history_hash
        ):
            return "pivots revised"
    return None


__all__ = ["SearchWaves", "WaveResult", "settings_hash", "wave_content"]
