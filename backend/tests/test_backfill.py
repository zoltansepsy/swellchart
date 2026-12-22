from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from swellchart.data.backfill import BarBackfill, Progress, merged_progress, resume_point
from swellchart.data.exchanges import (
    FeedUnavailable,
    RetryingClient,
    bars_between,
    source_for,
)
from swellchart.data.frame import Instrument
from swellchart.data.resample import resample
from swellchart.data.service import CandleService
from swellchart.domain import Timeframe
from swellchart.settings import AnalysisSettings
from tests.crypto_fakes import FakeExchange, MemoryProgressStore
from tests.data_fakes import (
    BINANCE,
    BITSTAMP,
    BYBIT,
    INSTRUMENTS,
    MemoryCandleStore,
    flat_bars,
    minute_bars,
)

MIN = timedelta(minutes=1)
DAY = timedelta(days=1)
THU = datetime(2026, 12, 3, tzinfo=UTC)
END = datetime(2026, 12, 21, tzinfo=UTC)  # a Monday, 2.5+ weeks after THU
NOW = END + timedelta(hours=1)
UPDATED = datetime(2026, 12, 1, tzinfo=UTC)


def rig(ex: FakeExchange, key: str = BINANCE.key):  # type: ignore[no-untyped-def]
    store = MemoryCandleStore()
    progress = MemoryProgressStore()
    service = CandleService(store, AnalysisSettings().data)
    backfill = BarBackfill(service, progress, INSTRUMENTS, clock=lambda: NOW)
    source = source_for(key)
    client = RetryingClient(ex, attempts=2, sleep=lambda s: None)

    def fetch(lo: datetime, hi: datetime) -> pl.DataFrame:
        return bars_between(client, source, lo, hi, now=NOW)

    return store, progress, service, backfill, source, fetch


def progress_row(start: datetime, done: datetime) -> Progress:
    return Progress(1, Timeframe.M1, start, done, UPDATED)


def test_resume_point_cases() -> None:
    a, b, c = THU, THU + 7 * DAY, THU + 14 * DAY
    row = progress_row(b, c)
    assert resume_point(None, a, restart=False) == a
    assert resume_point(row, b + DAY, restart=False) == c
    assert resume_point(row, a, restart=False) == a
    assert resume_point(row, c + DAY, restart=False) == c + DAY
    assert resume_point(row, b + DAY, restart=True) == b + DAY


def test_merged_progress_cases() -> None:
    a, b, c, d = (THU + i * 7 * DAY for i in range(4))
    row = progress_row(b, c)
    assert merged_progress(None, a, b) == (a, b)
    assert merged_progress(row, b, d) == (b, d)  # overlapping
    assert merged_progress(row, a, b) == (a, c)  # touching
    assert merged_progress(row, a, a + DAY) == (a, a + DAY)  # disjoint, earlier
    assert merged_progress(row, d, d + DAY) is None  # disjoint, later
    assert merged_progress(row, b + DAY, b + 2 * DAY) == (b, c)  # never shrinks


def test_two_and_a_half_weeks_are_stored_once_and_resampled() -> None:
    n = int((END - THU) / MIN)
    ex = FakeExchange(flat_bars(THU, n + 90))
    store, progress, _, backfill, source, fetch = rig(ex)
    report = backfill.run(BINANCE, source.tf, fetch, start=THU, end=END, chunk=source.chunk)
    frame = store.frame(BINANCE, Timeframe.M1)
    assert frame.height == n
    assert frame["ts_open"].n_unique() == n
    for tf in (Timeframe.H1, Timeframe.D1, Timeframe.W1):
        lo = frame["ts_open"].min()
        assert (
            store.frame(BINANCE, tf)
            .filter(pl.col("ts_open") >= lo.replace(minute=0, second=0))
            .height
            > 0
        )
    h1 = resample(frame.filter(pl.col("ts_open") < THU + 5 * DAY), Timeframe.H1)
    stored_h1 = store.frame(BINANCE, Timeframe.H1).filter(pl.col("ts_open") < THU + 5 * DAY)
    assert stored_h1.equals(h1)
    assert progress.rows[(BINANCE.id, Timeframe.M1)].done_until == END
    assert [c.start.weekday() for c in report.chunks[1:]] == [0] * (len(report.chunks) - 1)
    assert report.stored == n


def test_resume_after_an_interruption(caplog: pytest.LogCaptureFixture) -> None:
    n = int((END - THU) / MIN)
    ex = FakeExchange(flat_bars(THU, n + 90))
    store, progress, _, backfill, source, fetch = rig(ex)
    # One request per step (a week is 10080 bars: 11 pages) - find the request count of 2 steps.
    steps = [THU, datetime(2026, 12, 7, tzinfo=UTC), datetime(2026, 12, 14, tzinfo=UTC)]
    probe = FakeExchange(flat_bars(THU, n + 90))
    rig(probe)[3].run(
        BINANCE, source.tf, rig(probe)[5], start=THU, end=steps[1], chunk=source.chunk
    )
    ex.fail_after = len(probe.requests) + 5  # dies inside the second step
    with pytest.raises(FeedUnavailable):
        backfill.run(BINANCE, source.tf, fetch, start=THU, end=END, chunk=source.chunk)
    assert progress.rows[(BINANCE.id, Timeframe.M1)].done_until == steps[1]
    ex.fail_after = None
    ex.requests.clear()
    with caplog.at_level("INFO"):
        backfill.run(BINANCE, source.tf, fetch, start=THU, end=END, chunk=source.chunk)
    assert "resuming at" in caplog.text
    assert ex.requests[0][1] == steps[1]
    frame = store.frame(BINANCE, Timeframe.M1)
    assert frame["ts_open"].to_list() == [THU + i * MIN for i in range(n)]
    assert progress.rows[(BINANCE.id, Timeframe.M1)].done_until == END


def test_restart_fetches_again_and_progress_does_not_shrink() -> None:
    ex = FakeExchange(flat_bars(THU, 20_000))
    _, progress, _, backfill, source, fetch = rig(ex)
    end = THU + 10 * DAY
    backfill.run(BINANCE, source.tf, fetch, start=THU, end=end, chunk=source.chunk)
    ex.requests.clear()
    backfill.run(
        BINANCE, source.tf, fetch, start=THU, end=THU + 3 * DAY, chunk=source.chunk, restart=True
    )
    assert ex.requests[0][1] == THU
    row = progress.rows[(BINANCE.id, Timeframe.M1)]
    assert (row.start_at, row.done_until) == (THU, end)


def test_up_to_date_makes_no_request() -> None:
    ex = FakeExchange(flat_bars(THU, 20_000))
    _, _, _, backfill, source, fetch = rig(ex)
    end = THU + 5 * DAY
    backfill.run(BINANCE, source.tf, fetch, start=THU, end=end, chunk=source.chunk)
    ex.requests.clear()
    report = backfill.run(BINANCE, source.tf, fetch, start=THU, end=end, chunk=source.chunk)
    assert ex.requests == []
    assert report.chunks == ()


def test_the_one_refetch() -> None:
    hole = THU + 100 * MIN
    ex = FakeExchange(flat_bars(THU, 5000))
    ex.hidden_once = {hole}
    store, _, _service, backfill, source, fetch = rig(ex)
    end = THU + 4000 * MIN

    def refetch(inst, lo, hi):  # type: ignore[no-untyped-def]
        return bars_between(ex, source, lo, hi, now=NOW)

    backfill.run(BINANCE, source.tf, fetch, start=THU, end=end, chunk=source.chunk, refetch=refetch)
    assert hole in store.frame(BINANCE, Timeframe.M1)["ts_open"].to_list()
    assert not store.holes.get(BINANCE.id)

    # A minute the exchange never has is recorded after exactly one re-fetch request for it.
    data = flat_bars(THU, 5000).filter(pl.col("ts_open") != hole)
    ex2 = FakeExchange(data)
    store2, _, _, backfill2, source2, fetch2 = rig(ex2)

    def refetch2(inst, lo, hi):  # type: ignore[no-untyped-def]
        return bars_between(ex2, source2, lo, hi, now=NOW)

    report = backfill2.run(
        BINANCE, source2.tf, fetch2, start=THU, end=end, chunk=source2.chunk, refetch=refetch2
    )
    assert store2.holes[BINANCE.id] == {hole}
    assert [r for r in ex2.requests if r[1] == hole] == [(source2.symbol, hole, 1)]
    assert sum(c.holes for c in report.chunks) == 1

    # --no-repair records nothing.
    store3, _, _, backfill3, source3, fetch3 = rig(FakeExchange(data))
    backfill3.run(BINANCE, source3.tf, fetch3, start=THU, end=end, chunk=source3.chunk)
    assert not store3.holes.get(BINANCE.id)


def test_peer_spike_flags_rebuild_the_peer() -> None:
    start = THU
    rows = [(100.0, 100.5, 99.5, 100.0)] * 120
    rows[37] = (100.0, 115.0, 100.0, 100.0)
    binance = FakeExchange(minute_bars(start, rows))
    store, _, _, backfill, bsource, bfetch = rig(binance)
    end = start + 120 * MIN
    backfill.run(BINANCE, bsource.tf, bfetch, start=start, end=end, chunk=bsource.chunk)
    assert not store.frame(BINANCE, Timeframe.M1)["is_spike"].any()
    assert (
        store.frame(BINANCE, Timeframe.M15).filter(pl.col("ts_open") == start + 30 * MIN)["h"][0]
        == 115.0
    )
    # Bybit arrives with a flat minute at the same time.
    bybit = FakeExchange(flat_bars(start, 120))
    service = CandleService(store, AnalysisSettings().data)
    progress = MemoryProgressStore()
    by = BarBackfill(service, progress, INSTRUMENTS, clock=lambda: NOW)
    ysource = source_for(BYBIT.key)
    report = by.run(
        BYBIT,
        ysource.tf,
        lambda lo, hi: bars_between(bybit, ysource, lo, hi, now=NOW),
        start=start,
        end=end,
        chunk=ysource.chunk,
    )
    binance_bar = store.frame(BINANCE, Timeframe.M1).filter(pl.col("ts_open") == start + 37 * MIN)
    assert binance_bar["is_spike"][0] is True
    assert (
        store.frame(BINANCE, Timeframe.M15).filter(pl.col("ts_open") == start + 30 * MIN)["h"][0]
        == 100.5
    )
    assert store.frame(BINANCE, Timeframe.H1).filter(pl.col("ts_open") == start)["h"][0] == 100.5
    assert report.chunks[0].rebuilt_peers == (BINANCE.key,)


def test_bitstamp_daily() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    data = flat_bars(start + 20 * DAY, 300, tf=Timeframe.D1)
    ex = FakeExchange(data, tf=Timeframe.D1, paging="window")
    store, progress, _, backfill, source, fetch = rig(ex, BITSTAMP.key)
    end = datetime(2026, 12, 1, tzinfo=UTC)
    report = backfill.run(BITSTAMP, source.tf, fetch, start=start, end=end, chunk=source.chunk)
    d1 = store.frame(BITSTAMP, Timeframe.D1)
    assert d1.height == 300
    assert store.frame(BITSTAMP, Timeframe.W1).height > 0
    assert not d1["is_spike"].any()
    assert not store.holes
    assert progress.rows[(BITSTAMP.id, Timeframe.D1)].done_until == end
    assert report.stored == d1.height


def test_every_step_runs_inside_the_guard_and_stamps_its_own_time() -> None:
    n = int((END - THU) / MIN)
    ex = FakeExchange(flat_bars(THU, n + 90))
    ticks = iter(NOW + timedelta(minutes=20 * i) for i in range(1000))
    clock = lambda: next(ticks)  # noqa: E731
    store = MemoryCandleStore()
    stamps: list[datetime] = []

    class Recording(MemoryProgressStore):
        def save_progress(
            self,
            instrument_id: int,
            tf: Timeframe,
            start_at: datetime,
            done_until: datetime,
            now: datetime,
        ) -> None:
            assert inside, "progress saved outside the guard"
            stamps.append(now)
            super().save_progress(instrument_id, tf, start_at, done_until, now)

    inside: list[int] = []
    entered: list[str] = []

    @contextmanager
    def guard(instrument: Instrument) -> Iterator[None]:
        entered.append(instrument.key)
        inside.append(1)
        try:
            yield
        finally:
            inside.pop()

    service = CandleService(store, AnalysisSettings().data)
    backfill = BarBackfill(service, Recording(), INSTRUMENTS, clock=clock, guard=guard)
    source = source_for(BINANCE.key)
    client = RetryingClient(ex, attempts=2, sleep=lambda s: None)

    def fetch(lo: datetime, hi: datetime) -> pl.DataFrame:
        assert inside, "bars fetched outside the guard"
        return bars_between(client, source, lo, hi, now=NOW)

    report = backfill.run(BINANCE, source.tf, fetch, start=THU, end=END, chunk=source.chunk)
    assert len(report.chunks) >= 3
    assert entered == [BINANCE.key] * len(report.chunks)
    assert not inside
    assert len(stamps) == len(report.chunks)
    assert stamps == sorted(set(stamps))  # a later time for every step, not the run's start
