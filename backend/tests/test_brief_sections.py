"""The shared sections of the daily brief: facts, changes, the cache and the gaps filled."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from swellchart.copilot.brief.facts import CountFacts, Lead, Section
from swellchart.copilot.brief.sections import gap_fills
from swellchart.copilot.brief.store import MemorySectionStore
from swellchart.domain import (
    BriefLeadStatus,
    FeedState,
    GapKind,
    GapStatus,
    GapTier,
    ScenarioStatus,
    Timeframe,
)
from swellchart.gaps.read_store import GapRow
from swellchart.settings import AnalysisSettings
from tests.brief_fakes import (
    BAR,
    D1,
    DAY,
    H1,
    H4,
    PRICE,
    W1,
    BriefWorld,
    FakeWriter,
    brief_world,
    day_up,
    four_down,
)
from tests.data_fakes import BINANCE, CME_BTC
from tests.gap_read_fakes import MemoryGapReader, gap_row

SETTINGS = AnalysisSettings()


def build(w: BriefWorld, writer: FakeWriter | None = None, bar: datetime = BAR) -> Section:
    return w.builder(writer).counts(BINANCE, bar, SETTINGS, bar)


def test_counts_price_and_conflicts() -> None:
    w = brief_world()
    facts = build(w).facts
    assert [c.timeframe for c in facts.counts] == [D1, H4]
    top = facts.counts[0]
    assert (top.position, top.next_move.value) == ("wave ③ in progress", "up")
    assert top.relative_confidence == 0.62
    assert facts.price == PRICE
    assert facts.without_count == (W1, H1, Timeframe.M15)
    assert [(c.higher, c.lower) for c in facts.conflicts] == [(D1, H4)]
    assert [(c.timeframe, c.kind) for c in facts.changes] == [(D1, "same"), (H4, "same")]
    assert facts.compared_with == BAR - DAY
    assert (w.reader.calls[0][1], w.reader.calls[1][1]) == (BAR, BAR - DAY)


def test_change_kinds() -> None:
    w = brief_world()
    moved_from = day_up(subwave=(2, 3))
    old_4h = four_down("btc-4h-000009")
    old_1h = replace(four_down("btc-1h-000001"), timeframe=H1)
    w.reader.sets[BAR] = [day_up(), four_down(), replace(day_up("btc-1w-000001"), timeframe=W1)]
    w.reader.sets[BAR - DAY] = [moved_from, old_4h, old_1h]
    w.ended["btc-4h-000009"] = replace(old_4h, status=ScenarioStatus.INVALIDATED)
    changes = {c.timeframe: c for c in build(w).facts.changes}
    assert changes[W1].kind == "first"
    assert changes[D1].kind == "moved"
    assert changes[H4].kind == "new_top"
    assert (changes[H4].before_rank, changes[H4].before_ended) == (None, "invalidated")
    assert changes[H1].kind == "gone"


def test_an_old_top_still_listed_has_its_rank() -> None:
    w = brief_world()
    w.reader.sets[BAR] = [day_up(), replace(day_up("btc-1d-000002"), rank=2)]
    w.reader.sets[BAR - DAY] = [day_up("btc-1d-000002")]
    [change] = build(w).facts.changes
    assert (change.kind, change.before_rank, change.before_ended) == ("new_top", 2, None)


def test_nothing_stored_a_day_earlier_means_not_compared() -> None:
    w = brief_world()
    del w.reader.sets[BAR - DAY]
    facts = build(w).facts
    assert not facts.compared
    assert facts.changes == ()


def test_the_model_is_called_once_a_bar() -> None:
    w, writer = brief_world(), FakeWriter()
    builder = w.builder(writer)
    first = builder.counts(BINANCE, BAR, SETTINGS, BAR)
    assert builder.counts(BINANCE, BAR, SETTINGS, BAR) == first
    assert w.builder(writer).counts(BINANCE, BAR, SETTINGS, BAR) == first  # from the store
    assert len(writer.calls) == 1
    later = BAR + timedelta(minutes=15)
    w.reader.sets[later] = [day_up()]
    w.analyse(BINANCE, later)
    builder.counts(BINANCE, later, SETTINGS, later)
    assert len(writer.calls) == 2


@pytest.mark.parametrize("status", [BriefLeadStatus.REJECTED, BriefLeadStatus.FAILED])
def test_a_refused_or_failed_opening_is_not_retried(status: BriefLeadStatus) -> None:
    w, writer = brief_world(), FakeWriter(status)
    assert build(w, writer).lead.status is status
    assert build(w, writer).lead.status is status
    assert len(writer.calls) == 1


class BrokenStore(MemorySectionStore):
    def save(self, section: Section) -> Section:
        raise RuntimeError("database down")


def test_a_failing_save_causes_one_call_only() -> None:
    w, writer = brief_world(), FakeWriter()
    w.store = BrokenStore()
    builder = w.builder(writer)
    assert builder.counts(BINANCE, BAR, SETTINGS, BAR).lead.status is BriefLeadStatus.WRITTEN
    builder.counts(BINANCE, BAR, SETTINGS, BAR)
    assert len(writer.calls) == 1


@pytest.mark.parametrize("why", ["behind", "stale"])
def test_an_incomplete_section_is_neither_kept_nor_given_an_opening(why: str) -> None:
    w, writer = brief_world(), FakeWriter()
    if why == "behind":
        w.states[(BINANCE.id, H4)] = BAR - timedelta(hours=4)
    else:
        w.feed(BINANCE, status=FeedState.STALE)
    builder = w.builder(writer)
    section = builder.counts(BINANCE, BAR, SETTINGS, BAR)
    assert not section.complete
    assert section.behind == ((H4,) if why == "behind" else ())
    assert section.lead.status is BriefLeadStatus.SKIPPED
    assert writer.calls == []
    assert w.store.rows == {}
    w.analyse(BINANCE)
    w.feed(BINANCE)
    assert builder.counts(BINANCE, BAR, SETTINGS, BAR).complete
    assert len(writer.calls) == 1


def test_a_timeframe_never_analysed_is_not_waited_for() -> None:
    w = brief_world()
    del w.states[(BINANCE.id, H4)]
    assert build(w).complete


def test_cme_over_a_weekend_is_not_behind() -> None:
    sunday = datetime.fromisoformat("2026-12-20T12:00:00+00:00")
    friday = datetime.fromisoformat("2026-12-18T22:00:00+00:00")
    w = brief_world(sunday)
    w.analyse(CME_BTC, friday)
    w.feed(CME_BTC, last=friday)
    assert w.builder().counts(CME_BTC, sunday, SETTINGS, sunday).complete


def test_without_a_writer_or_a_count_there_is_no_opening() -> None:
    w, writer = brief_world(), FakeWriter()
    assert build(w).lead.status is BriefLeadStatus.SKIPPED
    w = brief_world()
    w.reader.sets = {}
    assert build(w, writer).lead.status is BriefLeadStatus.SKIPPED
    assert writer.calls == []


def test_gap_fills_are_primary_cme_gaps_filled_in_25_hours() -> None:
    w = brief_world()
    start = BAR - timedelta(hours=25)

    def filled(
        gap_id: int,
        at: datetime,
        *,
        instrument: int = CME_BTC.id,
        kind: GapKind = GapKind.CME_SESSION,
        tier: GapTier = GapTier.PRIMARY,
    ) -> GapRow:
        return gap_row(
            gap_id,
            instrument,
            kind=kind,
            tier=tier,
            status=GapStatus.FILLED,
            filled_at=at,
        )

    reader = MemoryGapReader(
        [
            filled(1, start),  # the edge is in
            filled(2, start - timedelta(seconds=1)),
            filled(3, BAR),  # the end is not
            filled(4, BAR - timedelta(hours=1), kind=GapKind.MAINTENANCE),
            filled(5, BAR - timedelta(hours=1), tier=GapTier.MINOR),
            filled(6, BAR - timedelta(hours=1), kind=GapKind.FVG),
            filled(7, BAR - timedelta(hours=1), instrument=BINANCE.id),
            gap_row(8, CME_BTC.id),
        ]
    )
    found = gap_fills(reader, w.market, CME_BTC, BAR)
    assert [g.id for g in found.gaps] == [4, 1]
    assert not found.stale


def test_the_price_is_the_one_before_the_bar_close() -> None:
    w = brief_world()
    w.price(BINANCE, 1.0, BAR + timedelta(minutes=5))
    assert build(w).facts.price == PRICE


class RaisingWriter(FakeWriter):
    def write(self, facts: CountFacts, now: datetime) -> Lead:
        super().write(facts, now)
        raise RuntimeError("a bug")


def test_an_unexpected_writer_error_is_stored_as_failed() -> None:
    w, writer = brief_world(), RaisingWriter()
    assert build(w, writer).lead.status is BriefLeadStatus.FAILED
    assert build(w, writer).lead.status is BriefLeadStatus.FAILED
    assert len(writer.calls) == 1


def test_without_write_no_model_is_called_and_nothing_is_kept() -> None:
    w, writer = brief_world(), FakeWriter()
    builder = w.builder(writer)
    section = builder.counts(BINANCE, BAR, SETTINGS, BAR, write=False)
    assert section.lead.status is BriefLeadStatus.SKIPPED
    assert section.complete
    assert writer.calls == []
    assert w.store.rows == {}
    assert builder.counts(BINANCE, BAR, SETTINGS, BAR).lead.status is BriefLeadStatus.WRITTEN
    again = builder.counts(BINANCE, BAR, SETTINGS, BAR, write=False)
    assert again.lead.status is BriefLeadStatus.WRITTEN  # a stored opening is still used


@pytest.mark.parametrize(
    ("delay", "hours", "listed"),
    [(timedelta(hours=8), 30, True), (timedelta(hours=8), 34, False), (None, 26, False)],
)
def test_a_late_source_reaches_further_back_for_fills(
    delay: timedelta | None, hours: int, listed: bool
) -> None:
    w = brief_world()
    w.feed(CME_BTC)
    w.market.feeds[CME_BTC.id] = replace(w.market.feeds[CME_BTC.id], source_delay=delay)
    gap = gap_row(1, CME_BTC.id, status=GapStatus.FILLED, filled_at=BAR - timedelta(hours=hours))
    found = gap_fills(MemoryGapReader([gap]), w.market, CME_BTC, BAR)
    assert bool(found.gaps) is listed
