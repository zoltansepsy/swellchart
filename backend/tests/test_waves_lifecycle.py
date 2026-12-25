from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import polars as pl
import pytest

from swellchart.data.frame import Instrument
from swellchart.domain import (
    InvalidationTrigger,
    PivotKind,
    ScenarioEventType,
    ScenarioStatus,
    Sensitivity,
    Timeframe,
)
from swellchart.settings import WaveSettings
from swellchart.swings.model import Pivot
from swellchart.waves.lifecycle import (
    RECENT_BARS,
    TERMINAL,
    EventRow,
    Reconciled,
    reconcile,
    rerun_reasons,
)
from swellchart.waves.search import run_search
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.store import MemoryScenarioStore
from tests.scenario_fakes import EMPTY_BARS, INSTRUMENT, T0, level, pivots, search_input
from tests.wave_fakes import ALL_FAMILIES, wave_count

COARSE = Sensitivity.COARSE
STEP = timedelta(hours=4)
H4 = Timeframe.H4
IMPULSE = [100.0, 110.0, 104.0, 130.0, 120.0, 140.0]


def bar_rows(prices: Sequence[float], first: PivotKind = PivotKind.LOW) -> list[tuple[float, ...]]:
    """One bar per pivot, holding it: (o, h, l, c) with the close inside the bar."""
    rows: list[tuple[float, ...]] = []
    kind = first
    for raw in prices:
        p = float(raw)
        if kind is PivotKind.LOW:
            rows.append((p + 0.5, p + 1.0, p, p + 0.5))
        else:
            rows.append((p - 0.5, p, p - 1.0, p - 0.5))
        kind = PivotKind.HIGH if kind is PivotKind.LOW else PivotKind.LOW
    return rows


def bars_of(rows: Sequence[tuple[float, ...]], start: int = 0) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "ts_open": [T0 + (start + i) * STEP for i in range(len(rows))],
            "o": [r[0] for r in rows],
            "h": [r[1] for r in rows],
            "l": [r[2] for r in rows],
            "c": [r[3] for r in rows],
            "v": [100.0] * len(rows),
            "is_spike": [False] * len(rows),
        }
    ).with_columns(pl.col("ts_open").dt.cast_time_unit("us").dt.replace_time_zone("UTC"))


class Harness:
    """A scenario store and the run of one search plus reconcile per call, as the step does."""

    def __init__(
        self,
        *,
        store: Any = None,
        instrument: Instrument = INSTRUMENT,
        **waves: object,
    ) -> None:
        self.settings = ALL_FAMILIES.model_copy(update=waves)
        self.store: Any = store or MemoryScenarioStore()
        self.instrument = instrument
        self.last: Reconciled | None = None

    def run(
        self,
        prices: Sequence[float],
        *,
        provisional: float | None = None,
        extra: Sequence[tuple[float, ...]] = (),
        as_of_offset: int = 3,
        prov_bar: tuple[float, ...] | None = None,
        override: dict[int, tuple[float, ...]] | None = None,
    ) -> Reconciled:
        pivs = pivots(prices)
        prov = None
        if provisional is not None:
            kind = PivotKind.LOW if pivs[-1].kind is PivotKind.HIGH else PivotKind.HIGH
            prov = Pivot(pivs[-1].ts + STEP, provisional, kind, None)
        rows = bar_rows(prices)
        for i, row in (override or {}).items():
            rows[i] = row
        if prov is not None:
            rows.append(prov_bar or bar_rows([prov.price], prov.kind)[0])
        rows.extend(extra)
        bars = bars_of(rows)
        as_of = T0 + (len(rows) + as_of_offset) * STEP
        inp = search_input({COARSE: level(COARSE, pivs, prov)}, as_of, bars)
        out = run_search(
            inp,
            self.settings,
            None,
            {COARSE: (pivs[0],)},
            clock=lambda: 0.0,
            deadline=1e18,
        )
        with self.store.session(self.instrument.id, H4) as s:
            current, heads = s.current(self.instrument.id, H4, self.instrument.key)
            gone, gone_heads = s.departed(self.instrument.id, H4, as_of - RECENT_BARS * STEP)
            result = reconcile(
                current,
                {**gone_heads, **heads},
                out,
                bars,
                instrument=self.instrument,
                timeframe=H4,
                as_of=as_of,
                settings=self.settings,
                engine_version="t",
                settings_hash="h",
                next_id=lambda: s.next_id(self.instrument.key, H4),
                departed=gone,
            )
            s.write(self.instrument.id, H4, result.write)
        self.last = result
        return result

    def current(self) -> list[Snapshot]:
        with self.store.session(self.instrument.id, H4) as s:
            current: list[Snapshot] = s.current(self.instrument.id, H4, self.instrument.key)[0]
        return current

    def find(self, prices: Sequence[float], pattern: str = "impulse") -> Snapshot | None:
        for s in self.current():
            if s.pattern.value == pattern and [p.price for p in s.points] == list(prices):
                return s
        return None

    def events(self, scenario_id: str) -> list[EventRow]:
        events: list[EventRow] = self.store.events(scenario_id, 100)
        return events


def types(events: Sequence[EventRow]) -> list[ScenarioEventType]:
    return [e.type for e in events]


# ---- creation and ranking ----


def test_new_counts_are_created_active_then_candidate_by_rank() -> None:
    h = Harness(shown_per_timeframe=2)
    r = h.run([100, 110, 104, 130, 120, 140])
    snaps = h.current()
    assert [s.rank for s in snaps] == list(range(1, len(snaps) + 1))
    assert len(snaps) > 3
    done = [s for s in snaps if not s.in_progress]
    for s in snaps:
        if not s.in_progress:
            assert s.status is ScenarioStatus.COMPLETED
        elif s.status is not ScenarioStatus.TARGET_HIT:
            want = ScenarioStatus.ACTIVE if (s.rank or 99) <= 2 else ScenarioStatus.CANDIDATE
            assert s.status is want
    created = [e for e in r.write.events if e.type is ScenarioEventType.CREATED]
    assert len(created) == len(snaps)
    assert all(s.relative_confidence > 0 for s in snaps)
    assert sum(s.relative_confidence for s in snaps) == pytest.approx(1.0)
    del done


def test_nothing_changed_writes_nothing() -> None:
    h = Harness()
    h.run(IMPULSE)
    again = h.run(IMPULSE)
    assert again.write.snapshots == ()
    assert again.write.events == ()
    assert again.write.feed == ()


def test_a_run_that_writes_sends_one_summary_row_and_ids_come_from_the_sequence() -> None:
    h = Harness()
    first = h.run(IMPULSE)
    updates = [f for f in first.write.feed if f.payload["kind"] == "update"]
    assert len(updates) == 1
    assert updates[0].payload["created"] == len(first.write.snapshots)
    ids = {s.id for s in first.write.snapshots}
    assert ids == {f"btcusdt-binance-spot-4h-{n:06d}" for n in range(1, len(ids) + 1)}


# ---- advancing, rescoring, targets ----


def test_a_count_that_advances_keeps_its_id() -> None:
    h = Harness()
    h.run([100, 110, 104])
    wave2 = h.find([100, 110, 104])
    assert wave2 is not None
    assert wave2.position.startswith("wave 2 in progress")
    # Price runs past the start of wave 2's side: wave 2 can no longer be what is in progress,
    # the count advanced to wave 3.
    h.run([100, 110, 104, 125])
    after = h.find([100, 110, 104, 125])
    assert after is not None
    assert after.id == wave2.id
    assert after.position.startswith("wave 3 in progress")
    assert ScenarioEventType.CREATED not in types(h.events(wave2.id)[1:])
    assert h.store.heads[wave2.id].first_as_of < h.store.heads[wave2.id].as_of


def test_a_count_still_in_the_same_wave_keeps_its_id_while_a_next_wave_is_new() -> None:
    h = Harness()
    h.run([100, 110, 104, 130])
    wave3 = h.find([100, 110, 104, 130])
    assert wave3 is not None
    h.run([100, 110, 104, 130, 120])  # a pullback: wave 3 may go on, or wave 4 began
    assert h.find([100, 110, 104, 130]) is not None
    assert h.find([100, 110, 104, 130])
    again = h.find([100, 110, 104, 130])
    assert again is not None
    assert again.id == wave3.id
    four = h.find([100, 110, 104, 130, 120])
    assert four is not None
    assert four.id != wave3.id


def test_a_rank_or_score_change_is_rescored_with_the_previous_values() -> None:
    h = Harness()
    h.run([100, 110, 104, 130, 120])
    h.run([100, 110, 104, 130, 120, 128])
    rescored = [e for e in h.store.event_rows if e.type is ScenarioEventType.RESCORED]
    assert rescored
    for e in rescored:
        assert "previous" in e.payload
        assert {"rank", "status", "score", "relative_confidence", "position"} <= set(e.payload)


def test_a_target_hit_event_per_zone_reached() -> None:
    h = Harness()
    h.run([100, 110, 104, 112])  # wave 3 below its first zone (104 + 10 = 114)
    wave3 = h.find([100, 110, 104, 112])
    assert wave3 is not None
    assert wave3.targets_hit == 0
    h.run([100, 110, 104, 125])  # past 114 and 120.18
    after = h.find([100, 110, 104, 125])
    assert after is not None
    assert after.id == wave3.id
    assert after.status is ScenarioStatus.TARGET_HIT
    hits = [e for e in h.events(wave3.id) if e.type is ScenarioEventType.TARGET_HIT]
    assert [e.payload["zone"] for e in hits] == [0, 1]
    assert all(e.payload["basis"] for e in hits)
    assert h.last is not None
    feed = [
        f
        for f in h.last.write.feed
        if f.payload["kind"] == "target_hit" and f.payload["scenario_id"] == wave3.id
    ]
    assert len(feed) == 2
    assert "target zone reached" in feed[0].payload["summary"]


# ---- invalidation and supersession ----


def test_a_hard_crossing_in_wave_two_invalidates() -> None:
    h = Harness()
    h.run([100, 110, 104])
    wave2 = h.find([100, 110, 104])
    assert wave2 is not None
    # A bounce and then a low of 99: below the start of wave 1.
    r = h.run([100, 110, 104, 108], provisional=99.0)
    final = [s for s in r.write.snapshots if s.id == wave2.id]
    assert final
    assert final[0].status is ScenarioStatus.INVALIDATED
    assert final[0].rank is None
    assert final[0].relative_confidence == 0.0
    events = h.events(wave2.id)
    assert events[-1].type is ScenarioEventType.INVALIDATED
    assert events[-1].payload["rule"] == "wave 2 below the start of wave 1"
    assert events[-1].payload["price"] == 100.0
    assert events[-1].payload["trigger"] == "trade_through"
    assert events[-1].payload["was_current"] is True  # listed until now: it is announced
    assert any(f.payload["kind"] == "invalidated" for f in r.write.feed)
    assert h.store.heads[wave2.id].current is False


WAVE_3_PENDING = [100, 110, 104, 108]  # wave 3 has not gone beyond the end of wave 1 yet


def test_crossing_in_wave_three_supersedes_and_links_the_successor() -> None:
    h = Harness()
    h.run(WAVE_3_PENDING)
    wave3 = h.find(WAVE_3_PENDING)
    assert wave3 is not None
    # Price falls to 102: below the end of wave 2 (104), above the start of wave 1.
    r = h.run(WAVE_3_PENDING, provisional=102.0)
    final = h.store.get(wave3.id)
    assert final is not None
    assert final.status is ScenarioStatus.SUPERSEDED
    ev = h.events(wave3.id)[-1]
    assert ev.type is ScenarioEventType.SUPERSEDED
    assert ev.payload["reason"] == "wave_extended"
    assert ev.payload["rule"] == "wave 3 below the end of wave 2"
    successor = ev.payload["by"]
    assert successor is not None
    new = h.store.get(successor)
    assert new is not None
    assert [p.price for p in new.complete_points] == [100.0, 110.0]
    assert new.status is not ScenarioStatus.SUPERSEDED
    assert h.store.heads[successor].current
    assert any(f.payload["kind"] == "superseded" for f in r.write.feed)


def test_crossing_in_wave_three_and_the_start_of_wave_one_invalidates() -> None:
    h = Harness()
    h.run(WAVE_3_PENDING)
    wave3 = h.find(WAVE_3_PENDING)
    assert wave3 is not None
    h.run(WAVE_3_PENDING, provisional=99.0)
    ev = h.events(wave3.id)[-1]
    assert ev.type is ScenarioEventType.INVALIDATED
    assert ev.payload["rule"] == "wave 2 below the start of wave 1"
    assert ev.payload["price"] == 100.0


WAVE_5 = [100, 110, 104, 130, 120, 125]  # wave 5 in progress, short of the end of wave 3


def test_crossing_in_wave_five_supersedes() -> None:
    h = Harness()
    h.run(WAVE_5)
    wave5 = h.find(WAVE_5)
    assert wave5 is not None
    h.run(WAVE_5, provisional=118.0)
    ev = h.events(wave5.id)[-1]
    assert ev.type is ScenarioEventType.SUPERSEDED
    assert ev.payload["reason"] == "wave_extended"
    assert ev.payload["rule"] == "wave 5 below the end of wave 4"


def test_crossing_in_wave_five_into_wave_one_invalidates() -> None:
    h = Harness()
    h.run(WAVE_5)
    wave5 = h.find(WAVE_5)
    assert wave5 is not None
    h.run(WAVE_5, provisional=109.0)
    ev = h.events(wave5.id)[-1]
    assert ev.type is ScenarioEventType.INVALIDATED
    assert ev.payload["rule"] == "wave 4 overlaps wave 1"


def test_an_out_ranked_count_leaves_the_set_without_ending() -> None:
    h = Harness()
    h.run([100, 110, 104, 130, 120, 140])
    first = {s.id: s.status for s in h.current()}
    assert len(first) > 3
    h.settings = ALL_FAMILIES.model_copy(update={"stored_per_timeframe": 2})
    r = h.run([100, 110, 104, 130, 120, 140])
    assert not [e for e in r.write.events if e.type is ScenarioEventType.SUPERSEDED]
    assert len(h.current()) == 2
    kept = {s.id for s in h.current()}
    for sid, status in first.items():
        if sid in kept:
            continue
        head = h.store.heads[sid]
        assert not head.current
        assert head.rank is None
        assert head.status is status  # not terminal: it may come back
        assert h.events(sid)[-1].type is not ScenarioEventType.SUPERSEDED
    # Leaving the set makes no tray lines of their own, only the run's summary.
    assert [f.payload["kind"] for f in r.write.feed] == ["update"]


def test_a_count_that_comes_back_keeps_its_id() -> None:
    h = Harness()
    h.run([100, 110, 104, 130, 120, 140])
    ids = {s.id for s in h.current()}
    h.settings = ALL_FAMILIES.model_copy(update={"stored_per_timeframe": 2})
    h.run([100, 110, 104, 130, 120, 140])
    h.settings = ALL_FAMILIES
    h.run([100, 110, 104, 130, 120, 140])
    assert {s.id for s in h.current()} == ids
    assert len(h.store.heads) == len(ids)


# ---- completion ----


def test_a_complete_count_is_completed_and_left_silently_when_not_found() -> None:
    h = Harness()
    r = h.run([*IMPULSE, 126])
    done = h.find(IMPULSE)
    assert done is not None
    assert done.status is ScenarioStatus.COMPLETED
    assert not done.in_progress
    assert ScenarioEventType.COMPLETED in types(h.events(done.id))
    assert any(f.payload["kind"] == "completed" for f in r.write.feed)
    n_events = len(h.store.event_rows)
    h.run([*IMPULSE, 126, 135])  # the next pivot: the complete reading is gone
    assert h.store.heads[done.id].current is False
    assert h.store.heads[done.id].status is ScenarioStatus.COMPLETED
    assert not [e for e in h.store.event_rows[n_events:] if e.scenario_id == done.id]


def test_a_completed_count_is_superseded_when_price_goes_beyond_its_end() -> None:
    h = Harness()
    h.run([*IMPULSE, 126])
    done = h.find(IMPULSE)
    assert done is not None
    h.run([*IMPULSE, 126, 135], extra=[(141.0, 143.0, 140.5, 142.0)])
    ev = h.events(done.id)[-1]
    assert ev.type is ScenarioEventType.SUPERSEDED
    assert ev.payload["reason"] == "wave_extended"
    assert h.store.heads[done.id].current is False


# ---- soft invalidation ----


def test_a_soft_crossing_lowers_the_score_and_shows_in_the_breakdown() -> None:
    plain = Harness()
    plain.run([100, 110, 104])
    base = plain.find([100, 110, 104])
    assert base is not None
    assert "soft_invalidation" not in base.breakdown
    soft = Harness()
    soft.run([100, 110, 104], extra=[(103.0, 104.0, 101.0, 101.5)])  # a close under 102.14
    hit = soft.find([100, 110, 104])
    assert hit is not None
    assert hit.soft_crossed
    assert hit.breakdown["soft_invalidation"] == pytest.approx(-0.15)
    assert hit.score == pytest.approx(base.score - 0.15)
    assert hit.status is not ScenarioStatus.INVALIDATED


# ---- every bar: what forces a search ----


def snapshot_in_wave_two() -> Snapshot:
    h = Harness()
    h.run([100, 110, 104])
    snap = h.find([100, 110, 104])
    assert snap is not None
    return snap


def window(rows: Sequence[tuple[float, ...]]) -> pl.DataFrame:
    return bars_of(rows, start=100)


def test_a_wick_through_the_level_forces_a_search_only_for_trade_through() -> None:
    snap = snapshot_in_wave_two()
    wick = window([(103.0, 104.0, 99.5, 103.0)])
    assert rerun_reasons([snap], wick, InvalidationTrigger.TRADE_THROUGH)
    assert rerun_reasons([snap], wick, InvalidationTrigger.CLOSE_BEYOND) == []
    closed = window([(103.0, 104.0, 98.0, 99.0)])
    assert rerun_reasons([snap], closed, InvalidationTrigger.CLOSE_BEYOND)


def test_nothing_new_forces_nothing() -> None:
    snap = snapshot_in_wave_two()
    quiet = window([(106.0, 107.0, 105.0, 106.0)])
    assert rerun_reasons([snap], quiet, InvalidationTrigger.TRADE_THROUGH) == []
    assert rerun_reasons([snap], quiet.clear(), InvalidationTrigger.TRADE_THROUGH) == []


def test_reaching_the_next_zone_forces_a_search() -> None:
    h = Harness()
    h.run([100, 110, 104, 112])
    snap = h.find([100, 110, 104, 112])
    assert snap is not None
    below = window([(112.0, 113.5, 111.0, 112.0)])
    above = window([(112.0, 115.0, 111.0, 114.0)])
    assert rerun_reasons([snap], below, InvalidationTrigger.TRADE_THROUGH) == []
    assert rerun_reasons([snap], above, InvalidationTrigger.TRADE_THROUGH)


def test_a_soft_close_forces_a_search_once() -> None:
    snap = snapshot_in_wave_two()
    soft = window([(103.0, 104.0, 101.5, 101.8)])  # closes under 102.14, above 100
    assert rerun_reasons([snap], soft, InvalidationTrigger.TRADE_THROUGH)
    done = Harness()
    done.run([100, 110, 104], extra=[(103.0, 104.0, 101.0, 101.5)])
    crossed = done.find([100, 110, 104])
    assert crossed is not None
    assert crossed.soft_crossed
    assert rerun_reasons([crossed], soft, InvalidationTrigger.TRADE_THROUGH) == []


def test_a_completed_count_price_has_passed_is_superseded_once_and_stays_gone() -> None:
    h = Harness()
    h.run([*IMPULSE, 126])
    done = h.find(IMPULSE)
    assert done is not None
    assert done.status is ScenarioStatus.COMPLETED
    h.run([*IMPULSE, 126], provisional=145.0)  # price went past the end of wave 5
    assert h.find(IMPULSE) is None
    assert h.events(done.id)[-1].type is ScenarioEventType.SUPERSEDED
    assert h.store.heads[done.id].status is ScenarioStatus.SUPERSEDED
    # It no longer triggers searches.
    bars = bars_of(bar_rows([*IMPULSE]), 0)
    assert rerun_reasons(h.current(), bars, InvalidationTrigger.TRADE_THROUGH) == []


# ---- the wick case, departed scenarios ----


def test_a_wick_through_the_level_supersedes_under_close_beyond() -> None:
    h = Harness(invalidation_trigger=InvalidationTrigger.CLOSE_BEYOND)
    h.run([100, 110, 104, 130], provisional=115.0)  # wave 4 in progress, level 110
    wave4 = next(
        s
        for s in h.current()
        if s.pattern.value == "impulse" and s.in_progress and len(s.points) == 5
    )
    assert wave4.invalidation.price == 110.0
    # A bar with low 108 and close 115: a wick through the level, no close beyond it. The pivots
    # now hold the wick as the low, so the search drops the count.
    h.run([100, 110, 104, 130], provisional=108.0, prov_bar=(114.0, 118.0, 108.0, 115.0))
    assert h.find([100, 110, 104, 130, 108], "impulse") is None
    assert h.store.heads[wave4.id].status is ScenarioStatus.SUPERSEDED
    assert not h.store.heads[wave4.id].current
    ev = h.events(wave4.id)[-1]
    assert ev.type is ScenarioEventType.SUPERSEDED
    assert ev.payload["reason"] == "wick"
    assert ev.payload["rule"] == "wave 4 overlaps wave 1"


def _leave(h: Harness) -> list[str]:
    """Run, then run again with a smaller stored set: the ids that left."""
    h.run([100, 110, 104, 130, 120, 140])
    before = {s.id for s in h.current()}
    h.settings = ALL_FAMILIES.model_copy(update={"stored_per_timeframe": 2})
    h.run([100, 110, 104, 130, 120, 140])
    return sorted(before - {s.id for s in h.current()})


def test_a_departed_scenario_is_not_current_and_has_no_rank() -> None:
    h = Harness()
    gone = _leave(h)
    assert gone
    for sid in gone:
        snap = h.store.get(sid)
        assert snap is not None
        assert not snap.current
        assert snap.to_contract().current is False
        assert snap.to_contract().rank is None
        assert snap.status not in TERMINAL
    stored = h.store.list_current(h.instrument.id, h.instrument.key, [H4])
    assert all(s.current and s.rank is not None for s in stored)
    statuses = [ScenarioStatus.ACTIVE, ScenarioStatus.CANDIDATE, ScenarioStatus.TARGET_HIT]
    listed = h.store.list_by_status(h.instrument.id, h.instrument.key, [H4], statuses, 100)
    assert {s.id for s in listed}.isdisjoint(gone)
    assert all(s.current for s in listed)
    # History keeps what each row was when written: stored in the set, with its rank then.
    history, _ = h.store.history(gone[0], 100)
    assert all(x.current and x.rank is not None for x in history)
    assert all(x.to_contract().rank == x.rank for x in history)
    assert history[-1].left_as_of is None  # only the head's own row says when it left
    latest = h.store.get(gone[0])
    assert latest is not None
    assert latest.left_as_of is not None
    assert latest.to_contract().left_as_of == latest.left_as_of


def test_a_departed_scenario_ends_when_its_level_is_crossed() -> None:
    h = Harness()
    gone = _leave(h)
    snaps = {sid: h.store.get(sid) for sid in gone}
    live = [sid for sid, s in snaps.items() if s is not None and s.in_progress]
    assert live
    # Price falls back below the start: every in-progress count that left is over.
    h.settings = ALL_FAMILIES.model_copy(update={"stored_per_timeframe": 2})
    h.run([100, 110, 104, 130, 120, 140], extra=[(99.0, 99.5, 90.0, 91.0)])
    ended = [
        sid
        for sid in live
        if h.store.heads[sid].status in (ScenarioStatus.INVALIDATED, ScenarioStatus.SUPERSEDED)
    ]
    assert ended
    for sid in ended:
        assert h.events(sid)[-1].type in (
            ScenarioEventType.INVALIDATED,
            ScenarioEventType.SUPERSEDED,
        )
        assert not h.store.heads[sid].current
        assert h.events(sid)[-1].payload["was_current"] is False  # it had left the list


def test_the_return_window_counts_from_when_the_count_left() -> None:
    h = Harness()
    h.run([100, 110, 104, 130, 120, 140])
    ids = {s.id for s in h.current()}
    # Sit unchanged for a long time (nothing written), then leave, then return a bar later.
    h.run([100, 110, 104, 130, 120, 140], as_of_offset=300)
    h.settings = ALL_FAMILIES.model_copy(update={"stored_per_timeframe": 2})
    h.run([100, 110, 104, 130, 120, 140], as_of_offset=301)
    left = ids - {s.id for s in h.current()}
    assert left
    assert all(h.store.heads[i].left_as_of is not None for i in left)
    h.settings = ALL_FAMILIES
    h.run([100, 110, 104, 130, 120, 140], as_of_offset=302)
    assert {s.id for s in h.current()} == ids
    assert all(h.store.heads[i].left_as_of is None for i in ids)


def test_a_wick_through_a_superseding_level_links_its_successor() -> None:
    h = Harness(invalidation_trigger=InvalidationTrigger.CLOSE_BEYOND)
    h.run([100, 110, 104, 108])
    old = h.find([100, 110, 104, 108])
    assert old is not None
    # A bar with low 102 and close 105 after the pivots: a wick through the end of wave 2 (104)
    # that no close crossed. By the pivots it is wave 2 extending.
    r = h.run([100, 110, 104, 108], provisional=102.0, prov_bar=(106.0, 107.0, 102.0, 105.0))
    ev = h.events(old.id)[-1]
    assert ev.type is ScenarioEventType.SUPERSEDED
    assert ev.payload["reason"] == "wick"
    by = ev.payload["by"]
    assert by is not None
    successor = h.store.get(by)
    assert successor is not None
    assert successor.in_progress
    assert [p.price for p in successor.complete_points] == [100.0, 110.0]
    lines = [f.payload["summary"] for f in r.write.feed if f.payload["kind"] == "superseded"]
    assert any("wick through the level) (wave 3 below the end of wave 2)" in x for x in lines)
    assert not any("wave extended" in x for x in lines)


def test_a_departed_count_is_followed_only_inside_the_return_window() -> None:
    h = Harness()
    h.run([100, 110, 104, 130, 120, 140])
    h.settings = ALL_FAMILIES.model_copy(update={"stored_per_timeframe": 2})
    h.run([100, 110, 104, 130, 120, 140], as_of_offset=4)
    left = [i for i, hd in h.store.heads.items() if not hd.current]
    live = [i for i in left if (s := h.store.get(i)) is not None and s.in_progress]
    assert live
    # A crash 120 bars after they left: past the window, so they stay frozen, not ended.
    h.run(
        [100, 110, 104, 130, 120, 140],
        extra=[(99.0, 99.5, 90.0, 91.0)],
        as_of_offset=4 + RECENT_BARS + 20,
    )
    for sid in live:
        head = h.store.heads[sid]
        assert not head.current
        assert head.status not in TERMINAL
        assert h.events(sid)[-1].type is not ScenarioEventType.INVALIDATED


def test_the_fallback_zones_include_the_triangle_thrust() -> None:
    """A candidate without clustered targets gets `target_zones`, with its thrust."""
    from dataclasses import replace

    from swellchart.domain import Pattern
    from swellchart.waves.model import Point
    from swellchart.waves.scoring import evaluate
    from swellchart.waves.search import Candidate, SearchOutput
    from swellchart.waves.thrust import TriangleThrust

    settings = ALL_FAMILIES
    count = wave_count(Pattern.ZIGZAG, [100, 120, 108, 125], in_progress=True)
    ev = evaluate(count, settings)
    assert ev.score is not None
    cand = Candidate(COARSE, level(COARSE, ()).degree, count, ev, ev.score.value, None, False, None)
    pt = Point(count.points[1].ts, 120.0, count.points[1].kind, count.points[1].ts)
    d, e = replace(pt, ts=pt.ts + STEP), replace(pt, ts=pt.ts + 2 * STEP)
    thrust = TriangleThrust(count.direction, "linear", pt, d, e, 3.0, True)
    assert cand.targets is None
    out = SearchOutput((replace(cand, thrust=thrust),), (1.0,), {}, False)
    store = MemoryScenarioStore()
    with store.session(INSTRUMENT.id, H4) as s:
        result = reconcile(
            [],
            {},
            out,
            EMPTY_BARS,
            instrument=INSTRUMENT,
            timeframe=H4,
            as_of=T0 + 10 * STEP,
            settings=settings,
            engine_version="t",
            settings_hash="h",
            next_id=lambda: s.next_id(INSTRUMENT.key, H4),
        )
    (snap,) = result.current
    assert any("C = 1 × widest of B" in z.basis for z in snap.targets)


# ---- counts move on (#104) ----

PEAK = [100.0, 110.0, 104.0, 130.0, 120.0, 200.0]


def test_a_count_that_moves_on_keeps_its_id_and_alerts_only_for_new_zones() -> None:
    h = Harness(move_on_retrace=0.382)
    h.run(PEAK, provisional=180)  # a quarter of wave 5 back: still in progress
    stale = h.find(PEAK)
    assert stale is not None
    assert stale.in_progress

    h.run(PEAK, provisional=150)
    done = h.find(PEAK)
    assert done is not None
    assert done.id == stale.id
    assert done.status is ScenarioStatus.COMPLETED
    assert done.position == "impulse complete, correction in progress"
    assert done.targets_hit > 0  # zones price had already passed
    assert ScenarioEventType.COMPLETED in types(h.events(done.id))
    assert ScenarioEventType.TARGET_HIT not in types(h.events(done.id))

    nearest = done.targets[done.targets_hit]
    short = window([(150.0, 151.0, nearest.high + 0.5, 150.0)])
    reach = window([(150.0, 151.0, nearest.high - 0.5, 150.0)])
    assert rerun_reasons([done], short, InvalidationTrigger.TRADE_THROUGH) == []
    assert rerun_reasons([done], reach, InvalidationTrigger.TRADE_THROUGH) == [
        f"{done.id}: target zone reached"
    ]

    h.run(PEAK, provisional=nearest.high - 0.5)
    (hit,) = [e for e in h.events(done.id) if e.type is ScenarioEventType.TARGET_HIT]
    assert hit.payload["zone"] == done.targets_hit
    assert hit.payload["correction"] is True


def test_a_bounce_that_failed_leaves_the_wave_ended() -> None:
    d = WaveSettings()  # the reviewer's sequence, with the default families
    h = Harness(
        move_on_retrace=0.382,
        diagonals=d.diagonals,
        triangles=d.triangles,
        combinations=d.combinations,
    )

    def reading() -> tuple[bool, str]:
        s = h.find(PEAK)
        assert s is not None
        assert s.rank is not None
        assert s.rank <= 2  # a zigzag over the same bounce leads at the end
        return s.in_progress, s.position

    ended = (False, "impulse complete, correction in progress")
    h.run(PEAK, provisional=160)
    assert reading() == ended
    h.run([*PEAK, 160], provisional=195)  # 87.5% of the fall recovered: wave 5 again
    assert reading()[0]
    h.run([*PEAK, 160, 195], provisional=165)  # down again: 12.5% recovered
    assert reading() == ended


def test_a_new_high_supersedes_a_correction_and_links_the_successor() -> None:
    h = Harness(move_on_retrace=0.382)
    h.run(PEAK, provisional=150)
    done = h.find(PEAK)
    assert done is not None
    assert not done.in_progress
    h.run([*PEAK, 150], provisional=220)
    ev = h.events(done.id)[-1]
    assert ev.type is ScenarioEventType.SUPERSEDED
    assert ev.payload["reason"] == "wave_extended"
    successor = h.store.get(ev.payload["by"])
    assert successor is not None
    assert [p.price for p in successor.points] == [*PEAK[:5], 220]
