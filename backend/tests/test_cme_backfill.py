from __future__ import annotations

import logging
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from swellchart.data.cme import CME_MBT, product_for
from swellchart.data.cme_costs import BudgetExceeded
from swellchart.data.cme_ingest import CmeBackfill, CmeIngest, WindowResult
from swellchart.data.databento_client import DatabentoUnavailable, RetryingDatabento
from swellchart.data.frame import Candle, Instrument
from swellchart.data.resample import resample
from swellchart.domain import CostOutcome, Timeframe
from tests.crypto_fakes import MemoryProgressStore
from tests.databento_fakes import (
    ES_END,
    ES_START,
    NOW,
    FakeDatabento,
    Rig,
    es_bars,
    es_client,
    rig,
)

ES = product_for("ES@cme-continuous")
BTC = product_for("BTC@cme-continuous")
M1 = Timeframe.M1
MINUTES = int((ES_END - ES_START) / timedelta(minutes=1))
WEEK2 = datetime(2026, 12, 14, tzinfo=UTC)  # the Monday inside the scenario


def backfill(r: Rig) -> tuple[CmeBackfill, MemoryProgressStore]:
    progress = MemoryProgressStore()
    return CmeBackfill(r.ingest, r.service, progress, r.candles, clock=lambda: NOW), progress


def test_a_full_run() -> None:
    r = rig(es_client())
    bf, progress = backfill(r)
    report = bf.run(ES, r.guard(), start=ES_START, end=ES_END)
    cont = r.by_key("ES@cme-continuous")
    assert [(c.start, c.end) for c in report.chunks] == [(ES_START, WEEK2), (WEEK2, ES_END)]
    bars = r.candles.frame(cont, M1)
    assert bars.height == MINUTES
    assert bars["ts_open"].n_unique() == MINUTES
    for name in ("ESZ2026@cme-future", "ESH2027@cme-future"):
        assert r.candles.frame(r.by_key(name), M1).height == MINUTES
    row = progress.progress(cont.id, M1)
    assert row is not None
    assert (row.start_at, row.done_until) == (ES_START, ES_END)
    for tf in (Timeframe.M15, Timeframe.H1, Timeframe.H4, Timeframe.D1, Timeframe.W1):
        assert r.candles.frame(cont, tf).equals(resample(bars, tf))
    assert len(r.cme.rolls(cont.id, ES_START, ES_END)) == 1
    assert sum(c.rolls for c in report.chunks) == 1


def test_resume_after_an_interruption(caplog: pytest.LogCaptureFixture) -> None:
    client = es_client()
    r = rig(client)
    bf, progress = backfill(r)
    cont = r.by_key("ES@cme-continuous")
    # Week 1 needs a definition request and an OHLCV request: fail from the third fetch on.
    client.fail_after = 2
    sleeps: list[float] = []
    flaky = RetryingDatabento(client, attempts=2, sleep=sleeps.append)
    guard = r.guard()
    guard._client = flaky  # the guard wraps the retrying client from outside
    with pytest.raises(DatabentoUnavailable):
        bf.run(ES, guard, start=ES_START, end=ES_END)
    row = progress.progress(cont.id, M1)
    assert row is not None
    assert row.done_until == WEEK2
    assert sleeps == [2.0]
    assert CostOutcome.FAILED in r.cme.outcomes()
    fetched_before = len(client.fetched())

    client.fail_after = None
    with caplog.at_level(logging.INFO):
        report = bf.run(ES, r.guard(), start=ES_START, end=ES_END)
    assert "resuming at" in caplog.text
    assert [(c.start, c.end) for c in report.chunks] == [(WEEK2, ES_END)]
    resumed = client.fetched()[fetched_before:]
    assert all(q.start >= WEEK2 for q in resumed)
    for name in ("ES@cme-continuous", "ESZ2026@cme-future", "ESH2027@cme-future"):
        frame = r.candles.frame(r.by_key(name), M1)
        assert frame.height == frame["ts_open"].n_unique()
    assert r.candles.frame(cont, M1).height == MINUTES
    assert len(r.cme.rolls(cont.id, ES_START, ES_END)) == 1
    row = progress.progress(cont.id, M1)
    assert row is not None
    assert row.done_until == ES_END


def test_a_second_run_is_up_to_date(caplog: pytest.LogCaptureFixture) -> None:
    client = es_client()
    r = rig(client)
    bf, _ = backfill(r)
    bf.run(ES, r.guard(), start=ES_START, end=ES_END)
    calls = len(client.requests)
    with caplog.at_level(logging.INFO):
        report = bf.run(ES, r.guard(), start=ES_START, end=ES_END)
    assert report.chunks == ()
    assert len(client.requests) == calls
    assert "up to date" in caplog.text
    assert bf.remaining(ES, start=ES_START, end=ES_END, restart=False) == []


def test_restart_fetches_again_without_shrinking_progress() -> None:
    client = es_client()
    r = rig(client)
    bf, progress = backfill(r)
    bf.run(ES, r.guard(), start=ES_START, end=ES_END)
    cont = r.by_key("ES@cme-continuous")
    before = r.candles.frame(cont, M1)
    fetches = len(client.fetched())
    bf.run(ES, r.guard(), start=ES_START, end=ES_END, restart=True)
    assert len(client.fetched()) > fetches
    assert client.fetched()[fetches].start == ES_START
    assert r.candles.frame(cont, M1).equals(before)
    row = progress.progress(cont.id, M1)
    assert row is not None
    assert (row.start_at, row.done_until) == (ES_START, ES_END)
    assert len(r.cme.rolls(cont.id, ES_START, ES_END)) == 1


def test_budget_exceeded_mid_run_then_resumed_with_a_larger_budget() -> None:
    client = es_client(cost_per_row=0.001)
    r = rig(client)
    bf, progress = backfill(r)
    cont = r.by_key("ES@cme-continuous")
    # Week 1 is 7 days of 2 symbols: about 20.2 USD; week 2 would add 5.8 more.
    guard = r.guard(budget=22.0)
    with pytest.raises(BudgetExceeded):
        bf.run(ES, guard, start=ES_START, end=ES_END)
    row = progress.progress(cont.id, M1)
    assert row is not None
    assert row.done_until == WEEK2
    assert r.cme.outcomes()[-1] is CostOutcome.REFUSED
    bf.run(ES, r.guard(budget=100.0), start=ES_START, end=ES_END)
    row = progress.progress(cont.id, M1)
    assert row is not None
    assert row.done_until == ES_END
    assert r.candles.frame(cont, M1).height == MINUTES


def test_a_product_starts_at_its_history_start() -> None:
    client = FakeDatabento(es_client().bars, es_client().definitions, available=NOW)
    r = rig(client)
    bf, _ = backfill(r)
    start = datetime(2017, 12, 1, tzinfo=UTC)
    assert bf.remaining(
        BTC, start=start, end=datetime(2017, 12, 20, tzinfo=UTC), restart=False
    ) == [(BTC.history_start, datetime(2017, 12, 20, tzinfo=UTC))]
    bf.run(BTC, r.guard(), start=start, end=datetime(2017, 12, 20, tzinfo=UTC))
    assert client.fetched()[0].start == BTC.history_start


def test_the_fill_in_symbol_is_requested_only_after_mbt_started() -> None:
    r = rig(es_client())
    bf, _ = backfill(r)
    lo = datetime(2021, 4, 26, tzinfo=UTC)
    hi = datetime(2021, 5, 10, tzinfo=UTC)
    first, second = bf.requests_for(BTC, lo, hi)
    assert first.symbols == ("BTC.v.0", "BTC.v.1")
    assert second.symbols == ("MBT.v.0",)
    assert second.start == CME_MBT.history_start
    assert len(bf.requests_for(BTC, lo, datetime(2021, 5, 1, tzinfo=UTC))) == 1
    assert len(bf.requests_for(ES, lo, hi)) == 1
    # The weekly windows: the first ends before MBT's start, the others do not.
    bf.run(BTC, r.guard(), start=datetime(2021, 4, 19, tzinfo=UTC), end=hi)
    asked = [(q.start, q.symbols) for q in (q for k, q in r.client.requests if k == "cost" and q)]
    assert [len(symbols) for _, symbols in asked] == [2, 3, 3]


def test_a_week_without_bars_advances_the_progress() -> None:
    r = rig(es_client())
    bf, progress = backfill(r)
    start = ES_END + timedelta(days=7)
    end = start + timedelta(days=7)
    report = bf.run(ES, r.guard(), start=start, end=end)
    cont = r.by_key("ES@cme-continuous")
    assert [c.stored for c in report.chunks] == [0, 0]
    assert r.candles.frame(cont, M1).is_empty()
    row = progress.progress(cont.id, M1)
    assert row is not None
    assert row.done_until == end


def test_an_earlier_backfill_does_not_buy_the_covered_range_again() -> None:
    client = es_client(cost_per_row=0.001)
    r = rig(client)
    bf, progress = backfill(r)
    bf.run(ES, r.guard(), start=WEEK2, end=ES_END)  # the second week alone
    one_week = sum(c["estimated_usd"] for c in r.cme.costs)
    assert one_week == pytest.approx(5.76 + 0.002, abs=0.01)
    assert bf.remaining(ES, start=ES_START, end=ES_END, restart=False) == [(ES_START, WEEK2)]
    client.requests.clear()
    guard = r.guard()
    report = bf.run(ES, guard, start=ES_START, end=ES_END)
    assert [(c.start, c.end) for c in report.chunks] == [(ES_START, WEEK2)]
    assert all(q.end <= WEEK2 for q in client.fetched())
    assert guard.spent_usd == pytest.approx(20.16, abs=0.01)
    cont = r.by_key("ES@cme-continuous")
    row = progress.progress(cont.id, M1)
    assert row is not None
    assert (row.start_at, row.done_until) == (ES_START, ES_END)
    assert r.candles.frame(cont, M1).height == MINUTES


def test_restart_still_fetches_the_covered_range() -> None:
    client = es_client()
    r = rig(client)
    bf, _ = backfill(r)
    bf.run(ES, r.guard(), start=WEEK2, end=ES_END)
    assert bf.remaining(ES, start=ES_START, end=ES_END, restart=True) == [(ES_START, ES_END)]


def test_a_roll_on_the_first_bar_survives_a_rerun_without_the_bar_before() -> None:
    roll_at = WEEK2  # Monday 00:00: the first bar of the second weekly window
    client = FakeDatabento(es_bars(roll_at=roll_at), es_client().definitions)
    r = rig(client)
    bf, _ = backfill(r)
    bf.run(ES, r.guard(), start=ES_START, end=ES_END)
    cont = r.by_key("ES@cme-continuous")
    assert [x.ts for x in r.cme.rolls(cont.id, ES_START, ES_END)] == [roll_at]
    # The previous week's 1m bars are gone (archived): the roll cannot be recomputed.
    old = r.candles.bars[(cont.id, M1)]
    r.candles.bars[(cont.id, M1)] = old.filter(pl.col("ts_open") >= roll_at)
    bf.run(ES, r.guard(), start=roll_at, end=ES_END, restart=True)
    assert [x.ts for x in r.cme.rolls(cont.id, ES_START, ES_END)] == [roll_at]


def test_every_step_holds_the_backfill_locks_and_stamps_its_own_time() -> None:
    r = rig(es_client())
    cont = r.by_key("ES@cme-continuous")
    ticks = iter(NOW + timedelta(minutes=20 * i) for i in range(1000))
    held: list[set[int]] = []
    inside: list[int] = []
    stamps: list[datetime] = []

    @contextmanager
    def hold(ids: Collection[int]) -> Iterator[None]:
        held.append(set(ids))
        inside.append(1)
        try:
            yield
        finally:
            inside.pop()

    class Recording(MemoryProgressStore):
        def save_progress(
            self,
            instrument_id: int,
            tf: Timeframe,
            start_at: datetime,
            done_until: datetime,
            now: datetime,
        ) -> None:
            assert inside, "progress saved outside the lock"
            stamps.append(now)
            super().save_progress(instrument_id, tf, start_at, done_until, now)

    real_window = r.ingest.window

    def window(*args: object, **kwargs: object) -> WindowResult:
        assert inside, "bars stored outside the lock"
        return real_window(*args, **kwargs)  # type: ignore[arg-type]

    r.ingest.window = window  # type: ignore[method-assign]
    bf = CmeBackfill(
        r.ingest,
        r.service,
        Recording(),
        r.candles,
        clock=lambda: next(ticks),
        hold_locks=hold,
    )
    report = bf.run(ES, r.guard(), start=ES_START, end=ES_END)
    assert len(report.chunks) == 2
    assert held[0] == {cont.id}  # no contract is stored yet
    contracts = {r.by_key(n).id for n in ("ESZ2026@cme-future", "ESH2027@cme-future")}
    assert held[1] == {cont.id} | contracts
    assert not inside
    assert len(stamps) == 2
    assert stamps[0] < stamps[1]  # a time per step, not the run's start


def test_the_bar_before_a_window_comes_from_the_archive_when_postgres_lacks_it() -> None:
    client = es_client()
    r = rig(client)
    cont = r.by_key("ES@cme-continuous")
    asked: list[tuple[str, datetime]] = []
    old = Candle(WEEK2 - timedelta(minutes=1), 1.0, 2.0, 0.5, 1.0, 1.0, "ESM2026", False)

    def before(inst: Instrument, ts: datetime) -> Candle | None:
        asked.append((inst.key, ts))
        return old

    ingest = CmeIngest(r.service, r.candles, r.cme, r.resolver, before=before)
    result = ingest.window(ES, WEEK2, ES_END, r.guard(), now=NOW, resample=False)
    assert asked == [(cont.key, WEEK2)]
    # The archived bar is a roll's "from" side: the first stored bar's contract differs.
    assert result.rolls
    assert result.rolls[0].from_contract == "ESM2026"
    # With a bar before the window in Postgres the archive is not asked.
    asked.clear()
    ingest.window(ES, ES_END, ES_END + timedelta(hours=1), r.guard(), now=NOW, resample=False)
    assert asked == []
