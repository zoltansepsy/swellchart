"""FillTracker, track_history and GapFillJob over in-memory stores."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from swellchart.data.cme_live import CmePollReport
from swellchart.data.frame import Instrument
from swellchart.domain import Direction, GapKind, GapStatus, GapTier, Timeframe
from swellchart.gaps.fill_tracker import FillReport, FillTracker, GapFillJob, track_history
from swellchart.gaps.fills import checkpoint_time
from tests.data_fakes import CME_BTC, CME_ES, MemoryCandleStore, minute_bars
from tests.fill_fakes import MemoryFillStore, MinutesOf, MonthSplitter

MIN = timedelta(minutes=1)
ES = CME_ES


def at(d: int, h: int = 0, mi: int = 0, month: int = 12) -> datetime:
    return datetime(2026, month, d, h, mi, tzinfo=UTC)


BASE = (111.5, 112.0, 110.5, 111.0)  # above an up gap's zone (100-110): no penetration


def series(
    start: datetime,
    end: datetime,
    over: Mapping[datetime, tuple[float, ...]] | None = None,
    *,
    contract: str = "Z",
    contract_from: dict[datetime, str] | None = None,
    spikes: set[datetime] | None = None,
) -> pl.DataFrame:
    n = int((end - start) / MIN)
    over = over or {}
    rows = [over.get(start + i * MIN, BASE) for i in range(n)]
    contracts = []
    current = contract
    for i in range(n):
        current = (contract_from or {}).get(start + i * MIN, current)
        contracts.append(current)
    spike_ix = [i for i in range(n) if start + i * MIN in (spikes or set())]
    return minute_bars(start, rows, contract=contracts, spikes=spike_ix)


class Rig:
    def __init__(self, start: datetime | None = None, end: datetime | None = None) -> None:
        self.candles = MemoryCandleStore()
        self.store = MemoryFillStore()
        self.minutes = MinutesOf(self.candles)
        self.tracker = FillTracker(self.store, self.minutes, self.candles)
        self.start, self.end = start or at(13, 23), end or at(22, 14)

    def put(self, frame: pl.DataFrame, inst: Instrument = ES) -> None:
        with self.candles.session() as s:
            s.upsert(inst.id, Timeframe.M1, frame)

    def load(self, over: Mapping[datetime, tuple[float, ...]] | None = None, **kw: Any) -> None:
        self.put(series(self.start, self.end, over, **kw))

    def track(self, end: datetime, *, events: bool = True) -> FillReport:
        return self.tracker.track(ES, end, emit_events=events)

    def actions(self) -> list[str]:
        return [e["action"] for e in self.store.events]


FORMED = at(13, 23, 1)  # the first bar is 23:00, the gap forms at its close


def test_the_first_run_writes_a_checkpoint_and_the_result_and_a_repeat_writes_nothing() -> None:
    rig = Rig()
    rig.load({at(18, 3): (106.0, 106.0, 105.0, 105.5)})
    gid = rig.store.add_session_gap(ES, FORMED)
    end = at(22)
    r = rig.track(end)
    assert (r.tracked, r.partial, r.changed) == (1, 1, 1)
    row = rig.store.row(gid)
    assert row.status is GapStatus.PARTIAL
    assert row.fill_pct == pytest.approx(0.5)
    cp = rig.store.checkpoints[gid]
    assert cp.checkpoint_at == checkpoint_time(end) == at(15)
    assert rig.store.marks[ES.id] == end
    rows, cps = rig.store.row_writes, rig.store.checkpoint_writes
    r2 = rig.track(end)
    assert (r2.changed, rig.store.row_writes, rig.store.checkpoint_writes) == (0, rows, cps)
    assert len(rig.store.saves) == 2


def test_partial_then_filled_events_for_a_primary_session_gap() -> None:
    rig = Rig()
    rig.load({at(19, 3): (106.0, 106.0, 105.0, 105.5), at(20, 9): (103.0, 104.0, 99.0, 100.0)})
    rig.store.add_session_gap(ES, FORMED)
    rig.track(at(19), events=True)  # the first run: no events, a checkpoint
    assert rig.actions() == []
    rig.track(at(19, 12))
    assert rig.actions() == ["partial"]
    rig.track(at(21))
    assert rig.actions() == ["partial", "filled"]
    e = rig.store.events[-1]
    assert e["break_kind"] == "weekend"
    assert e["status"] == "filled"
    assert e["filled_at"] == at(20, 9, 1).isoformat()
    assert "filled at 100.00 (Z)" in e["summary"]


def test_open_to_filled_in_one_run_emits_only_filled() -> None:
    rig = Rig()
    rig.load({at(20, 9): (103.0, 104.0, 99.0, 100.0)})
    rig.store.add_session_gap(ES, FORMED)
    rig.track(at(19))
    rig.track(at(21))
    assert rig.actions() == ["filled"]


def test_a_revision_in_the_window_reopens_and_an_older_one_is_not_seen() -> None:
    rig = Rig()
    fill = at(20, 9)
    rig.load({fill: (103.0, 104.0, 99.0, 100.0)})
    gid = rig.store.add_session_gap(ES, FORMED)
    rig.track(at(19))
    rig.track(at(21))
    assert rig.store.row(gid).status is GapStatus.FILLED
    rig.put(series(rig.start, rig.end, {fill: (103.0, 104.0, 99.0, 100.0)}, spikes={fill}))
    rig.track(at(22))  # the window starts at Dec 15: the fill is inside it
    assert rig.store.row(gid).status is GapStatus.OPEN
    assert rig.actions() == ["filled", "reopened"]

    old = Rig()
    early = at(14, 9)  # before the Dec 15 checkpoint of a run ending Dec 22
    old.load({early: (103.0, 104.0, 99.0, 100.0)})
    gid2 = old.store.add_session_gap(ES, FORMED)
    old.track(at(22))
    assert old.store.row(gid2).status is GapStatus.FILLED
    assert old.store.checkpoints[gid2].state.filled_at is not None
    old.put(series(old.start, old.end, {early: (103.0, 104.0, 99.0, 100.0)}, spikes={early}))
    old.track(at(22, 6))
    assert (
        old.store.row(gid2).status is GapStatus.FILLED
    )  # final: older revisions come from gaps fills


def test_events_for_minor_gaps_but_not_fvgs() -> None:
    rig = Rig()
    rig.load({at(20, 9): (103.0, 104.0, 99.0, 100.0)})
    minor = rig.store.add_session_gap(ES, FORMED, tier=GapTier.MINOR, kind=GapKind.MAINTENANCE)
    rig.store.add_fvg(ES, Timeframe.H1, FORMED)
    rig.track(at(19))
    rig.track(at(21))
    assert rig.actions() == ["filled"]
    assert rig.store.events[0]["ref_id"] == str(minor)
    assert {g.status for g in rig.store.gaps.values()} == {GapStatus.FILLED}


def test_events_only_for_gaps_tracked_before_or_formed_near_the_watermark() -> None:
    rig = Rig(start=at(5))
    rig.load({at(19, 9): (103.0, 104.0, 99.0, 100.0)})
    rig.store.add_session_gap(ES, at(5, 1, 1))  # in the data before any run
    rig.track(at(21))  # the first run ever: the fill is not announced
    assert rig.store.events == []
    # A gap that formed long before the watermark (Dec 21) but is new to the tracker: no burst.
    rig.store.add_session_gap(ES, at(10, 1, 1), zone_low=100.0, zone_high=110.0)
    rig.track(at(22))
    assert rig.store.events == []
    # A gap that formed after the watermark and fills: announced.
    late = at(22, 1, 1)
    over = {at(19, 9): (103.0, 104.0, 99.0, 100.0), at(22, 2): (103.0, 104.0, 99.0, 100.0)}
    rig.put(series(rig.start, rig.end, over))
    rig.store.add_session_gap(ES, late)
    rig.track(at(22, 6))
    assert rig.actions() == ["filled"]


def test_a_revised_gap_is_tracked_again_from_the_start_and_a_deleted_one_loses_its_state() -> None:
    rig = Rig()
    rig.load({at(18, 9): (103.0, 104.0, 99.0, 100.0)})
    gid = rig.store.add_session_gap(ES, FORMED)
    gone = rig.store.add_session_gap(ES, FORMED, zone_low=50.0, zone_high=60.0)
    rig.track(at(20))
    assert gone in rig.store.checkpoints
    rig.store.revise(gid, zone_high=120.0, fill_target=100.0)  # a different zone, same target
    rig.store.delete(gone)
    assert gone not in rig.store.checkpoints
    rig.minutes.reads.clear()
    rig.track(at(21))
    assert rig.minutes.reads[0][1] == rig.store.row(gid).fill_gap().scan_from
    assert rig.store.checkpoints[gid].identity == rig.store.row(gid).identity()
    assert rig.store.row(gid).status is GapStatus.FILLED


def test_a_gap_revised_between_the_read_and_the_save_is_not_written() -> None:
    rig = Rig()
    rig.load({at(18, 9): (103.0, 104.0, 99.0, 100.0)})
    gid = rig.store.add_session_gap(ES, FORMED)
    rig.store.before_save = lambda: rig.store.revise(gid, zone_high=111.0)
    rig.track(at(20))
    row = rig.store.row(gid)
    assert (row.status, row.filled_at) == (GapStatus.OPEN, None)
    assert gid not in rig.store.checkpoints
    rig.track(at(20, 1))  # the next run tracks the new identity
    assert rig.store.row(gid).status is GapStatus.FILLED


def test_a_gap_older_than_the_postgres_minutes_is_skipped_and_logged_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = Rig(start=at(16), end=at(22, 14))
    rig.load()
    rig.store.add_session_gap(ES, FORMED)
    with caplog.at_level(logging.WARNING, logger="swellchart.gaps.fill_tracker"):
        r = rig.track(at(20))
        rig.track(at(21))
    assert (r.needs_history, r.tracked) == (1, 0)
    warnings = [m for m in caplog.messages if "gaps fills" in m]
    assert len(warnings) == 1
    assert rig.minutes.reads == []


def test_a_run_that_ends_before_the_watermark_is_skipped() -> None:
    rig = Rig()
    rig.load()
    rig.store.add_session_gap(ES, FORMED)
    rig.track(at(21))
    saves = len(rig.store.saves)
    r = rig.track(at(20))
    assert r.skipped
    assert len(rig.store.saves) == saves
    assert rig.store.marks[ES.id] == at(21)


def test_a_gap_revised_by_session_gaps_and_filled_again_announces_the_fill() -> None:
    rig = Rig()
    rig.load({at(20, 9): (103.0, 104.0, 99.0, 100.0)})
    gid = rig.store.add_session_gap(ES, at(16, 23, 1))  # inside the live window
    rig.track(at(19))
    rig.track(at(21))
    assert rig.actions() == ["filled"]
    rig.store.revise(gid, zone_high=111.0)  # #15: a new zone, the row reset to open
    rig.track(at(21, 1))
    assert rig.actions() == ["filled", "filled"]


def test_nothing_is_announced_by_a_deploy_or_by_a_live_run_after_history() -> None:
    rig = Rig()
    rig.load({at(20, 9): (103.0, 104.0, 99.0, 100.0), at(21, 9): (103.0, 104.0, 94.0, 95.0)})
    rig.store.add_session_gap(ES, FORMED)
    rig.store.add_session_gap(ES, FORMED, zone_low=94.0, zone_high=99.0)
    rig.track(at(21, 12))  # a deploy: no watermark
    assert rig.store.events == []
    hist = Rig()
    hist.candles = rig.candles
    hist.store.add_session_gap(ES, FORMED)
    hist.store.add_session_gap(ES, FORMED, zone_low=94.0, zone_high=99.0)
    track_history(hist.store, MonthSplitter(rig.candles), ES, at(21, 12), since=None, dry_run=False)
    hist.tracker = FillTracker(hist.store, MinutesOf(rig.candles), rig.candles)
    hist.tracker.track(ES, at(21, 13), emit_events=True)
    assert hist.store.events == []


# History equals live ---------------------------------------------------------------------------


def long_rig() -> Rig:
    """Twelve days across a month boundary: a weekend gap A that a roll jumps across and a later
    trade fills, a gap B that fills at once, a minor gap C, an FVG D, and a spike."""
    rig = Rig(start=at(28, 23, month=11), end=at(10, 12))
    over = {
        at(3, 4): (101.0, 101.0, 99.0, 100.0),  # F trades at A's target
        at(2, 4): (50.0, 60.0, 1.0, 50.0),  # a spike through everything
        at(5, 4): (108.0, 109.0, 107.5, 108.0),
    }
    rig.load(
        over,
        contract_from={at(1, 6): "F"},
        spikes={at(2, 4)},
    )
    # F trades far below the target after the roll, then at it; Z's bars above.
    frame = series(
        rig.start, rig.end, over, contract_from={at(1, 6): "F"}, spikes={at(2, 4)}
    ).with_columns(
        pl.when(pl.col("contract_symbol") == "F")
        .then(pl.col("h") - 17.0)
        .otherwise(pl.col("h"))
        .alias("h"),
        pl.when(pl.col("contract_symbol") == "F")
        .then(pl.col("l") - 17.0)
        .otherwise(pl.col("l"))
        .alias("l"),
        pl.when(pl.col("contract_symbol") == "F")
        .then(pl.col("o") - 17.0)
        .otherwise(pl.col("o"))
        .alias("o"),
        pl.when(pl.col("contract_symbol") == "F")
        .then(pl.col("c") - 17.0)
        .otherwise(pl.col("c"))
        .alias("c"),
    )
    frame = frame.with_columns(
        pl.when(pl.col("ts_open") == at(3, 4))
        .then(pl.lit(101.0))
        .otherwise(pl.col("h"))
        .alias("h"),
        pl.when(pl.col("ts_open") == at(3, 4)).then(pl.lit(99.0)).otherwise(pl.col("l")).alias("l"),
    )
    rig.put(frame)
    return rig


def seed(store: MemoryFillStore) -> None:
    store.add_session_gap(ES, at(29, 0, 1, month=11))  # A: up, zone 100-110, contract Z
    store.add_session_gap(
        ES, at(30, 0, 1, month=11), direction=Direction.DOWN, zone_low=100.0, zone_high=110.0
    )  # B: down, target 110: the Z bars' highs (112) fill it in the first minute
    store.add_session_gap(
        ES, at(2, 0, 1), kind=GapKind.MAINTENANCE, tier=GapTier.MINOR, zone_low=90.0, zone_high=95.0
    )  # C: far below, never traded
    store.add_fvg(ES, Timeframe.H1, at(4, 2), zone_low=100.0, zone_high=110.0)  # D: after the roll


def comparable(store: MemoryFillStore) -> tuple[Any, Any, Any]:
    rows = {i: (r.status, r.fill_pct, r.filled_at, r.max_excursion) for i, r in store.gaps.items()}
    cps = {}
    for i, c in store.checkpoints.items():
        # A final checkpoint's time is when the gap became final, which differs between a live run
        # and a backfill; everything else is the same.
        cps[i] = (c.identity, c.state, None if c.state.filled_at else c.checkpoint_at)
    return rows, cps, dict(store.marks)


def test_history_equals_live() -> None:
    rig = long_rig()
    seed(rig.store)
    end = rig.end
    t = at(30, 0, month=11)
    while t < end:
        t = min(t + timedelta(hours=7), end)
        rig.track(t, events=False)
    assert rig.store.marks[ES.id] == end

    hist = MemoryFillStore()
    seed(hist)
    report = track_history(hist, MonthSplitter(rig.candles), ES, end, since=None, dry_run=False)
    assert report.tracked == 4
    live, back = comparable(rig.store), comparable(hist)
    assert live == back
    statuses = {i: r.status for i, r in rig.store.gaps.items()}
    assert GapStatus.FILLED in statuses.values()
    assert GapStatus.OPEN in statuses.values()


def test_history_since_leaves_older_gaps_alone_and_dry_run_writes_nothing() -> None:
    rig = long_rig()
    seed(rig.store)
    old = min(rig.store.gaps)
    r = track_history(rig.store, MonthSplitter(rig.candles), ES, rig.end, since=at(1), dry_run=True)
    assert rig.store.saves == []
    assert r.tracked == 2
    track_history(rig.store, MonthSplitter(rig.candles), ES, rig.end, since=at(1), dry_run=False)
    assert old not in rig.store.checkpoints
    assert len(rig.store.checkpoints) == 2
    assert rig.store.events == []


# GapFillJob -----------------------------------------------------------------------------------


class RecordingTracker:
    def __init__(self, fail_on: str | None = None) -> None:
        self.calls: list[tuple[str, datetime, bool]] = []
        self.fail_on = fail_on

    def track(self, instrument: Instrument, end: datetime, *, emit_events: bool) -> FillReport:
        self.calls.append((instrument.key, end, emit_events))
        if instrument.key == self.fail_on:
            raise RuntimeError("boom")
        return FillReport(instrument.key, end)


def report(
    key: str, end: datetime, *, stored: int = 0, rolls: int = 0, filled: int = 0
) -> CmePollReport:
    return CmePollReport(key, end - timedelta(hours=1), end, stored, 0, rolls, filled, None, None)


def test_the_job_tracks_polls_that_stored_something_and_survives_a_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tracker = RecordingTracker(fail_on=CME_BTC.key)
    job = GapFillJob(tracker, [CME_BTC, ES])  # type: ignore[arg-type]
    end = at(22, 12)
    with caplog.at_level(logging.ERROR):
        job.after_poll(
            [
                report(CME_BTC.key, end, stored=3),
                report(ES.key, end, rolls=1),
                report("GC@cme-continuous", end, stored=1),
                report(ES.key, at(22, 11)),
            ],
            end,
        )
    assert tracker.calls == [(CME_BTC.key, end, True), (ES.key, end, True)]
    assert any("gap fills for" in m for m in caplog.messages)


# The archive is missing: history may not write what it cannot see ---------------------------


def test_history_without_the_archive_leaves_older_gaps_to_gaps_fills() -> None:
    rig = Rig(start=at(1), end=at(22, 14))  # Postgres's 1m bars start Dec 1
    # The gap formed and filled on Nov 20, in minutes that exist only in the archive.
    old = rig.store.add_session_gap(ES, at(20, 0, 1, month=11))
    new = rig.store.add_session_gap(ES, FORMED)
    rig.load({at(20, 9): (103.0, 104.0, 99.0, 100.0)})
    report = track_history(
        rig.store, MonthSplitter(rig.candles), ES, at(21), since=None, dry_run=False,
        available_from=at(1),
    )  # fmt: skip
    assert (report.needs_history, report.tracked) == (1, 1)
    assert old not in rig.store.checkpoints
    assert rig.store.row(old).status is GapStatus.OPEN
    assert rig.store.row(new).status is GapStatus.FILLED
    # Live runs keep flagging it and never announce a fill of a month ago.
    live = rig.track(at(22))
    assert live.needs_history == 1
    assert rig.actions() == []


# A backfill racing the live worker ----------------------------------------------------------


def test_a_history_run_behind_the_watermark_writes_only_checkpoints() -> None:
    rig = Rig()
    rig.load({at(20, 9): (103.0, 104.0, 99.0, 100.0)})
    gid = rig.store.add_session_gap(ES, FORMED)
    rig.track(at(19))
    rig.track(at(21))  # the worker is ahead: filled, and announced
    assert rig.actions() == ["filled"]
    # A backfill that fixed its end at Dec 20 06:00 saves late: the row must not go back to open.
    track_history(rig.store, MonthSplitter(rig.candles), ES, at(20, 6), since=None, dry_run=False)
    assert rig.store.row(gid).status is GapStatus.FILLED
    assert rig.store.checkpoints[gid].state.filled_at is None  # its checkpoint, as of Dec 20 06:00
    assert rig.store.marks[ES.id] == at(21)
    rig.track(at(21, 6))  # the next live run resumes from the checkpoint: no second event
    assert rig.actions() == ["filled"]
    assert rig.store.row(gid).status is GapStatus.FILLED


def test_a_live_run_that_read_before_a_history_save_does_not_overwrite_it() -> None:
    rig = Rig()
    rig.load({at(20, 9): (103.0, 104.0, 99.0, 100.0)})
    gid = rig.store.add_session_gap(ES, FORMED)
    rig.track(at(19))
    before = rig.store.checkpoints[gid].checkpoint_at
    rig.store.before_save = lambda: track_history(
        rig.store, MonthSplitter(rig.candles), ES, at(21), since=None, dry_run=False
    )
    rig.track(at(21, 2))  # read the old checkpoint; a backfill saves; then this save is dropped
    cp = rig.store.checkpoints[gid]
    assert cp.checkpoint_at == checkpoint_time(at(21))
    assert cp.checkpoint_at != before
    assert rig.store.row(gid).status is GapStatus.FILLED  # the backfill's row, untouched
    again = rig.track(at(21, 3))  # the next run redoes it from the backfill's checkpoint
    assert again.changed == 0
    assert rig.actions() == []


def test_a_history_run_behind_the_watermark_writes_the_row_of_a_gap_it_found_filled() -> None:
    rig = Rig()
    # It fills before the history checkpoint (seven days before the data end), so that is final.
    rig.load({at(13, 23, 30): (103.0, 104.0, 99.0, 100.0)})
    gid = rig.store.add_session_gap(ES, FORMED)
    rig.store.marks[ES.id] = at(22)  # the worker moved on without ever tracking this gap
    track_history(rig.store, MonthSplitter(rig.candles), ES, at(21), since=None, dry_run=False)
    row = rig.store.row(gid)
    assert row.status is GapStatus.FILLED  # no live run would revisit it
    assert row.filled_at is not None
    assert rig.store.checkpoints[gid].state.filled_at == row.filled_at
    assert rig.store.events == []
    rig.track(at(22, 6))
    assert rig.store.row(gid).status is GapStatus.FILLED
    assert rig.store.trackable(ES.id) == []


def test_a_history_run_behind_the_watermark_still_writes_only_a_checkpoint_for_an_open_gap() -> (
    None
):
    rig = Rig()
    rig.load()
    gid = rig.store.add_session_gap(ES, FORMED)
    rig.store.marks[ES.id] = at(22)
    track_history(rig.store, MonthSplitter(rig.candles), ES, at(21), since=None, dry_run=False)
    assert rig.store.row(gid).status is GapStatus.OPEN
    assert gid in rig.store.checkpoints


def test_a_partial_event_says_when_price_first_entered_the_gap() -> None:
    rig = Rig()
    rig.load({at(19, 3): (106.0, 106.0, 105.0, 105.5), at(20, 9): (103.0, 104.0, 103.0, 104.0)})
    rig.store.add_session_gap(ES, FORMED)
    rig.track(at(19))
    rig.track(at(19, 12))
    assert rig.store.events[-1]["entered_at"] == at(19, 3, 1).isoformat()


def test_an_entry_older_than_the_stored_state_is_left_unknown() -> None:
    rig = Rig(end=at(30, 14))
    rig.load({at(15, 3): (106.0, 106.0, 105.0, 105.5), at(29, 9): (103.0, 104.0, 103.0, 104.0)})
    gid = rig.store.add_session_gap(ES, FORMED)
    rig.store.marks[ES.id] = at(29, 12)  # a live run got ahead: history writes checkpoints only
    track_history(rig.store, MonthSplitter(rig.candles), ES, at(29), since=None, dry_run=False)
    assert rig.store.checkpoints[gid].state.entered_at is None  # not stored
    rig.track(at(30))
    assert rig.store.row(gid).status is GapStatus.PARTIAL
    assert [e["entered_at"] for e in rig.store.events] == [None]


def test_fill_tracking_needs_nothing_from_the_alerts_migration() -> None:
    migrations = Path(__file__).parents[2] / "supabase" / "migrations"
    [alerts] = migrations.glob("*_telegram_alerts.sql")
    assert "table gap_fill" not in alerts.read_text()  # the worker runs before it is applied
