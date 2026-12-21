from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

import pytest

from swellchart.data.resample import BarChanges, resample
from swellchart.data.service import IngestResult, PeerUpdate
from swellchart.data.timeframes import Bucket, bucket_end
from swellchart.domain import Timeframe
from swellchart.pipeline import BarClose
from swellchart.settings import AnalysisSettings
from swellchart.worker.dispatch import BarCloseDispatcher
from swellchart.worker.jobs import _LaneSkipFilter
from tests.data_fakes import BINANCE, BITSTAMP, BYBIT, T0, MemoryCandleStore, flat_bars

M15, H1 = Timeframe.M15, Timeframe.H1
SECOND = timedelta(seconds=1)


def bucket(start: datetime, tf: Timeframe) -> Bucket:
    return Bucket(start, bucket_end(start, tf))


B15 = bucket(T0, M15)  # 10:00-10:15
B15_NEXT = bucket(T0 + timedelta(minutes=15), M15)
B15_LATER = bucket(T0 + timedelta(minutes=30), M15)
B1H = bucket(T0, H1)  # 10:00-11:00


class Runs:
    def __init__(self) -> None:
        self.bars: list[BarClose] = []

    def __call__(self, bar: BarClose) -> object:
        self.bars.append(bar)
        return bar


def make(runs: object | None = None) -> tuple[BarCloseDispatcher, Runs]:
    recorded = Runs()
    d = BarCloseDispatcher(
        MemoryCandleStore(),
        settings=AnalysisSettings,
        run=runs or recorded,  # type: ignore[arg-type]
        settle=timedelta(seconds=10),
    )
    d.add_lane(BINANCE.key)
    return d, recorded


def test_settle_then_once() -> None:
    d, runs = make()
    t = T0
    assert d.submit(BINANCE.key, [(M15, B15)], t) == 1
    assert d.run_due(BINANCE.key, t + 5 * SECOND) == []
    ran = d.run_due(BINANCE.key, t + 10 * SECOND)
    assert [(b.instrument, b.timeframe, b.as_of) for b in ran] == [(BINANCE.key, M15, B15.end)]
    assert d.run_due(BINANCE.key, t + 20 * SECOND) == []
    assert len(runs.bars) == 1


def test_order_lower_timeframe_first() -> None:
    d, _ = make()
    d.submit(
        BINANCE.key,
        [(H1, B1H), (M15, bucket(T0 + timedelta(minutes=45), M15))],
        T0,
    )
    ran = d.run_due(BINANCE.key, T0 + 10 * SECOND)
    assert [b.timeframe for b in ran] == [M15, H1]
    assert ran[0].as_of == ran[1].as_of == T0 + timedelta(hours=1)


def test_different_ends_oldest_first() -> None:
    d, _ = make()
    d.submit(BINANCE.key, [(H1, B1H), (M15, B15_NEXT)], T0)
    ran = d.run_due(BINANCE.key, T0 + 10 * SECOND)
    assert [(b.timeframe, b.as_of) for b in ran] == [(M15, B15_NEXT.end), (H1, B1H.end)]


def test_closes_of_one_timeframe_collapse_into_the_newest() -> None:
    d, _ = make()
    assert d.submit(BINANCE.key, [(M15, B15), (M15, B15_NEXT), (M15, B15_LATER)], T0) == 3
    assert d.pending(BINANCE.key) == [(M15, B15_LATER)]
    ran = d.run_due(BINANCE.key, T0 + 10 * SECOND)
    assert [b.as_of for b in ran] == [B15_LATER.end]


def test_revisions_run_again_and_unchanged_bars_do_not() -> None:
    d, runs = make()
    d.submit(BINANCE.key, [(M15, B15)], T0)
    d.run_due(BINANCE.key, T0 + 10 * SECOND)
    assert d.submit(BINANCE.key, [], T0 + 60 * SECOND, revised=[(M15, B15)]) == 1
    d.run_due(BINANCE.key, T0 + 80 * SECOND)
    assert [b.as_of for b in runs.bars] == [B15.end, B15.end]
    # Nothing was submitted for the bar since: nothing runs.
    assert d.run_due(BINANCE.key, T0 + 200 * SECOND) == []


def test_a_revision_of_an_older_bar_keeps_its_own_run_before_the_close() -> None:
    d, runs = make()
    d.submit(BINANCE.key, [(M15, B15_NEXT)], T0)
    assert d.submit(BINANCE.key, [], T0, revised=[(M15, B15)]) == 1
    assert d.submit(BINANCE.key, [(M15, B15_NEXT)], T0) == 0
    assert d.pending(BINANCE.key) == [(M15, B15), (M15, B15_NEXT)]
    ran = d.run_due(BINANCE.key, T0 + 10 * SECOND)
    assert [b.as_of for b in ran] == [B15.end, B15_NEXT.end]
    assert [b.as_of for b in runs.bars] == [B15.end, B15_NEXT.end]


def test_a_newer_close_does_not_replace_a_pending_older_revision() -> None:
    d, _ = make()
    d.submit(BINANCE.key, [], T0, revised=[(M15, B15)])
    d.submit(BINANCE.key, [(M15, B15_LATER)], T0)
    assert d.pending(BINANCE.key) == [(M15, B15), (M15, B15_LATER)]


def test_of_several_revisions_the_oldest_runs_and_a_same_bucket_close_covers_one() -> None:
    d, _ = make()
    d.submit(BINANCE.key, [], T0, revised=[(M15, B15_NEXT)])
    assert d.submit(BINANCE.key, [], T0, revised=[(M15, B15)]) == 1
    assert d.submit(BINANCE.key, [], T0, revised=[(M15, B15_NEXT)]) == 0
    assert d.pending(BINANCE.key) == [(M15, B15)]
    d.submit(BINANCE.key, [(M15, B15)], T0)
    assert d.pending(BINANCE.key) == [(M15, B15)]


class Marks:
    def __init__(self) -> None:
        self.rows: dict[tuple[int, Timeframe], datetime] = {}

    def load(self) -> dict[tuple[int, Timeframe], datetime]:
        return dict(self.rows)

    def save(self, instrument_id: int, tf: Timeframe, as_of: datetime, now: datetime) -> None:
        key = (instrument_id, tf)
        self.rows[key] = max(as_of, self.rows.get(key, as_of))


def stored(minutes: int) -> MemoryCandleStore:
    """Binance 1m, 15m and 1h bars for `minutes` minutes from 10:00 (the 1h bucket stays open)."""
    store = MemoryCandleStore()
    base = flat_bars(T0, minutes)
    store.upsert(BINANCE.id, Timeframe.M1, base)
    for tf in (M15, H1):
        store.upsert(BINANCE.id, tf, resample(base, tf))
    return store


def test_a_restart_catches_up_the_closes_missed_while_down() -> None:
    store = stored(31)  # 10:00-10:30: the 15m bars of 10:00 and 10:15 are closed, 10:30 forming
    marks = Marks()
    marks.rows[(BINANCE.id, M15)] = B15.end
    runs = Runs()
    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=runs, watermarks=marks)
    d.add_lane(BINANCE.key)
    assert d.catch_up_all(T0 + timedelta(minutes=31)) == 1
    assert d.pending(BINANCE.key) == [(M15, B15_NEXT)]
    ran = d.run_due(BINANCE.key, T0 + timedelta(minutes=33))
    assert [(b.timeframe, b.as_of) for b in ran] == [(M15, B15_NEXT.end)]
    assert marks.rows[(BINANCE.id, M15)] == B15_NEXT.end
    # Another restart finds nothing to do.
    d2 = BarCloseDispatcher(store, settings=AnalysisSettings, run=runs, watermarks=marks)
    d2.add_lane(BINANCE.key)
    assert d2.catch_up_all(T0 + timedelta(minutes=40)) == 0


def test_a_fresh_watermark_table_queues_the_newest_closed_bar_of_each_timeframe() -> None:
    store = stored(61)  # the 1h bucket 10:00-11:00 closed with its last minute at 10:59... 61 bars
    d = BarCloseDispatcher(store, settings=AnalysisSettings, watermarks=Marks())
    d.add_lane(BINANCE.key)
    assert d.catch_up_all(T0 + timedelta(hours=1, minutes=2)) == 2
    assert [tf for tf, _ in d.pending(BINANCE.key)] == [M15, H1]


def test_a_failed_run_is_queued_again_a_few_times() -> None:
    store = stored(31)
    marks = Marks()
    calls: list[BarClose] = []

    def run(bar: BarClose) -> object:
        calls.append(bar)
        raise RuntimeError("boom")

    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=run, watermarks=marks)
    d.add_lane(BINANCE.key)
    d.submit(BINANCE.key, [(M15, B15_NEXT)], T0)
    now = T0 + 10 * SECOND
    for _ in range(6):
        d.run_due(BINANCE.key, now)
        now += timedelta(minutes=2)
    assert len(calls) == 3  # the first run and two retries, then it is given up
    assert marks.rows == {}


def test_when_settings_fail_to_load_the_due_bars_stay_queued(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fail = [True]

    def settings() -> AnalysisSettings:
        if fail[0]:
            raise ConnectionError("db blip")
        return AnalysisSettings()

    runs = Runs()
    d = BarCloseDispatcher(MemoryCandleStore(), settings=settings, run=runs)
    d.add_lane(BINANCE.key)
    d.submit(BINANCE.key, [(M15, B15)], T0, revised=[(H1, B1H)])
    with caplog.at_level(logging.ERROR):
        assert d.run_due(BINANCE.key, T0 + 10 * SECOND) == []
    assert "Could not load settings" in caplog.text
    assert d.pending(BINANCE.key) == [(M15, B15), (H1, B1H)]
    fail[0] = False
    assert len(d.run_due(BINANCE.key, T0 + 80 * SECOND)) == 2


def test_lane_skip_warnings_are_filtered() -> None:
    f = _LaneSkipFilter()

    def record(job: str) -> logging.LogRecord:
        return logging.LogRecord(
            "apscheduler.scheduler",
            logging.WARNING,
            "x",
            1,
            'Execution of job "%s" skipped: maximum number of running instances reached (%d)',
            (job, 1),
            None,
        )

    assert not f.filter(record("dispatch:BTCUSDT@binance-spot (trigger: interval[0:00:05])"))
    assert f.filter(record("live:BTCUSDT@binance-spot (trigger: cron)"))


def test_dropped_bars(caplog: pytest.LogCaptureFixture) -> None:
    d, runs = make()
    d.add_lane(BITSTAMP.key)
    assert d.submit("UNKNOWN", [(M15, B15)], T0) == 0
    d.submit(BITSTAMP.key, [(M15, B15)], T0)
    assert d.run_due(BITSTAMP.key, T0 + 10 * SECOND) == []  # not watched
    settings = AnalysisSettings()
    settings.data.timeframes = [Timeframe.H4]
    narrow = BarCloseDispatcher(MemoryCandleStore(), settings=lambda: settings, run=runs)
    narrow.add_lane(BINANCE.key)
    narrow.submit(BINANCE.key, [(M15, B15)], T0)
    assert narrow.run_due(BINANCE.key, T0 + timedelta(minutes=1)) == []
    assert runs.bars == []


def test_a_failing_run_is_logged_and_the_next_one_runs(caplog: pytest.LogCaptureFixture) -> None:
    seen: list[BarClose] = []

    def run(bar: BarClose) -> object:
        seen.append(bar)
        if len(seen) == 1:
            raise RuntimeError("boom")
        return bar

    d, _ = make(run)
    d.submit(BINANCE.key, [(M15, B15), (H1, B1H)], T0)
    with caplog.at_level(logging.ERROR):
        ran = d.run_due(BINANCE.key, T0 + 10 * SECOND)
    assert len(seen) == 2
    assert [b.timeframe for b in ran] == [H1]
    assert "Pipeline failed" in caplog.text
    assert d.pending(BINANCE.key) == []


def test_a_lane_never_runs_twice_at_once() -> None:
    entered, release = threading.Event(), threading.Event()

    def run(bar: BarClose) -> object:
        if bar.instrument == BINANCE.key:
            entered.set()
            release.wait(5)
        return bar

    d, _ = make(run)
    d.add_lane(BYBIT.key)
    d.submit(BINANCE.key, [(M15, B15)], T0)
    d.submit(BYBIT.key, [(M15, B15)], T0)
    worker = threading.Thread(target=d.run_due, args=(BINANCE.key, T0 + 10 * SECOND))
    worker.start()
    assert entered.wait(5)
    assert d.run_due(BINANCE.key, T0 + 10 * SECOND) == []
    assert len(d.run_due(BYBIT.key, T0 + 10 * SECOND)) == 1
    release.set()
    worker.join(5)


def test_submit_result_takes_closed_and_revised_bars_of_the_instrument_and_its_peers() -> None:
    d, _ = make()
    d.add_lane(BYBIT.key)
    own = {
        M15: BarChanges(closed=(B15,), revised=(), forming=(B15_NEXT,)),
        H1: BarChanges(forming=(B1H,)),
    }
    peer = PeerUpdate(BYBIT.key, (T0,), {M15: BarChanges(revised=(B15,))})
    result = IngestResult(BINANCE.key, 1, (), (), T0, own, (peer,))
    assert d.submit_result(result, T0) == 2
    assert d.pending(BINANCE.key) == [(M15, B15)]
    assert d.pending(BYBIT.key) == [(M15, B15)]
