"""What the waves step reads from the other timeframes and the gap table before it opens its
locked session (spec: Degrees and timeframes; Gap module › Links to the wave engine).

`NestReader.load` runs its reads one at a time, each on its own pooled connection that is released
before the next; it is called before `ScenarioStore.session`, so no connection is ever taken
under the (instrument, timeframe) lock. Every input is limited to what was known at `as_of`.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from swellchart.data.frame import Instrument
from swellchart.data.store import MarketReader, PostgresCandleStore
from swellchart.data.timeframes import ORDER
from swellchart.db import exact_connection, get_pool
from swellchart.domain import GapKind, GapTier, InstrumentKind, Timeframe
from swellchart.gaps.ledger import current_basis, latest_price
from swellchart.gaps.session_gaps import BASIS_LOOKBACK, spot_key_for
from swellchart.settings import AnalysisSettings
from swellchart.waves.nesting import CHILD_TIMEFRAME
from swellchart.waves.refs import RawGap
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.store import (
    MemoryScenarioStore,
    PostgresScenarioStore,
    ScenarioStore,
)

log = logging.getLogger(__name__)

BASIS_MAX_AGE = timedelta(days=7)
_MIN = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class StateInfo:
    as_of: datetime
    timed_out: bool


@dataclass(frozen=True, slots=True)
class NestInputs:
    states: dict[Timeframe, StateInfo] = field(default_factory=dict)  # every timeframe with a state
    sets: dict[Timeframe, tuple[Snapshot, ...]] = field(default_factory=dict)  # usable ones
    skipped: tuple[Timeframe, ...] = ()  # newer than as_of: not used
    gaps: tuple[RawGap, ...] = ()  # open at as_of: CME primary and the instrument's FVGs
    cme_ids: tuple[int, ...] = ()  # CME instruments whose spot series is this instrument
    basis: dict[int, float | None] = field(default_factory=dict)  # per CME instrument id


class NestReader(Protocol):
    def load(
        self, instrument: Instrument, tf: Timeframe, as_of: datetime, settings: AnalysisSettings
    ) -> NestInputs: ...

    def states(self, instrument_id: int) -> dict[Timeframe, StateInfo]: ...


def open_at(gap: RawGap, as_of: datetime) -> bool:
    """Formed by `as_of` and not filled by then (a fill after `as_of` is not known yet)."""
    return gap.formed_at <= as_of and (gap.filled_at is None or gap.filled_at > as_of)


def wanted_timeframes(tf: Timeframe, settings: AnalysisSettings) -> list[Timeframe]:
    """The analysed timeframes whose counts matter here: the parent, the child, and every higher
    timeframe (their targets are confluence). Highest first."""
    analysed = set(settings.data.timeframes)
    if tf not in analysed:
        return []
    wanted = {t for t in ORDER if t in analysed and ORDER.index(t) > ORDER.index(tf)}
    child = CHILD_TIMEFRAME.get(tf)
    if child is not None and child in analysed:
        wanted.add(child)
    return sorted(wanted, key=ORDER.index, reverse=True)


def split_by_state(
    wanted: Sequence[Timeframe], states: dict[Timeframe, StateInfo], as_of: datetime
) -> tuple[list[Timeframe], list[Timeframe]]:
    """(usable, skipped): a timeframe is used only when its state is at or before `as_of`."""
    usable: list[Timeframe] = []
    skipped: list[Timeframe] = []
    for t in wanted:
        state = states.get(t)
        if state is None:
            continue
        (usable if state.as_of <= as_of else skipped).append(t)
    return usable, skipped


def _group(
    snaps: Sequence[Snapshot], usable: Sequence[Timeframe]
) -> dict[Timeframe, tuple[Snapshot, ...]]:
    out: dict[Timeframe, list[Snapshot]] = {t: [] for t in usable}
    for s in snaps:
        if s.timeframe in out:
            out[s.timeframe].append(s)
    return {t: tuple(sorted(v, key=lambda s: (s.rank or 1 << 30, s.id))) for t, v in out.items()}


class PostgresNestReader:
    def __init__(
        self,
        pool: ConnectionPool | None = None,
        scenarios: ScenarioStore | None = None,
        market: MarketReader | None = None,
    ) -> None:
        self._given = pool
        self._scenarios = scenarios or PostgresScenarioStore(pool)
        self._market = market or PostgresCandleStore(pool)

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def states(self, instrument_id: int) -> dict[Timeframe, StateInfo]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select tf, as_of, timed_out from wave_state where instrument_id = %s",
                [instrument_id],
            ).fetchall()
        return {Timeframe(r[0]): StateInfo(r[1], bool(r[2])) for r in rows}

    def load(
        self, instrument: Instrument, tf: Timeframe, as_of: datetime, settings: AnalysisSettings
    ) -> NestInputs:
        states = self.states(instrument.id)
        usable, skipped = split_by_state(wanted_timeframes(tf, settings), states, as_of)
        for t in skipped:
            log.info(
                "nesting %s %s: %s skipped, its counts are as of %s, after %s",
                instrument.key, tf.value, t.value, states[t].as_of, as_of,
            )  # fmt: skip
        sets = {}
        if usable:
            snaps = self._scenarios.list_current(instrument.id, instrument.key, usable)
            sets = _group(snaps, usable)
        cme = self._cme_instruments(instrument, settings)
        gaps = self._gaps(instrument, as_of, [c.id for c in cme], settings)
        basis = {c.id: self._basis(c, instrument, as_of) for c in cme}
        return NestInputs(states, sets, tuple(skipped), gaps, tuple(c.id for c in cme), basis)

    def _cme_instruments(
        self, instrument: Instrument, settings: AnalysisSettings
    ) -> list[Instrument]:
        return [
            i
            for i in self._market.instruments()
            if i.kind is InstrumentKind.CONTINUOUS and spot_key_for(i, settings) == instrument.key
        ]

    def _gaps(
        self,
        instrument: Instrument,
        as_of: datetime,
        cme_ids: list[int],
        settings: AnalysisSettings,
    ) -> tuple[RawGap, ...]:
        params: dict[str, Any] = {
            "as_of": as_of,
            "cme": cme_ids,
            "wave": instrument.id,
            "fvg_tfs": [t.value for t in settings.gaps.fvg_timeframes],
        }
        with exact_connection(self._pool()) as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "select id, instrument_id, kind, tier, tf, formed_at, filled_at, fill_target, "
                "zone_low, zone_high from gap "
                "where source = 'computed' and formed_at <= %(as_of)s "
                "and ((filled_at is not null and filled_at > %(as_of)s) "
                "     or (filled_at is null and status <> 'filled')) "
                "and ((instrument_id = any(%(cme)s) and kind in ('cme_session', 'maintenance') "
                "      and tier = 'primary') "
                "     or (instrument_id = %(wave)s and kind = 'fvg' and tf = any(%(fvg_tfs)s))) "
                "order by id",
                params,
            )
            rows = cur.fetchall()
        return tuple(
            RawGap(
                r["id"],
                r["instrument_id"],
                GapKind(r["kind"]),
                GapTier(r["tier"]),
                Timeframe(r["tf"]) if r["tf"] is not None else None,
                r["formed_at"],
                r["filled_at"],
                r["fill_target"],
                r["zone_low"],
                r["zone_high"],
            )
            for r in rows
        )

    def _basis(self, cme: Instrument, spot: Instrument, as_of: datetime) -> float | None:
        return cme_basis(self._market, cme, spot, as_of)


def cme_basis(
    market: MarketReader, cme: Instrument, spot: Instrument, as_of: datetime
) -> float | None:
    """CME minus spot at the newest CME minute before `as_of` (within a week), #17's rule."""
    price = latest_price(
        market.read_candles(cme.id, Timeframe.M1, start=as_of - BASIS_MAX_AGE, end=as_of, limit=10)
    )
    if price is None:
        return None
    frame = market.read_candles(
        spot.id,
        Timeframe.M1,
        start=price.at - BASIS_LOOKBACK,
        end=price.at + _MIN,
        limit=10,
    )
    got = current_basis(price, frame, spot.key)
    return got.basis if got is not None else None


class MemoryNestReader:
    """The same as-of rules over a `MemoryScenarioStore`, for tests and the backtester."""

    def __init__(
        self,
        store: MemoryScenarioStore,
        gaps: Sequence[RawGap] = (),
        cme_ids: Sequence[int] = (),
        basis: dict[int, float | None] | None = None,
    ) -> None:
        self._store = store
        self._gaps = tuple(gaps)
        self._cme = tuple(cme_ids)
        self._basis = dict(basis or {})

    def states(self, instrument_id: int) -> dict[Timeframe, StateInfo]:
        return {
            tf: StateInfo(s.as_of, s.timed_out)
            for (iid, tf), s in self._store.states.items()
            if iid == instrument_id
        }

    def load(
        self, instrument: Instrument, tf: Timeframe, as_of: datetime, settings: AnalysisSettings
    ) -> NestInputs:
        states = self.states(instrument.id)
        usable, skipped = split_by_state(wanted_timeframes(tf, settings), states, as_of)
        sets = {}
        if usable:
            sets = _group(self._store.list_current(instrument.id, instrument.key, usable), usable)
        gaps = tuple(sorted((g for g in self._gaps if open_at(g, as_of)), key=lambda g: g.gap_id))
        return NestInputs(states, sets, tuple(skipped), gaps, self._cme, dict(self._basis))


class EmptyNestReader:
    def states(self, instrument_id: int) -> dict[Timeframe, StateInfo]:
        return {}

    def load(
        self, instrument: Instrument, tf: Timeframe, as_of: datetime, settings: AnalysisSettings
    ) -> NestInputs:
        return NestInputs()


def nest_reader_for(store: object) -> NestReader:
    """The reader that sees the same data as `store`."""
    if isinstance(store, MemoryScenarioStore):
        return MemoryNestReader(store)
    if isinstance(store, PostgresScenarioStore):
        return PostgresNestReader(store.pool, store)
    return EmptyNestReader()


def get_nest_reader() -> NestReader:
    return PostgresNestReader()
