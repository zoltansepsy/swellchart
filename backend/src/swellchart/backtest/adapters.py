"""What the pipeline's steps get in a replay instead of the live stores and readers: in-memory
stores that forget what the steps can no longer ask for, and readers that answer as of the bar
being analysed."""

from __future__ import annotations

import copy
import dataclasses
import heapq
from bisect import bisect_right
from collections.abc import Callable, Collection, Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from swellchart.backtest.market import ReplayMarket
from swellchart.data.exchanges import FundingRate, PerpQuote
from swellchart.data.frame import Instrument
from swellchart.data.perps import PerpFacts, StoredQuote
from swellchart.data.timeframes import DURATION
from swellchart.domain import Timeframe
from swellchart.gaps.read_store import GapFilter, GapPage
from swellchart.gaps.seed_match import SeedInputs
from swellchart.gaps.stats import StatsRow
from swellchart.planner.exchange import RiskTier
from swellchart.settings import AnalysisSettings
from swellchart.swings.store import MemoryPivotStore
from swellchart.waves.lifecycle import RECENT_BARS
from swellchart.waves.nest_store import (
    MemoryNestReader,
    NestInputs,
    StateInfo,
    cme_basis,
)
from swellchart.waves.refs import RawGap
from swellchart.waves.store import MemoryScenarioStore


def frozen_clock() -> float:
    """The wave search's clock in a replay: its time budget never binds, so results depend only on
    data and settings, not on the machine's load."""
    return 0.0


class ReplayScenarioStore(MemoryScenarioStore):
    def compact(self, as_of: datetime) -> None:
        """Forget what no step asks for again: heads that left the stored set more than the
        waves step's recognition window ago, older snapshots and the feed rows already read."""
        keep = {
            h.id
            for h in self.heads.values()
            if h.current
            or (h.left_as_of or h.as_of)
            > as_of - (RECENT_BARS + 1) * DURATION[self.series[h.id][1]]
        }
        self.heads = {i: h for i, h in self.heads.items() if i in keep}
        self.series = {i: s for i, s in self.series.items() if i in keep}
        self.snapshots = {
            (h.id, h.as_of): self.snapshots[(h.id, h.as_of)] for h in self.heads.values()
        }
        self.event_rows.clear()
        self.feed.clear()
        self.locks.clear()


class ReplayPivotStore(MemoryPivotStore):
    def prune(self, as_of: datetime, lookback: int) -> None:
        """Drop pivots and bar orders older than the data window the swing step reads from. In a
        replay the data never changes, so no level ever resumes from before it."""
        for (_, tf, _), rows in self.pivots.items():
            cutoff = as_of - (lookback + 2) * DURATION[tf]
            for ts in [ts for ts in rows if ts < cutoff]:
                del rows[ts]
        for (_, tf), orders in self.orders.items():
            cutoff = as_of - (lookback + 2) * DURATION[tf]
            for ts in [ts for ts in orders if ts < cutoff]:
                del orders[ts]
        self.locks.clear()


class GapTimeline:
    """The gaps open at the horizon, kept incrementally: tens of thousands of FVGs over tens of
    thousands of closes. `active` equals the gaps for which `open_at(gap, as_of)` holds."""

    def __init__(self, gaps: Sequence[RawGap]) -> None:
        self._coming = sorted(gaps, key=lambda g: (g.formed_at, g.gap_id))
        self._next = 0
        self._filling: list[tuple[datetime, int]] = []
        self.active: dict[int, RawGap] = {}
        self.as_of: datetime | None = None
        self._sorted: tuple[RawGap, ...] | None = None

    def advance(self, as_of: datetime) -> None:
        if self.as_of is not None and as_of < self.as_of:
            raise ValueError(f"the gap timeline cannot go back from {self.as_of} to {as_of}")
        self.as_of = as_of
        while self._next < len(self._coming) and self._coming[self._next].formed_at <= as_of:
            gap = self._coming[self._next]
            self._next += 1
            self.active[gap.gap_id] = gap
            self._sorted = None
            if gap.filled_at is not None:
                heapq.heappush(self._filling, (gap.filled_at, gap.gap_id))
        while self._filling and self._filling[0][0] <= as_of:
            _, gap_id = heapq.heappop(self._filling)
            del self.active[gap_id]
            self._sorted = None

    def open_gaps(self) -> tuple[RawGap, ...]:
        """`active` by gap id, sorted again only after it changed: it is read at every close,
        by two steps, and can hold thousands of gaps."""
        if self._sorted is None:
            self._sorted = tuple(sorted(self.active.values(), key=lambda g: g.gap_id))
        return self._sorted


class ReplayNestReader:
    def __init__(
        self,
        store: MemoryScenarioStore,
        market: ReplayMarket,
        timeline: GapTimeline,
        cme: Sequence[Instrument],
    ) -> None:
        self._base = MemoryNestReader(store)
        self._market = market
        self._timeline = timeline
        self._cme = tuple(cme)

    def states(self, instrument_id: int) -> dict[Timeframe, StateInfo]:
        return self._base.states(instrument_id)

    def load(
        self, instrument: Instrument, tf: Timeframe, as_of: datetime, settings: AnalysisSettings
    ) -> NestInputs:
        base = self._base.load(instrument, tf, as_of, settings)
        self._timeline.advance(as_of)
        return dataclasses.replace(
            base,
            gaps=self._timeline.open_gaps(),
            cme_ids=tuple(c.id for c in self._cme),
            basis={c.id: cme_basis(self._market, c, instrument, as_of) for c in self._cme},
        )


class ReplayGaps:
    """`GapReader` for the plans step: which gaps are open at the horizon."""

    def __init__(self, timeline: GapTimeline) -> None:
        self._timeline = timeline

    def open_gap_ids(self, ids: Collection[int]) -> set[int]:
        return {i for i in ids if i in self._timeline.active}

    def list_gaps(self, f: GapFilter, *, limit: int, offset: int) -> GapPage:
        raise NotImplementedError("not used in a replay")

    def fill_observations(self, f: GapFilter, now: datetime) -> list[StatsRow]:
        raise NotImplementedError("not used in a replay")

    def stats_version(self) -> tuple[object, ...]:
        raise NotImplementedError("not used in a replay")

    def watermarks(self) -> dict[int, datetime]:
        raise NotImplementedError("not used in a replay")

    def seed_inputs(self, instrument_id: int, start: datetime, end: datetime) -> SeedInputs:
        raise NotImplementedError("not used in a replay")


class ReplayPerps:
    """`PerpReader` from the funding history: the last settled rate stands in for the current
    quote. Risk tiers are the currently stored ones (no tier history is kept)."""

    def __init__(
        self,
        perp_key: str,
        tiers: tuple[RiskTier, ...],
        funding: Sequence[FundingRate],
        interval_hours: float,
        market: ReplayMarket,
    ) -> None:
        self._key = perp_key
        self._tiers = tiers
        self._rates = sorted(funding, key=lambda r: r.ts)
        self._times = [r.ts for r in self._rates]
        self._interval = interval_hours
        self._market = market

    def perp_facts(self, key: str) -> PerpFacts:
        if key != self._key:
            raise KeyError(key)
        horizon = self._market.horizon
        if horizon is None:
            raise RuntimeError("no bar is being replayed")
        i = bisect_right(self._times, horizon)
        rate = self._rates[i - 1] if i else None
        if rate is None or horizon - rate.ts > timedelta(hours=2 * self._interval):
            return PerpFacts(self._tiers, None)  # the planner assumes the baseline rate
        # The planner never reads the mark price.
        quote = PerpQuote(0.0, None, rate.rate, None, self._interval, rate.ts)
        return PerpFacts(self._tiers, StoredQuote(quote, horizon))


class FixedUserSettings:
    """`UserSettingsStore` holding the run's user's snapshot: the replay's isolation guard."""

    def __init__(self, user_id: UUID, overrides: dict[str, Any]) -> None:
        self._user_id = user_id
        self._overrides = copy.deepcopy(overrides)

    def load_overrides(self, user_id: UUID) -> dict[str, Any]:
        if user_id != self._user_id:
            raise PermissionError("a backtest run reads only its own user's settings")
        return copy.deepcopy(self._overrides)

    def change_overrides(
        self, user_id: UUID, change: Callable[[dict[str, Any]], dict[str, Any]]
    ) -> None:
        raise PermissionError("a backtest run never writes settings")
