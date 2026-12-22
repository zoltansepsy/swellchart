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
        self.revisions: dict[tuple[int, Timeframe], datetime] = {}

    def load(self) -> dict[tuple[int, Timeframe], datetime]:
        return dict(self.rows)

    def save(self, instrument_id: int, tf: Timeframe, as_of: datetime, now: datetime) -> None:
        key = (instrument_id, tf)
        self.rows[key] = max(as_of, self.rows.get(key, as_of))

    def load_revisions(self) -> dict[tuple[int, Timeframe], datetime]:
        return dict(self.revisions)

    def save_revision(
        self, instrument_id: int, tf: Timeframe, revised_from: datetime, now: datetime
    ) -> None:
        key = (instrument_id, tf)
        self.revisions[key] = min(revised_from, self.revisions.get(key, revised_from))

    def clear_revision(
        self, instrument_id: int, tf: Timeframe, ran: datetime, now: datetime
    ) -> None:
        if self.revisions.get((instrument_id, tf)) == ran:
            del self.revisions[(instrument_id, tf)]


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


def test_a_failed_run_is_queued_again_with_a_backoff_and_never_given_up() -> None:
    store = stored(31)
    marks = Marks()
    calls: list[BarClose] = []

    def run(bar: BarClose) -> object:
        calls.append(bar)
        raise RuntimeError("boom")

    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=run, watermarks=marks)
    d.add_lane(BINANCE.key)
    d.submit(BINANCE.key, [(M15, B15_NEXT)], T0)
    t = T0 + 10 * SECOND
    d.run_due(BINANCE.key, t)
    assert len(calls) == 1
    assert d.catch_up_all(t + 30 * SECOND) == 0  # waiting out the first minute
    assert d.catch_up_all(t + 61 * SECOND) == 1
    d.run_due(BINANCE.key, t + 62 * SECOND)
    assert len(calls) == 2
    assert d.catch_up_all(t + timedelta(minutes=5)) == 0  # 5 minutes after the second failure
    for minutes in (7, 23, 85, 150, 400):
        d.catch_up_all(t + timedelta(minutes=minutes))
        d.run_due(BINANCE.key, t + timedelta(minutes=minutes, seconds=1))
    assert len(calls) == 7
    assert marks.rows == {}


def test_a_failed_run_survives_a_catch_up_that_fails_in_the_same_blip() -> None:
    store = stored(31)
    marks = Marks()
    down = [True]
    calls: list[BarClose] = []

    class Flaky(MemoryCandleStore):
        def instruments(self):  # type: ignore[no-untyped-def]
            if down[0]:
                raise ConnectionError("pool timeout")
            return super().instruments()

    flaky = Flaky()
    flaky.bars = store.bars

    fail_run = [False]

    def run(bar: BarClose) -> object:
        calls.append(bar)
        if fail_run[0]:
            raise ConnectionError("pool timeout")
        return bar

    d = BarCloseDispatcher(flaky, settings=AnalysisSettings, run=run, watermarks=marks)
    d.add_lane(BINANCE.key)
    d.submit(BINANCE.key, [(M15, B15_NEXT)], T0)
    # run_due cannot read the instruments: the bar stays queued.
    assert d.run_due(BINANCE.key, T0 + 10 * SECOND) == []
    assert d.pending(BINANCE.key) == [(M15, B15_NEXT)]
    down[0] = False
    # Now the run itself fails (the blip is not over for the pipeline's own connection).
    fail_run[0] = True
    d.run_due(BINANCE.key, T0 + 80 * SECOND)
    fail_run[0] = False
    assert d.pending(BINANCE.key) == []  # off the queue, but remembered
    down[0] = True
    assert d.catch_up_all(T0 + timedelta(minutes=3)) == 0  # fails inside, logged per lane
    down[0] = False
    assert d.catch_up_all(T0 + timedelta(minutes=8)) == 1
    ran = d.run_due(BINANCE.key, T0 + timedelta(minutes=8, seconds=1))
    assert [b.as_of for b in ran] == [B15_NEXT.end]
    assert marks.rows[(BINANCE.id, M15)] == B15_NEXT.end


def test_a_four_minute_outage_is_caught_up_afterwards() -> None:
    store = stored(31)
    marks = Marks()
    outage_until = T0 + timedelta(minutes=4)
    clock = [T0]
    ran: list[BarClose] = []

    def run(bar: BarClose) -> object:
        if clock[0] < outage_until:
            raise ConnectionError("db down")
        ran.append(bar)
        return bar

    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=run, watermarks=marks)
    d.add_lane(BINANCE.key)
    d.submit(BINANCE.key, [(M15, B15_NEXT)], T0)
    for second in range(10, 25 * 60, 5):  # the dispatch tick, and the catch-up every 5 minutes
        clock[0] = T0 + timedelta(seconds=second)
        if second % 300 == 0:
            d.catch_up_all(clock[0])
        d.run_due(BINANCE.key, clock[0])
    assert [b.as_of for b in ran] == [B15_NEXT.end]
    assert marks.rows[(BINANCE.id, M15)] == B15_NEXT.end


def test_a_pending_revision_survives_a_restart_and_a_failed_run() -> None:
    store = stored(31)
    marks = Marks()
    marks.rows[(BINANCE.id, M15)] = B15_NEXT.end
    runs = Runs()
    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=runs, watermarks=marks)
    d.add_lane(BINANCE.key)
    d.submit(BINANCE.key, [], T0, revised=[(M15, B15)])
    assert marks.revisions == {(BINANCE.id, M15): B15.end}
    # The worker restarts before it ran.
    d2 = BarCloseDispatcher(store, settings=AnalysisSettings, run=runs, watermarks=marks)
    d2.add_lane(BINANCE.key)
    assert d2.catch_up_all(T0 + timedelta(minutes=1)) == 1
    assert d2.pending(BINANCE.key) == [(M15, B15)]
    # A failed revision run is remembered and retried after its backoff.
    fail = [True]
    calls: list[BarClose] = []

    def run(bar: BarClose) -> object:
        calls.append(bar)
        if fail[0]:
            raise RuntimeError("boom")
        return bar

    d3 = BarCloseDispatcher(store, settings=AnalysisSettings, run=run, watermarks=marks)
    d3.add_lane(BINANCE.key)
    d3.catch_up_all(T0)
    d3.run_due(BINANCE.key, T0 + timedelta(minutes=2))
    assert marks.revisions == {(BINANCE.id, M15): B15.end}
    fail[0] = False
    assert d3.catch_up_all(T0 + timedelta(minutes=2, seconds=30)) == 0
    assert d3.catch_up_all(T0 + timedelta(minutes=4)) == 1
    d3.run_due(BINANCE.key, T0 + timedelta(minutes=4, seconds=1))
    assert [b.as_of for b in calls] == [B15.end, B15.end]
    assert marks.revisions == {}


def test_a_burst_of_revisions_ends_at_the_newest_as_of() -> None:
    d, runs = make()
    d.submit(BINANCE.key, [(M15, B15_NEXT)], T0)
    d.run_due(BINANCE.key, T0 + 10 * SECOND)
    d.submit(BINANCE.key, [], T0 + 60 * SECOND, revised=[(M15, B15)])
    d.run_due(BINANCE.key, T0 + 80 * SECOND)
    assert [b.as_of for b in runs.bars] == [B15_NEXT.end, B15.end]
    assert d.pending(BINANCE.key) == [(M15, B15_NEXT)]
    d.run_due(BINANCE.key, T0 + 85 * SECOND)
    assert [b.as_of for b in runs.bars] == [B15_NEXT.end, B15.end, B15_NEXT.end]
    assert d.pending(BINANCE.key) == []


def test_catch_up_all_logs_a_failing_lane_and_goes_on(caplog: pytest.LogCaptureFixture) -> None:
    store = stored(31)

    class Bad(MemoryCandleStore):
        def latest_bar(self, instrument_id, tf):  # type: ignore[no-untyped-def]
            if instrument_id == BYBIT.id:
                raise ConnectionError("boom")
            return super().latest_bar(instrument_id, tf)

    bad = Bad()
    bad.bars = store.bars
    d = BarCloseDispatcher(bad, settings=AnalysisSettings, watermarks=Marks())
    d.add_lane(BINANCE.key)
    d.add_lane(BYBIT.key)
    with caplog.at_level(logging.ERROR):
        assert d.catch_up_all(T0 + timedelta(minutes=31)) == 1
    assert BYBIT.key in caplog.text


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


# Follow-ups of the round-3 review ----------------------------------------------------------

B15_1045 = bucket(T0 + timedelta(minutes=45), M15)  # 10:45-11:00
B15_1030 = bucket(T0 + timedelta(minutes=30), M15)
B15_1100 = bucket(T0 + timedelta(minutes=60), M15)


def as_ofs(runs: list[BarClose], tf: Timeframe = M15) -> list[datetime]:
    return [b.as_of for b in runs if b.timeframe is tf]


def _run_all(d: BarCloseDispatcher, start: datetime, steps: int = 40) -> None:
    for i in range(steps):
        d.run_due(BINANCE.key, start + i * 5 * SECOND)


def test_a_batch_with_a_revision_and_a_newer_close_ends_on_the_newer_close() -> None:
    d, runs = make()
    d.submit(BINANCE.key, [(M15, B15_1045)], T0)
    d.run_due(BINANCE.key, T0 + 10 * SECOND)
    t = T0 + timedelta(minutes=60)
    d.submit(BINANCE.key, [(M15, B15_1100)], t, revised=[(M15, B15_1030)])
    _run_all(d, t + 10 * SECOND)
    assert as_ofs(runs.bars) == [B15_1045.end, B15_1030.end, B15_1100.end]


def test_after_a_restart_a_pending_revision_and_a_close_end_on_the_close() -> None:
    marks = Marks()
    marks.rows[(BINANCE.id, M15)] = B15_1045.end
    marks.revisions[(BINANCE.id, M15)] = B15.end
    store = stored(76)
    runs = Runs()
    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=runs, watermarks=marks)
    d.add_lane(BINANCE.key)
    d.catch_up_all(T0 + timedelta(minutes=76))
    _run_all(d, T0 + timedelta(minutes=78))
    assert as_ofs(runs.bars) == [B15.end, B15_1100.end]


def test_a_failed_rerun_of_the_newest_bar_is_retried_under_the_backoff() -> None:
    store = stored(76)
    marks = Marks()
    fail_at: list[datetime] = []
    calls: list[datetime] = []

    def run(bar: BarClose) -> object:
        if bar.timeframe is M15:
            calls.append(bar.as_of)
            if bar.as_of in fail_at:
                raise RuntimeError("boom")
        return bar

    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=run, watermarks=marks)
    d.add_lane(BINANCE.key)
    t = T0 + timedelta(minutes=76)
    d.submit(BINANCE.key, [(M15, B15_1100)], t)
    d.run_due(BINANCE.key, t + 10 * SECOND)
    d.submit(BINANCE.key, [], t + 20 * SECOND, revised=[(M15, B15)])
    fail_at.append(B15_1100.end)
    d.run_due(BINANCE.key, t + 40 * SECOND)  # the revision runs; its re-run of 11:15 is queued
    d.run_due(BINANCE.key, t + 45 * SECOND)  # the re-run fails
    assert calls == [B15_1100.end, B15.end, B15_1100.end]
    d.catch_up_all(t + 75 * SECOND)  # waiting out the first minute
    assert (M15, B15_1100) not in d.pending(BINANCE.key)
    fail_at.clear()
    d.catch_up_all(t + 6 * 60 * SECOND)
    assert (M15, B15_1100) in d.pending(BINANCE.key)
    d.run_due(BINANCE.key, t + 6 * 60 * SECOND)
    assert calls[-1] == B15_1100.end
    assert len(calls) == 4


def test_an_older_persisted_revision_waiting_out_its_backoff_is_not_replaced() -> None:
    store = stored(31)
    marks = Marks()
    marks.rows[(BINANCE.id, M15)] = B15_NEXT.end
    fail = [True]

    def run(bar: BarClose) -> object:
        if fail[0] and bar.as_of == B15.end:
            raise RuntimeError("boom")
        return bar

    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=run, watermarks=marks)
    d.add_lane(BINANCE.key)
    d.submit(BINANCE.key, [], T0, revised=[(M15, B15)])
    d.run_due(BINANCE.key, T0 + 10 * SECOND)  # fails: off the queue, remembered
    assert d.submit(BINANCE.key, [], T0 + 20 * SECOND, revised=[(M15, B15_NEXT)]) == 0
    assert marks.revisions == {(BINANCE.id, M15): B15.end}
    fail[0] = False
    assert d.catch_up_all(T0 + timedelta(minutes=2)) >= 1
    ran = d.run_due(BINANCE.key, T0 + timedelta(minutes=2, seconds=1))
    assert B15.end in as_ofs(ran)
    assert marks.revisions == {}


def test_a_revision_arriving_during_another_revisions_run_is_kept() -> None:
    store = stored(31)
    marks = Marks()
    marks.rows[(BINANCE.id, M15)] = B15_NEXT.end
    holder: list[BarCloseDispatcher] = []

    def run(bar: BarClose) -> object:
        if bar.as_of == B15_NEXT.end and not bar.results:
            bar.results["x"] = 1
            holder[0].submit(BINANCE.key, [], T0 + 70 * SECOND, revised=[(M15, B15)])
        return bar

    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=run, watermarks=marks)
    holder.append(d)
    d.add_lane(BINANCE.key)
    d.submit(BINANCE.key, [], T0, revised=[(M15, B15_NEXT)])
    d.run_due(BINANCE.key, T0 + 80 * SECOND)
    assert marks.revisions == {(BINANCE.id, M15): B15.end}  # the finished run cleared only its own
    d2 = BarCloseDispatcher(store, settings=AnalysisSettings, watermarks=marks)
    d2.add_lane(BINANCE.key)
    assert d2.catch_up_all(T0 + timedelta(minutes=5)) >= 1


def test_catch_up_does_not_queue_a_bar_that_is_running() -> None:
    store = stored(31)
    marks = Marks()
    seen: list[datetime] = []
    holder: list[BarCloseDispatcher] = []

    def run(bar: BarClose) -> object:
        seen.append(bar.as_of)
        if len(seen) == 1:
            holder[0].catch_up_all(T0 + timedelta(minutes=40))  # the 5-minute job, mid-run
        return bar

    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=run, watermarks=marks)
    holder.append(d)
    d.add_lane(BINANCE.key)
    d.submit(BINANCE.key, [(M15, B15_NEXT)], T0)
    d.run_due(BINANCE.key, T0 + 10 * SECOND)
    assert d.pending(BINANCE.key) == []
    _run_all(d, T0 + timedelta(minutes=45))
    assert seen == [B15_NEXT.end]


def test_a_success_resets_the_lanes_other_backoffs_and_forgets_older_failures() -> None:
    store = stored(61)
    marks = Marks()
    fail = {B15_1030.end: True, H1_END: True}
    calls: list[tuple[Timeframe, datetime]] = []

    def run(bar: BarClose) -> object:
        calls.append((bar.timeframe, bar.as_of))
        if fail.get(bar.as_of) and bar.timeframe in (M15, H1):
            raise RuntimeError("boom")
        return bar

    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=run, watermarks=marks)
    d.add_lane(BINANCE.key)
    t = T0 + timedelta(minutes=31)
    d.submit(BINANCE.key, [(M15, B15_1030), (H1, B1H)], t)
    d.run_due(BINANCE.key, t + 10 * SECOND)
    assert (BINANCE.key, M15, B15_1030.end) in d._failures
    fail.clear()
    # A newer 15m close succeeds: the older failure is obsolete, the 1h one may retry at once.
    d.submit(BINANCE.key, [(M15, B15_1100)], t + 30 * SECOND)
    d.run_due(BINANCE.key, t + 45 * SECOND)
    assert (BINANCE.key, M15, B15_1030.end) not in d._failures
    assert d.catch_up_all(t + 50 * SECOND) >= 1  # the 1h bar is no longer waiting out its backoff


H1_END = B1H.end


def test_a_newer_revision_queued_during_an_older_ones_run_is_saved() -> None:
    store = stored(31)
    marks = Marks()
    marks.rows[(BINANCE.id, M15)] = B15_NEXT.end
    holder: list[BarCloseDispatcher] = []
    first = [True]

    def run(bar: BarClose) -> object:
        if bar.as_of == B15.end and first[0]:
            first[0] = False
            holder[0].submit(BINANCE.key, [], T0 + 70 * SECOND, revised=[(M15, B15_NEXT)])
        return bar

    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=run, watermarks=marks)
    holder.append(d)
    d.add_lane(BINANCE.key)
    d.submit(BINANCE.key, [], T0, revised=[(M15, B15)])
    d.run_due(BINANCE.key, T0 + 60 * SECOND)
    assert (M15, B15_NEXT) in d.pending(BINANCE.key)
    assert marks.revisions == {(BINANCE.id, M15): B15_NEXT.end}
    d2 = BarCloseDispatcher(store, settings=AnalysisSettings, watermarks=marks)
    d2.add_lane(BINANCE.key)
    d2.catch_up_all(T0 + timedelta(minutes=5))
    assert (M15, B15_NEXT) in d2.pending(BINANCE.key)


def test_a_bar_that_keeps_failing_keeps_its_backoff() -> None:
    store = stored(61)
    marks = Marks()
    h1_runs: list[datetime] = []

    def run(bar: BarClose) -> object:
        if bar.timeframe is H1:
            h1_runs.append(bar.as_of)
            raise RuntimeError("always")
        return bar

    d = BarCloseDispatcher(store, settings=AnalysisSettings, run=run, watermarks=marks)
    d.add_lane(BINANCE.key)
    t = T0 + timedelta(minutes=61)
    d.submit(BINANCE.key, [(H1, B1H)], t)
    d.run_due(BINANCE.key, t + 10 * SECOND)  # fails (1st): not before +1 min
    n = 0
    clock = t + 20 * SECOND
    for i in range(12):  # a 15m close succeeds every 15 minutes, a catch-up every 5
        n += 1
        d.submit(BINANCE.key, [(M15, bucket(T0 + timedelta(minutes=15 * (4 + i)), M15))], clock)
        clock += timedelta(minutes=5)
        d.run_due(BINANCE.key, clock)
        d.catch_up_all(clock)
        clock += timedelta(seconds=30)
        d.run_due(BINANCE.key, clock)
    # With one reset the 1h bar is retried a few times, not after every success.
    assert len(h1_runs) < 1 + n
    assert d._failures[(BINANCE.key, H1, B1H.end)][2] is True
