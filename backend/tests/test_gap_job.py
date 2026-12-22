from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from swellchart.data.cme_live import CmePollReport
from swellchart.data.frame import Instrument
from swellchart.data.sessions import SessionSchedule
from swellchart.domain import BreakKind, GapStatus, Timeframe
from swellchart.gaps.breaks import FoundBreak
from swellchart.gaps.job import (
    LIVE_RESCAN,
    SessionGapDetector,
    SessionGapJob,
    StoreMinutes,
    run_history,
)
from swellchart.gaps.reconcile import Desired
from swellchart.gaps.store import Scope
from swellchart.settings import AnalysisSettings, GapSettings
from tests.data_fakes import BINANCE, MemoryCandleStore, flat_bars
from tests.databento_fakes import MemoryCmeStore
from tests.gap_fakes import MemoryGapStore
from tests.session_fakes import CME_BTC_P, CME_ES_P, calendar, open_minutes


def z(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


class Rig:
    def __init__(self, markets: list[str] | None = None) -> None:
        self.candles = MemoryCandleStore([BINANCE, CME_BTC_P, CME_ES_P])
        self.cme = MemoryCmeStore(self.candles)
        self.gaps = MemoryGapStore()
        self.settings = AnalysisSettings()
        if markets is not None:
            self.settings = AnalysisSettings(gaps=GapSettings(markets=markets))
        self.detector = SessionGapDetector(
            calendar(),
            StoreMinutes(self.candles),
            self.cme,
            self.gaps,
            lambda: self.settings,
            self.candles.instruments,
        )
        self.job = SessionGapJob(self.detector, self.candles.instruments())

    def put(self, inst: Instrument, frame: pl.DataFrame) -> None:
        self.candles.bars[(inst.id, Timeframe.M1)] = frame.sort("ts_open")

    def raise_threshold(self) -> None:
        self.settings = AnalysisSettings(gaps=GapSettings(min_session_gap_pct=0.5))


def es_schedule() -> SessionSchedule:
    return calendar().schedule("cme-equity-index")


def es_weeks(price_after: float = 101.0) -> pl.DataFrame:
    s = es_schedule()
    return pl.concat(
        [
            open_minutes(s, z(2026, 11, 29, 23), z(2026, 12, 11, 22), 100, "ESZ6"),
            open_minutes(s, z(2026, 12, 13, 23), z(2026, 12, 18, 22), price_after, "ESZ6"),
        ]
    )


def report(key: str, end: datetime, stored: int = 5) -> CmePollReport:
    return CmePollReport(key, end - timedelta(days=3), end, stored, 0, 0, 0, None, None)


END = z(2026, 12, 18, 22)


def test_after_poll_stores_breaks_gaps_and_events() -> None:
    rig = Rig()
    rig.put(CME_ES_P, es_weeks())
    rig.job.after_poll([report(CME_ES_P.key, END)], END)
    kinds = [b.row.kind for b in rig.gaps.breaks.values()]
    assert kinds.count(BreakKind.WEEKEND) == 1
    assert kinds.count(BreakKind.DAILY_MAINT) == 4
    assert len(rig.gaps.gaps) == 1  # the 1% weekend gap; the daily breaks are flat
    assert [e["action"] for e in rig.gaps.events] == ["formed"]
    assert rig.gaps.events[0]["instrument"] == CME_ES_P.key
    before = len(rig.gaps.events)
    rig.job.after_poll([report(CME_ES_P.key, END)], END)
    assert len(rig.gaps.events) == before
    last = rig.gaps.applied[-1]
    assert last[2] is True
    # the session bars of the rescanned week
    assert rig.gaps.session_bars[CME_ES_P.id].height >= 4


def test_a_raised_threshold_removes_the_gap_and_keeps_the_break() -> None:
    rig = Rig()
    rig.put(CME_ES_P, es_weeks())
    rig.job.after_poll([report(CME_ES_P.key, END)], END)
    rig.raise_threshold()
    rig.job.after_poll([report(CME_ES_P.key, END)], END)
    assert not rig.gaps.gaps
    assert [e["action"] for e in rig.gaps.events] == ["formed", "removed"]
    assert any(b.row.kind is BreakKind.WEEKEND for b in rig.gaps.breaks.values())


def test_a_changed_price_revises_the_gap_and_resets_its_fill_state() -> None:
    rig = Rig()
    rig.put(CME_ES_P, es_weeks())
    rig.job.after_poll([report(CME_ES_P.key, END)], END)
    (gid,) = rig.gaps.gaps
    rig.gaps.status[gid] = GapStatus.FILLED
    rig.put(CME_ES_P, es_weeks(102.0))
    rig.job.after_poll([report(CME_ES_P.key, END)], END)
    assert [e["action"] for e in rig.gaps.events] == ["formed", "revised"]
    assert rig.gaps.status[gid] is GapStatus.OPEN
    assert rig.gaps.gaps[gid].row.zone_high == 102.0


def test_quiet_polls_and_other_markets_do_not_run() -> None:
    rig = Rig()
    rig.put(CME_ES_P, es_weeks())
    rig.job.after_poll([report(CME_ES_P.key, END, stored=0)], END)
    assert not rig.gaps.applied
    only_btc = Rig(markets=["BTC"])
    only_btc.put(CME_ES_P, es_weeks())
    only_btc.job.after_poll([report(CME_ES_P.key, END)], END)
    assert not only_btc.gaps.applied
    skipped = only_btc.detector.run(
        CME_ES_P, END - LIVE_RESCAN, END, data_end=END, emit_events=False
    )
    assert skipped.skipped == "not in gaps.markets"


def test_one_failure_does_not_stop_the_others(caplog: pytest.LogCaptureFixture) -> None:
    rig = Rig()
    rig.put(CME_ES_P, es_weeks())
    calls: list[str] = []
    real = rig.detector.run

    def run(inst: Instrument, *args: object, **kw: object) -> object:
        calls.append(inst.key)
        if inst.key == CME_BTC_P.key:
            raise RuntimeError("boom")
        return real(inst, *args, **kw)  # type: ignore[arg-type]

    rig.detector.run = run  # type: ignore[method-assign,assignment]
    with caplog.at_level(logging.ERROR):
        rig.job.after_poll([report(CME_BTC_P.key, END), report(CME_ES_P.key, END)], END)
    assert calls == [CME_BTC_P.key, CME_ES_P.key]
    assert rig.gaps.breaks
    assert any("failed" in r.message for r in caplog.records)


def btc_data() -> pl.DataFrame:
    s = calendar().schedule("cme-crypto")
    return pl.concat(
        [
            open_minutes(s, z(2026, 5, 11, 22), z(2026, 5, 15, 21), 100, "BTCK6"),
            open_minutes(s, z(2026, 5, 17, 22), z(2026, 5, 18, 0), 101, "BTCK6"),
        ]
    )


def test_btc_gap_has_a_basis_and_es_gap_has_none() -> None:
    rig = Rig()
    rig.put(CME_BTC_P, btc_data())
    rig.put(BINANCE, flat_bars(z(2026, 5, 17, 21, 50), 30, 99.0))
    rig.job.after_poll([report(CME_BTC_P.key, z(2026, 5, 18))], z(2026, 5, 18))
    (gap,) = rig.gaps.gaps.values()
    assert gap.row.basis_at_formation == pytest.approx(101.0 - 99.0)
    es = Rig()
    es.put(CME_ES_P, es_weeks())
    es.job.after_poll([report(CME_ES_P.key, END)], END)
    assert next(iter(es.gaps.gaps.values())).row.basis_at_formation is None


def test_retention_guard_leaves_rows_before_the_first_bar() -> None:
    rig = Rig()
    rig.put(CME_ES_P, es_weeks())
    old = FoundBreak(
        BreakKind.WEEKEND, z(2026, 10, 2, 21), z(2026, 10, 4, 22), "ESZ6", 90.0, 91.0, None, None
    )
    rig.gaps.apply(CME_ES_P, Scope(z(2026, 10, 1), z(2026, 10, 10)), [Desired(old, None)], None,
                   emit_events=False)  # fmt: skip
    rig.detector.run(CME_ES_P, z(2026, 9, 1), END, data_end=END, emit_events=False)
    assert old in [b.row for b in rig.gaps.breaks.values()]


def test_history_matches_one_live_run_and_writes_no_events() -> None:
    hist = Rig()
    hist.put(CME_ES_P, es_weeks())
    reports = list(
        run_history(hist.detector, CME_ES_P, z(2026, 11, 29), END, data_end=END, dry_run=False)
    )
    assert len(reports) == 2  # November and December
    assert not hist.gaps.events
    live = Rig()
    live.put(CME_ES_P, es_weeks())
    live.detector.run(CME_ES_P, z(2026, 11, 29), END, data_end=END, emit_events=False)
    assert sorted(b.row.stored()[:4] for b in hist.gaps.breaks.values()) == sorted(
        b.row.stored()[:4] for b in live.gaps.breaks.values()
    )
    assert sorted(g.row.identity() for g in hist.gaps.gaps.values()) == sorted(
        g.row.identity() for g in live.gaps.gaps.values()
    )
    assert hist.gaps.summary(CME_ES_P.id).breaks == live.gaps.summary(CME_ES_P.id).breaks
    dry = Rig()
    dry.put(CME_ES_P, es_weeks())
    dry_reports = list(
        run_history(dry.detector, CME_ES_P, z(2026, 11, 29), END, data_end=END, dry_run=True)
    )
    assert not dry.gaps.applied
    assert all(r.changes is None for r in dry_reports)
    assert sum(r.breaks.get(BreakKind.WEEKEND, 0) for r in dry_reports) >= 2


def test_session_bars_are_replaced_not_duplicated() -> None:
    rig = Rig()
    rig.put(CME_ES_P, es_weeks())
    run: Callable[[], object] = lambda: rig.detector.run(  # noqa: E731
        CME_ES_P, z(2026, 12, 7), END, data_end=END, emit_events=False
    )
    run()
    first = rig.gaps.session_bars[CME_ES_P.id]
    run()
    assert rig.gaps.session_bars[CME_ES_P.id].equals(first)
    assert first["ts_open"].n_unique() == first.height
    assert min(first["ts_open"].to_list()) >= z(2026, 12, 7)
