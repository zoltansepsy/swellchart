"""A small world for the daily brief tests."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from swellchart.copilot.brief.facts import CountFacts, Lead
from swellchart.copilot.brief.sections import SectionBuilder
from swellchart.copilot.brief.store import MemorySectionStore
from swellchart.data.frame import Instrument
from swellchart.data.health import FeedRow
from swellchart.domain import (
    BriefLeadStatus,
    Degree,
    Direction,
    FeedState,
    Pattern,
    Timeframe,
)
from swellchart.waves.nest_store import StateInfo
from swellchart.waves.snapshot import Snapshot
from tests.data_fakes import BINANCE, CME_BTC, MemoryCandleStore, minute_bars
from tests.nest_fakes import snap

BAR = datetime(2026, 12, 22, 8, 0, tzinfo=UTC)  # a Tuesday
DAY = timedelta(hours=24)
W1, D1, H4, H1, M15 = (
    Timeframe.W1,
    Timeframe.D1,
    Timeframe.H4,
    Timeframe.H1,
    Timeframe.M15,
)
UP = [(0, 90_000), (240, 96_000), (480, 93_000), (720, 99_000)]
DOWN = [(0, 101_000), (240, 96_500), (480, 98_500), (720, 92_000)]
PRICE = 104_250.0


def day_up(sid: str = "btc-1d-000001", **kw: Any) -> Snapshot:
    return snap(sid, D1, Degree.PRIMARY, UP, confidence=0.62, **kw)


def four_down(sid: str = "btc-4h-000001", **kw: Any) -> Snapshot:
    return snap(
        sid,
        H4,
        Degree.INTERMEDIATE,
        DOWN,
        pattern=Pattern.ZIGZAG,
        direction=Direction.DOWN,
        confidence=0.41,
        **kw,
    )


class FakeAsOf:
    """The stored set as it stood at each exact time."""

    def __init__(self, sets: dict[datetime, list[Snapshot]] | None = None) -> None:
        self.sets = sets or {}
        self.calls: list[tuple[int, datetime]] = []

    def list_as_of(
        self, instrument_id: int, instrument: str, tfs: Sequence[Timeframe], as_of: datetime
    ) -> list[Snapshot]:
        self.calls.append((instrument_id, as_of))
        return [
            s
            for s in self.sets.get(as_of, [])
            if s.instrument_id == instrument_id and s.timeframe in tfs
        ]


class FakeWriter:
    def __init__(self, status: BriefLeadStatus = BriefLeadStatus.WRITTEN) -> None:
        self.status = status
        self.calls: list[CountFacts] = []

    def write(self, facts: CountFacts, now: datetime) -> Lead:
        self.calls.append(facts)
        text = "The daily count points up." if self.status is BriefLeadStatus.WRITTEN else None
        return Lead(self.status, text, "claude-opus-5-5", 800, 300)


@dataclass
class BriefWorld:
    market: MemoryCandleStore
    reader: FakeAsOf
    states: dict[tuple[int, Timeframe], datetime] = field(default_factory=dict)
    ended: dict[str, Snapshot] = field(default_factory=dict)
    store: MemorySectionStore = field(default_factory=MemorySectionStore)

    def builder(self, writer: Any = None) -> SectionBuilder:
        return SectionBuilder(
            self.reader,
            self.state_of,
            self.ended.get,
            self.market,
            self.store,
            writer,
        )

    def state_of(self, instrument_id: int) -> dict[Timeframe, StateInfo]:
        return {
            tf: StateInfo(at, False) for (i, tf), at in self.states.items() if i == instrument_id
        }

    def analyse(self, instrument: Instrument, at: datetime = BAR) -> None:
        for tf in (W1, D1, H4, H1, M15):
            self.states[(instrument.id, tf)] = at

    def price(self, instrument: Instrument, price: float, at: datetime = BAR) -> None:
        with self.market.session() as s:
            s.upsert(
                instrument.id,
                Timeframe.M1,
                minute_bars(at - timedelta(minutes=3), [(price, price + 1, price - 1, price)] * 3),
            )

    def feed(
        self,
        instrument: Instrument,
        *,
        status: FeedState = FeedState.LIVE,
        last: datetime = BAR,
    ) -> None:
        self.market.feeds[instrument.id] = FeedRow(
            instrument.id, timedelta(minutes=1), last, last, status, last
        )


def brief_world(bar_close: datetime = BAR) -> BriefWorld:
    """BTC spot with a daily count up and a four-hour count down, both listed a day ago too."""
    counts = [day_up(), four_down()]
    reader = FakeAsOf({bar_close: counts, bar_close - DAY: list(counts)})
    w = BriefWorld(MemoryCandleStore(), reader)
    w.analyse(BINANCE, bar_close)
    w.analyse(CME_BTC, bar_close)
    w.price(BINANCE, PRICE, bar_close)
    return w


def user(n: int) -> UUID:
    return UUID(int=n)


class AnyTimeAsOf(FakeAsOf):
    """The same set whenever it is asked for."""

    def __init__(self, counts: list[Snapshot]) -> None:
        super().__init__()
        self.counts = counts

    def list_as_of(
        self, instrument_id: int, instrument: str, tfs: Sequence[Timeframe], as_of: datetime
    ) -> list[Snapshot]:
        self.sets[as_of] = self.counts
        return super().list_as_of(instrument_id, instrument, tfs, as_of)
