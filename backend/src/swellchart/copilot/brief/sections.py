"""The shared parts of the daily brief, built from stored data: an instrument's counts and what
changed in a day (cached per bar close), and the CME gaps filled lately. Nothing here takes a user
or their settings."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta

from swellchart.alerts.messages import instrument_name
from swellchart.copilot.brief.facts import (
    ChangeFact,
    ConflictFact,
    CountFact,
    CountFacts,
    CountRef,
    GapFills,
    Lead,
    LeadWriter,
    Section,
)
from swellchart.copilot.brief.store import SectionStore
from swellchart.data.frame import Instrument
from swellchart.data.health import FeedRow
from swellchart.data.store import MarketReader
from swellchart.data.timeframes import ORDER, bucket_start
from swellchart.domain import (
    BriefLeadStatus,
    FeedState,
    GapKind,
    GapTier,
    InstrumentKind,
    ScenarioStatus,
    Timeframe,
)
from swellchart.gaps.ledger import latest_price
from swellchart.gaps.read_store import GapFilter, GapReader
from swellchart.settings import AnalysisSettings
from swellchart.waves import notation
from swellchart.waves.as_of import AsOfReader
from swellchart.waves.nest_store import StateInfo
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.trees import build_forest, find_conflicts, next_move

log = logging.getLogger(__name__)

DAY = timedelta(hours=24)
# An hour more than a day: CME data arrives late, and each line says when its gap filled.
GAPS_WINDOW = timedelta(hours=25)
_GAPS_READ = 100
_ENDED = (ScenarioStatus.INVALIDATED, ScenarioStatus.SUPERSEDED, ScenarioStatus.COMPLETED)


class SectionBuilder:
    def __init__(
        self,
        reader: AsOfReader,
        states: Callable[[int], Mapping[Timeframe, StateInfo]],
        scenario: Callable[[str], Snapshot | None],
        market: MarketReader,
        store: SectionStore,
        writer: LeadWriter | None,
    ) -> None:
        self._reader = reader
        self._states = states
        self._scenario = scenario
        self._market = market
        self._store = store
        self._writer = writer
        self._bar_close: datetime | None = None
        self._memo: dict[int, Section] = {}  # of the current bar close only

    def counts(
        self,
        instrument: Instrument,
        bar_close: datetime,
        settings: AnalysisSettings,
        now: datetime,
        *,
        write: bool = True,
    ) -> Section:
        """The section from memory or the store, else built. One that is not complete is neither
        kept nor given an opening, so a later call tries again; the same without `write`, which
        calls no model."""
        if bar_close != self._bar_close:
            self._bar_close, self._memo = bar_close, {}
        found = self._memo.get(instrument.id) or self._store.get(instrument.id, bar_close)
        if found is not None:
            self._memo[instrument.id] = found
            return found
        # States before counts: if they are up to date, the counts read afterwards are too.
        states = self._states(instrument.id)
        feed = self._market.feed_states().get(instrument.id)
        tfs = sorted(settings.data.timeframes, key=ORDER.index, reverse=True)
        behind = _behind(instrument, tfs, states, feed, bar_close)
        stale = feed is not None and feed.status is FeedState.STALE
        facts = self._facts(instrument, tfs, bar_close, settings)
        section = Section(facts, Lead(BriefLeadStatus.SKIPPED), behind, stale)
        if not section.complete or (not write and self._writer is not None and facts.counts):
            return section
        if self._writer is not None and facts.counts:
            section = Section(facts, self._write(self._writer, facts, now))
        try:
            section = self._store.save(section)
        except Exception:
            log.exception("daily brief: a section could not be saved")
        self._memo[instrument.id] = section
        return section

    @staticmethod
    def _write(writer: LeadWriter, facts: CountFacts, now: datetime) -> Lead:
        try:
            return writer.write(facts, now)
        except Exception:
            # Stored as failed, or every run of this bar would pay for another try.
            log.exception("daily brief: the opening could not be written")
            return Lead(BriefLeadStatus.FAILED)

    def _facts(
        self,
        instrument: Instrument,
        tfs: Sequence[Timeframe],
        bar_close: datetime,
        settings: AnalysisSettings,
    ) -> CountFacts:
        then = bar_close - DAY
        now_list = self._reader.list_as_of(instrument.id, instrument.key, tfs, bar_close)
        before_list = self._reader.list_as_of(instrument.id, instrument.key, tfs, then)
        tops = {s.timeframe: s for s in now_list if s.rank == 1}
        counts = tuple(_count(tops[tf]) for tf in tfs if tf in tops)
        changes = self._changes(tfs, tops, now_list, before_list) if before_list else ()
        price = latest_price(
            self._market.read_candles(
                instrument.id, Timeframe.M1, start=bar_close - DAY, end=bar_close, limit=10
            )
        )
        return CountFacts(
            instrument_id=instrument.id,
            instrument=instrument.key,
            name=instrument_name(instrument),
            tick_size=instrument.tick_size,
            bar_close=bar_close,
            compared_with=then,
            price=None if price is None else price.price,
            counts=counts,
            without_count=tuple(tf for tf in tfs if tf not in tops),
            compared=bool(before_list),
            changes=changes,
            conflicts=tuple(
                ConflictFact(
                    higher=c.higher,
                    lower=c.lower,
                    higher_move=c.higher_move,
                    lower_move=c.lower_move,
                    via=c.via,
                )
                for c in find_conflicts(build_forest(now_list), settings.waves, tfs)
            ),
        )

    def _changes(
        self,
        tfs: Sequence[Timeframe],
        tops: Mapping[Timeframe, Snapshot],
        now_list: Sequence[Snapshot],
        before_list: Sequence[Snapshot],
    ) -> tuple[ChangeFact, ...]:
        old_tops = {s.timeframe: s for s in before_list if s.rank == 1}
        ranks = {s.id: s.rank for s in now_list}
        out: list[ChangeFact] = []
        for tf in tfs:
            top, old = tops.get(tf), old_tops.get(tf)
            if old is None:
                if top is not None:
                    out.append(ChangeFact(timeframe=tf, kind="first"))
                continue
            before = _ref(old)
            if top is None:
                out.append(ChangeFact(timeframe=tf, kind="gone", before=before))
            elif top.id == old.id:
                kind = "same" if _ref(top).position == before.position else "moved"
                out.append(ChangeFact(timeframe=tf, kind=kind, before=before))
            else:
                rank = ranks.get(old.id)
                ended = None
                if rank is None:
                    latest = self._scenario(old.id)
                    if latest is not None and latest.status in _ENDED:
                        ended = latest.status.value
                out.append(
                    ChangeFact(
                        timeframe=tf,
                        kind="new_top",
                        before=before,
                        before_rank=rank,
                        before_ended=ended,
                    )
                )
        return tuple(out)


def _behind(
    instrument: Instrument,
    tfs: Sequence[Timeframe],
    states: Mapping[Timeframe, StateInfo],
    feed: FeedRow | None,
    bar_close: datetime,
) -> tuple[Timeframe, ...]:
    cut = bar_close
    if instrument.kind is InstrumentKind.CONTINUOUS and feed is not None:
        cut = min(bar_close, feed.last_bar_close)  # CME closes
    return tuple(tf for tf in tfs if tf in states and states[tf].as_of < bucket_start(cut, tf))


def _ref(s: Snapshot) -> CountRef:
    position = notation.position(
        s.count(), s.subwave, s.degree, correcting=s.correction is not None
    ).replace("_", " ")
    return CountRef(scenario_id=s.id, pattern=s.pattern, direction=s.direction, position=position)


def _count(s: Snapshot) -> CountFact:
    return CountFact(
        **_ref(s).model_dump(),
        timeframe=s.timeframe,
        next_move=next_move(s),
        relative_confidence=s.relative_confidence,
        invalidation=s.invalidation.price,
        invalidation_side=s.invalidation.side,
        invalidation_outcome=s.invalidation.outcome,
    )


def gap_fills(
    reader: GapReader, market: MarketReader, instrument: Instrument, bar_close: datetime
) -> GapFills:
    """The market's computed primary CME gaps filled in the 25 hours of data the source has added
    before `bar_close`: a source that is hours late reaches that much further back, so a fill
    found after yesterday's brief is in today's."""
    feed = market.feed_states().get(instrument.id)
    delay = (feed.source_delay if feed else None) or timedelta(0)
    page = reader.list_gaps(
        GapFilter(
            instrument_ids=(instrument.id,),
            kinds=(GapKind.CME_SESSION, GapKind.MAINTENANCE),
            tiers=(GapTier.PRIMARY,),
            filled_from=bar_close - delay - GAPS_WINDOW,
            filled_to=bar_close,
        ),
        limit=_GAPS_READ,
        offset=0,
    )
    rows = sorted(page.rows, key=lambda g: (g.filled_at or bar_close, g.id), reverse=True)
    stale = feed is not None and feed.status is FeedState.STALE
    return GapFills(instrument, tuple(rows), stale)
