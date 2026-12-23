from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from swellchart.data.exchanges import FeedError, FeedUnavailable
from swellchart.data.frame import Instrument, empty_candles
from swellchart.data.quality import HoleRange
from swellchart.data.resample import resample
from swellchart.data.service import CandleService
from swellchart.data.timeframes import Bucket, bucket_start
from swellchart.domain import Timeframe
from swellchart.settings import AnalysisSettings, DataSettings
from tests.data_fakes import (
    BINANCE,
    BITSTAMP,
    BYBIT,
    CME_ES,
    T0,
    MemoryCandleStore,
    flat_bars,
    minute_bars,
)

MIN = timedelta(minutes=1)
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
SPIKE = (100.0, 115.0, 100.0, 101.0)


def service(data: DataSettings | None = None) -> tuple[CandleService, MemoryCandleStore]:
    store = MemoryCandleStore()
    return CandleService(store, data or AnalysisSettings().data), store


def with_spike_at(index: int, n: int) -> pl.DataFrame:
    rows = [(100.0, 100.5, 99.5, 100.0)] * n
    rows[index] = SPIKE
    return minute_bars(T0, rows)


def test_minute_by_minute_closes_the_15m_bar_on_its_last_minute() -> None:
    svc, store = service()
    rows = [(100 + i, 102 + i, 99 + i, 101 + i, 1.0) for i in range(15)]
    bars = minute_bars(T0, rows)
    for i in range(14):
        result = svc.ingest(BINANCE, bars.slice(i, 1), now=NOW)
        assert result.closed() == []
        assert result.changes[Timeframe.M15].forming == (Bucket(T0, T0 + 15 * MIN),)
    last = svc.ingest(BINANCE, bars.slice(14, 1), now=NOW)
    assert last.closed() == [(Timeframe.M15, Bucket(T0, T0 + 15 * MIN))]
    assert last.last_bar_close == T0 + 15 * MIN

    m15 = store.frame(BINANCE, Timeframe.M15).row(0, named=True)
    assert (m15["ts_open"], m15["o"], m15["h"], m15["l"], m15["c"], m15["v"]) == (
        T0, 100, 116, 99, 115, 15
    )  # fmt: skip
    h1 = store.frame(BINANCE, Timeframe.H1).row(0, named=True)
    assert (h1["ts_open"], h1["h"], h1["v"]) == (bucket_start(T0, Timeframe.H1), 116, 15)
    assert store.frame(BINANCE, Timeframe.W1).height == 1


def test_closes_come_out_ordered_by_end_then_timeframe() -> None:
    svc, _ = service()
    start = datetime(2026, 12, 21, 10, 45, tzinfo=UTC)
    result = svc.ingest(BINANCE, flat_bars(start, 15), now=NOW)
    assert [tf for tf, _ in result.closed()] == [Timeframe.M15, Timeframe.H1]


def test_rejected_bars_are_not_stored() -> None:
    svc, store = service()
    bars = minute_bars(T0, [(100, 101, 99, 100), (100, 99, 101, 100), (100, 101, 99, 100)])
    result = svc.ingest(BINANCE, bars, now=NOW)
    assert result.stored == 2
    assert [(r.ts_open, r.reason) for r in result.rejected] == [(T0 + MIN, "high_below_low")]
    assert store.frame(BINANCE, Timeframe.M1).height == 2


def test_nothing_valid_returns_an_empty_result() -> None:
    svc, store = service()
    result = svc.ingest(BINANCE, minute_bars(T0 + timedelta(days=1), [(1, 2, 1, 2)]), now=NOW)
    assert result.stored == 0
    assert result.last_bar_close is None
    assert result.closed() == []
    assert store.bars == {}


def test_a_spike_contradicted_by_the_peer_is_flagged_and_left_out_of_the_15m_bar() -> None:
    svc, store = service()
    svc.ingest(BYBIT, flat_bars(T0, 21, half_range=0.5), now=NOW)
    result = svc.ingest(BINANCE, with_spike_at(20, 21), now=NOW)
    assert result.spikes == (T0 + 20 * MIN,)
    assert store.frame(BINANCE, Timeframe.M1)["is_spike"].sum() == 1
    m15 = store.frame(BINANCE, Timeframe.M15).filter(pl.col("ts_open") == T0 + 15 * MIN)
    assert m15.row(0, named=True)["h"] == 100.5
    assert m15.row(0, named=True)["v"] == 6


def test_a_peer_that_confirms_the_spike_keeps_it_clean() -> None:
    svc, store = service()
    wide = [(100.0, 100.5, 99.5, 100.0)] * 20 + [(100.0, 120.0, 95.0, 101.0)]
    svc.ingest(BYBIT, minute_bars(T0, wide), now=NOW)
    result = svc.ingest(BINANCE, with_spike_at(20, 21), now=NOW)
    assert result.spikes == ()
    assert not store.frame(BINANCE, Timeframe.M1)["is_spike"].any()


def test_a_late_contradicting_peer_flags_the_spike_and_revises_the_bar() -> None:
    svc, store = service()
    first = svc.ingest(BINANCE, with_spike_at(20, 41), now=NOW)
    assert first.spikes == ()
    assert store.frame(BINANCE, Timeframe.M15).row(1, named=True)["h"] == 115

    result = svc.ingest(BYBIT, flat_bars(T0, 26), now=NOW)
    assert [u.instrument for u in result.rechecked] == [BINANCE.key]
    update = result.rechecked[0]
    assert update.minutes == (T0 + 20 * MIN,)
    assert update.changes[Timeframe.M15].revised == (Bucket(T0 + 15 * MIN, T0 + 30 * MIN),)
    assert store.frame(BINANCE, Timeframe.M1)["is_spike"].sum() == 1
    assert store.frame(BINANCE, Timeframe.M15).row(1, named=True)["h"] == 100.5


def test_a_late_confirming_peer_clears_the_flag() -> None:
    svc, store = service()
    svc.ingest(BYBIT, flat_bars(T0, 26), now=NOW)
    first = svc.ingest(BINANCE, with_spike_at(20, 41), now=NOW)
    assert first.spikes == (T0 + 20 * MIN,)

    confirm = minute_bars(T0 + 20 * MIN, [(100.0, 120.0, 95.0, 101.0)])
    result = svc.ingest(BYBIT, confirm, now=NOW)
    assert [u.instrument for u in result.rechecked] == [BINANCE.key]
    assert not store.frame(BINANCE, Timeframe.M1)["is_spike"].any()
    assert store.frame(BINANCE, Timeframe.M15).row(1, named=True)["h"] == 115
    assert result.rechecked[0].changes[Timeframe.M15].revised == (
        Bucket(T0 + 15 * MIN, T0 + 30 * MIN),
    )


def test_ingest_locks_the_instrument_and_its_dependents_in_id_order() -> None:
    svc, store = service()
    svc.ingest(BYBIT, flat_bars(T0, 1), now=NOW)
    assert store.locks[-1] == [1, 2, 4]
    svc.ingest(CME_ES, flat_bars(T0, 1), now=NOW)
    assert store.locks[-1] == [5]


# Holes ------------------------------------------------------------------------------------------


def with_gaps(*missing: int, n: int = 10) -> pl.DataFrame:
    bars = flat_bars(T0, n)
    return bars.filter(~pl.Series([i in missing for i in range(n)]))


class Refetcher:
    def __init__(self, supply: set[int]) -> None:
        self.supply = supply
        self.calls: list[tuple[datetime, datetime]] = []

    def __call__(self, instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        self.calls.append((start, end))
        bars = flat_bars(start, int((end - start) / MIN))
        keep = [(b - T0) // MIN in self.supply for b in bars["ts_open"].to_list()]
        return bars.filter(pl.Series(keep, dtype=pl.Boolean))


def test_a_missing_minute_is_refetched_once_and_filled() -> None:
    svc, store = service()
    svc.ingest(BINANCE, with_gaps(4), now=NOW)
    refetch = Refetcher({4})
    assert svc.repair_holes(BINANCE, T0, T0 + 10 * MIN, refetch, now=NOW).holes == []
    assert refetch.calls == [(T0 + 4 * MIN, T0 + 5 * MIN)]
    assert store.frame(BINANCE, Timeframe.M1).height == 10
    assert store.holes.get(BINANCE.id, set()) == set()


def test_a_minute_the_refetch_cannot_fill_is_recorded_and_never_refetched_again() -> None:
    svc, store = service()
    svc.ingest(BINANCE, with_gaps(4, 5, 7), now=NOW)
    refetch = Refetcher({4})
    holes = svc.repair_holes(BINANCE, T0, T0 + 10 * MIN, refetch, now=NOW).holes
    assert refetch.calls == [(T0 + 4 * MIN, T0 + 6 * MIN), (T0 + 7 * MIN, T0 + 8 * MIN)]
    assert holes == [
        HoleRange(T0 + 5 * MIN, T0 + 6 * MIN, 1),
        HoleRange(T0 + 7 * MIN, T0 + 8 * MIN, 1),
    ]
    assert store.holes[BINANCE.id] == {T0 + 5 * MIN, T0 + 7 * MIN}

    again = Refetcher({5})
    assert svc.repair_holes(BINANCE, T0, T0 + 10 * MIN, again, now=NOW).holes == holes
    assert again.calls == []


class FailingAt(Refetcher):
    """Fails for every range that contains one of these minutes."""

    def __init__(self, supply: set[int], failing: set[int]) -> None:
        super().__init__(supply)
        self.failing = failing

    def __call__(self, instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        bars = super().__call__(instrument, start, end)
        if any(start <= T0 + m * MIN < end for m in self.failing):
            raise FeedUnavailable(f"no {start:%H:%M}")
        return bars


def test_a_failing_refetch_raises_and_records_nothing() -> None:
    svc, store = service()
    svc.ingest(BINANCE, with_gaps(2, 5), now=NOW)
    with pytest.raises(FeedUnavailable):
        svc.repair_holes(BINANCE, T0, T0 + 10 * MIN, FailingAt(set(), {5}), now=NOW)
    assert not store.holes.get(BINANCE.id)


def test_keep_going_settles_the_other_ranges_and_asks_again_for_the_failed_one() -> None:
    svc, store = service()
    svc.ingest(BINANCE, with_gaps(1, 3, 5), now=NOW)
    first = svc.repair_holes(
        BINANCE, T0, T0 + 10 * MIN, FailingAt({5}, {3}), now=NOW, keep_going=True
    )
    assert isinstance(first.failure, FeedUnavailable)
    assert [i.stored for i in first.ingests] == [1]  # minute 5
    assert store.holes[BINANCE.id] == {T0 + 1 * MIN}
    again = Refetcher({3})
    second = svc.repair_holes(BINANCE, T0, T0 + 10 * MIN, again, now=NOW, keep_going=True)
    assert again.calls == [(T0 + 3 * MIN, T0 + 4 * MIN)]
    assert second.failure is None
    assert store.holes[BINANCE.id] == {T0 + 1 * MIN}


def test_keep_going_gives_up_when_the_exchange_is_down() -> None:
    svc, _ = service()
    svc.ingest(BINANCE, with_gaps(1, 3, 5, 7), now=NOW)
    down = FailingAt(set(), set(range(10)))
    result = svc.repair_holes(BINANCE, T0, T0 + 10 * MIN, down, now=NOW, keep_going=True)
    assert result.failure is not None
    assert result.gave_up
    assert len(result.failures) == 3
    assert len(down.calls) == 3


def minutes(calls: list[tuple[datetime, datetime]]) -> list[int]:
    return [(start - T0) // MIN for start, _ in calls]


def test_ranges_that_always_fail_do_not_keep_the_newer_ones_waiting() -> None:
    svc, store = service()
    svc.ingest(BINANCE, with_gaps(1, 3, 5, 7, 9, n=12), now=NOW)
    end = T0 + 12 * MIN
    first = svc.repair_holes(
        BINANCE, T0, end, FailingAt({7, 9}, {1, 3, 5}), now=NOW, keep_going=True
    )
    assert first.gave_up
    assert not first.ingests  # the newer ones were not reached

    again = FailingAt({7, 9}, {1, 3, 5})
    last_failed = first.failures[-1][0].start
    second = svc.repair_holes(
        BINANCE, T0, end, again, now=NOW, keep_going=True, start_after=last_failed
    )
    assert minutes(again.calls) == [7, 9, 1, 3, 5]
    assert [i.stored for i in second.ingests] == [1, 1]
    assert second.gave_up
    assert not store.holes.get(BINANCE.id)


@pytest.mark.parametrize(("after", "order"), [(3, [5, 7, 1, 3]), (7, [1, 3, 5, 7])])
def test_the_ranges_after_start_after_come_first_and_the_rest_follow(
    after: int, order: list[int]
) -> None:
    svc, _ = service()
    svc.ingest(BINANCE, with_gaps(1, 3, 5, 7), now=NOW)
    refetch = Refetcher({1, 3, 5, 7})
    result = svc.repair_holes(
        BINANCE, T0, T0 + 10 * MIN, refetch, now=NOW, start_after=T0 + after * MIN
    )
    assert minutes(refetch.calls) == order
    assert result.failures == ()
    assert not result.gave_up


def test_a_permanent_error_is_the_one_reported() -> None:
    svc, store = service()
    svc.ingest(BINANCE, with_gaps(1, 3, 5), now=NOW)
    supply = Refetcher({5})

    def refetch(instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        if start == T0 + 1 * MIN:
            raise FeedUnavailable("busy")
        if start == T0 + 3 * MIN:
            raise FeedError("bad symbol")
        return supply(instrument, start, end)

    result = svc.repair_holes(BINANCE, T0, T0 + 10 * MIN, refetch, now=NOW, keep_going=True)
    assert [(r.start, str(e)) for r, e in result.failures] == [
        (T0 + 1 * MIN, "busy"),
        (T0 + 3 * MIN, "bad symbol"),
    ]
    assert str(result.failure) == "bad symbol"
    assert not result.gave_up
    assert [i.stored for i in result.ingests] == [1]  # minute 5
    assert T0 + 5 * MIN in store.frame(BINANCE, Timeframe.M1)["ts_open"].to_list()


def test_a_permanent_error_without_keep_going_raises_at_once_and_records_nothing() -> None:
    svc, store = service()
    svc.ingest(BINANCE, with_gaps(2, 5), now=NOW)
    calls: list[datetime] = []

    def refetch(instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        calls.append(start)
        raise FeedError("bad symbol")

    with pytest.raises(FeedError, match="bad symbol"):
        svc.repair_holes(BINANCE, T0, T0 + 10 * MIN, refetch, now=NOW)
    assert len(calls) == 1
    assert not store.holes.get(BINANCE.id)


def test_both_ends_of_the_window_are_cut_to_the_minute() -> None:
    svc, store = service()
    svc.ingest(BINANCE, with_gaps(2, 5, 7), now=NOW)
    lo, hi = T0 + 2 * MIN + timedelta(seconds=25), T0 + 7 * MIN + timedelta(seconds=30)
    refetch = Refetcher(set())
    svc.repair_holes(BINANCE, lo, hi, refetch, now=NOW)
    assert store.holes[BINANCE.id] == {T0 + 2 * MIN, T0 + 5 * MIN}


def test_a_bar_that_arrives_later_deletes_its_hole() -> None:
    svc, store = service()
    svc.ingest(BINANCE, with_gaps(4), now=NOW)
    svc.repair_holes(BINANCE, T0, T0 + 10 * MIN, Refetcher(set()), now=NOW)
    assert store.holes[BINANCE.id] == {T0 + 4 * MIN}
    svc.ingest(BINANCE, minute_bars(T0 + 4 * MIN, [(100, 101, 99, 100)]), now=NOW)
    assert store.holes[BINANCE.id] == set()
    assert svc.repair_holes(BINANCE, T0, T0 + 10 * MIN, Refetcher(set()), now=NOW).holes == []


def test_without_a_refetch_nothing_is_recorded() -> None:
    svc, store = service()
    svc.ingest(BINANCE, with_gaps(4), now=NOW)
    assert svc.repair_holes(BINANCE, T0, T0 + 10 * MIN, None, now=NOW).holes == []
    assert store.holes.get(BINANCE.id, set()) == set()


def test_holes_are_only_looked_for_between_received_bars() -> None:
    svc, _ = service()
    svc.ingest(BINANCE, with_gaps(n=5), now=NOW)
    refetch = Refetcher(set())
    assert svc.repair_holes(BINANCE, T0 - 30 * MIN, T0 + 60 * MIN, refetch, now=NOW).holes == []
    assert refetch.calls == []


def test_other_instruments_are_not_hole_checked() -> None:
    svc, _ = service()
    svc.ingest(BITSTAMP, with_gaps(4), now=NOW)
    svc.ingest(CME_ES, with_gaps(4), now=NOW)
    refetch = Refetcher({4})
    assert svc.repair_holes(BITSTAMP, T0, T0 + 10 * MIN, refetch, now=NOW).holes == []
    assert svc.repair_holes(CME_ES, T0, T0 + 10 * MIN, refetch, now=NOW).holes == []
    assert refetch.calls == []


# Rebuild, daily bars and retention --------------------------------------------------------------

START = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)  # a Sunday: the span crosses Monday 00:00
HIGHER = [Timeframe.M15, Timeframe.H1, Timeframe.H4, Timeframe.D1, Timeframe.W1]


def synthetic(indexes: list[int], switch: int) -> pl.DataFrame:
    rows, contracts = [], []
    for i in indexes:
        base = 100.0 + (i * 7) % 23
        rows.append((base, base + 1 + i % 3, base - 1 - i % 2, base + 0.5, 1.0 + i % 4))
        contracts.append("A" if i < switch else "B")
    frame = minute_bars(START, [(1.0, 1.0, 1.0, 1.0)] * len(indexes), contract=contracts)
    cols = list(zip(*rows, strict=True))
    return frame.with_columns(
        pl.Series("ts_open", [START + i * MIN for i in indexes], dtype=frame["ts_open"].dtype),
        pl.Series("o", cols[0]),
        pl.Series("h", cols[1]),
        pl.Series("l", cols[2]),
        pl.Series("c", cols[3]),
        pl.Series("v", cols[4]),
    )


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    minutes=st.sets(st.integers(min_value=0, max_value=2879), min_size=1, max_size=250),
    switch=st.integers(min_value=0, max_value=2880),
    seed=st.integers(min_value=0, max_value=1000),
)
def test_rebuild_equals_incremental(minutes: set[int], switch: int, seed: int) -> None:
    indexes = sorted(minutes)
    bars = synthetic(indexes, switch)
    now = START + timedelta(days=30)

    incremental, inc_store = service()
    order = indexes[:]
    random.Random(seed).shuffle(order)  # noqa: S311
    size = 1 + seed % 40
    for i in range(0, len(order), size):
        chunk = sorted(order[i : i + size])
        part = bars.filter(pl.col("ts_open").is_in([START + k * MIN for k in chunk]))
        incremental.ingest(CME_ES, part, now=now)

    rebuilt, reb_store = service()
    rebuilt.ingest(CME_ES, bars, now=now, resample=False)
    assert reb_store.frame(CME_ES, Timeframe.H1).is_empty()
    weeks = rebuilt.rebuild(CME_ES, START, START + timedelta(days=2))
    assert weeks == 2

    for tf in HIGHER:
        assert inc_store.frame(CME_ES, tf).equals(reb_store.frame(CME_ES, tf)), tf


def test_daily_bars_build_weekly_bars_without_spike_or_hole_logic() -> None:
    svc, store = service()
    monday = datetime(2026, 12, 14, tzinfo=UTC)
    rows = [(100 + i, 110 + i, 90 + i, 105 + i, 10.0) for i in range(7)]
    bars = minute_bars(monday, rows, tf=Timeframe.D1)
    result = svc.ingest(BITSTAMP, bars, tf=Timeframe.D1, now=NOW)
    assert result.rechecked == ()
    assert result.spikes == ()
    assert result.closed() == [(Timeframe.W1, Bucket(monday, monday + timedelta(days=7)))]
    week = store.frame(BITSTAMP, Timeframe.W1).row(0, named=True)
    assert (week["ts_open"], week["o"], week["h"], week["l"], week["c"], week["v"]) == (
        monday, 100, 116, 90, 111, 70
    )  # fmt: skip
    assert store.frame(BITSTAMP, Timeframe.M1).is_empty()


def test_a_late_minute_older_than_the_retention_rebuilds_nothing() -> None:
    svc, store = service()
    old = NOW - timedelta(days=100)
    result = svc.ingest(BINANCE, minute_bars(old, [(100, 101, 99, 100)]), now=NOW)
    assert result.stored == 1
    assert store.frame(BINANCE, Timeframe.M1).height == 1
    for tf in HIGHER:
        assert store.frame(BINANCE, tf).is_empty()
        assert not result.changes[tf]


# Review fixes -----------------------------------------------------------------------------------


def spike_rows(n: int, spikes: set[int]) -> list[tuple[float, ...]]:
    return [SPIKE if i in spikes else (100.0, 100.5, 99.5, 100.0) for i in range(n)]


def test_spike_flags_do_not_depend_on_the_order_peer_bars_arrive() -> None:
    import itertools

    results = set()
    for order in itertools.permutations([20, 21, 22]):
        svc, store = service()
        svc.ingest(BINANCE, minute_bars(T0, spike_rows(30, {20, 21})), now=NOW)
        for minute in order:
            svc.ingest(BYBIT, flat_bars(T0 + minute * MIN, 1), now=NOW)
        flags = store.frame(BINANCE, Timeframe.M1)["is_spike"].to_list()
        results.add(tuple(i for i, f in enumerate(flags) if f))
    assert results == {(20, 21)}


def test_a_flag_that_flips_changes_the_later_bars_it_reports() -> None:
    svc, store = service()
    svc.ingest(BINANCE, minute_bars(T0, spike_rows(30, {20, 21})), now=NOW)
    svc.ingest(BYBIT, flat_bars(T0 + 21 * MIN, 1), now=NOW)
    result = svc.ingest(BYBIT, flat_bars(T0 + 20 * MIN, 1), now=NOW)
    assert result.rechecked[0].minutes == (T0 + 20 * MIN, T0 + 21 * MIN)
    assert store.frame(BINANCE, Timeframe.M1)["is_spike"].sum() == 2


def test_repair_holes_returns_the_changes_a_filled_hole_causes() -> None:
    svc, store = service()
    # Bybit's bad print at minute 20 cannot be checked while Binance lacks that minute.
    svc.ingest(BYBIT, minute_bars(T0, spike_rows(41, {20})), now=NOW)
    svc.ingest(BINANCE, flat_bars(T0, 41).filter(pl.col("ts_open") != T0 + 20 * MIN), now=NOW)
    assert not store.frame(BYBIT, Timeframe.M1)["is_spike"].any()

    result = svc.repair_holes(BINANCE, T0, T0 + 41 * MIN, Refetcher({20}), now=NOW)
    assert result.holes == []
    assert len(result.ingests) == 1
    update = result.ingests[0].rechecked[0]
    assert update.instrument == BYBIT.key
    assert update.changes[Timeframe.M15].revised == (Bucket(T0 + 15 * MIN, T0 + 30 * MIN),)
    assert store.frame(BYBIT, Timeframe.M15).row(1, named=True)["h"] == 100.5


# Late bars of the instrument itself and bounded rechecks ----------------------------------------

BIG = (100.0, 115.0, 100.0, 101.0)
CALM = (100.0, 100.5, 99.5, 100.0)
WIDE = (100.0, 120.0, 95.0, 101.0)


def own_rows(big: set[int], n: int = 40) -> list[tuple[float, ...]]:
    return [BIG if i in big else CALM for i in range(n)]


def peer_for_late_tests(store_svc: CandleService) -> None:
    """Bybit confirms the big bars at minutes 20 and 21 but not at 22."""
    rows = [WIDE if i in (20, 21) else CALM for i in range(40)]
    store_svc.ingest(BYBIT, minute_bars(T0, rows), now=NOW)


def in_order_binance(rows: list[tuple[float, ...]]) -> tuple[list[bool], pl.DataFrame]:
    svc, store = service()
    peer_for_late_tests(svc)
    svc.ingest(BINANCE, minute_bars(T0, rows), now=NOW)
    return (
        store.frame(BINANCE, Timeframe.M1)["is_spike"].to_list(),
        store.frame(BINANCE, Timeframe.M15),
    )


def part(rows: list[tuple[float, ...]], minutes: range | list[int]) -> pl.DataFrame:
    frame = minute_bars(T0, rows)
    return frame.filter(pl.col("ts_open").is_in([T0 + i * MIN for i in minutes]))


def test_late_own_bars_reflag_the_stored_bars_after_them() -> None:
    rows = own_rows({20, 21, 22})
    expected_flags, expected_m15 = in_order_binance(rows)
    assert not any(expected_flags)  # the confirmed big bars raise the ATR, so 22 is no spike

    svc, store = service()
    peer_for_late_tests(svc)
    first = svc.ingest(BINANCE, part(rows, [*range(20), *range(22, 40)]), now=NOW)
    assert first.spikes == (T0 + 22 * MIN,)  # judged against an ATR that lacks 20 and 21
    late = svc.ingest(BINANCE, part(rows, [20, 21]), now=NOW)
    assert late.reflagged == (T0 + 22 * MIN,)
    assert store.frame(BINANCE, Timeframe.M1)["is_spike"].to_list() == expected_flags
    assert store.frame(BINANCE, Timeframe.M15).equals(expected_m15)
    assert late.changes[Timeframe.M15].revised == (Bucket(T0 + 15 * MIN, T0 + 30 * MIN),)


def test_a_hole_filled_by_repair_reflags_later_bars() -> None:
    rows = own_rows({20, 21, 22})
    expected_flags, expected_m15 = in_order_binance(rows)
    svc, store = service()
    peer_for_late_tests(svc)
    svc.ingest(BINANCE, part(rows, [*range(20), *range(22, 40)]), now=NOW)

    def refetch(instrument: Instrument, start: datetime, end: datetime) -> pl.DataFrame:
        return part(rows, [20, 21])

    result = svc.repair_holes(BINANCE, T0, T0 + 40 * MIN, refetch, now=NOW)
    assert result.holes == []
    assert result.ingests[0].reflagged == (T0 + 22 * MIN,)
    assert store.frame(BINANCE, Timeframe.M1)["is_spike"].to_list() == expected_flags
    assert store.frame(BINANCE, Timeframe.M15).equals(expected_m15)


def test_late_bars_that_end_the_warm_up_flag_a_spike_they_followed() -> None:
    rows = own_rows({16})
    expected_flags, _ = in_order_binance(rows)
    assert expected_flags[16]
    svc, store = service()
    peer_for_late_tests(svc)
    svc.ingest(BINANCE, part(rows, range(10, 40)), now=NOW)
    assert not store.frame(BINANCE, Timeframe.M1)["is_spike"].any()  # still warming up
    late = svc.ingest(BINANCE, part(rows, range(10)), now=NOW)
    assert T0 + 16 * MIN in late.reflagged
    assert store.frame(BINANCE, Timeframe.M1)["is_spike"].to_list() == expected_flags


def test_flags_do_not_depend_on_the_order_the_instruments_own_bars_arrive() -> None:
    import itertools

    rows = own_rows({20, 21, 22, 30})
    expected_flags, expected_m15 = in_order_binance(rows)
    groups = [list(range(0, 20)), [20], [21], list(range(22, 40))]
    for order in itertools.permutations(range(4)):
        svc, store = service()
        peer_for_late_tests(svc)
        for g in order:
            svc.ingest(BINANCE, part(rows, groups[g]), now=NOW)
        assert store.frame(BINANCE, Timeframe.M1)["is_spike"].to_list() == expected_flags, order
        assert store.frame(BINANCE, Timeframe.M15).equals(expected_m15), order


def test_a_peer_chunk_that_flips_nothing_touches_only_its_own_minutes() -> None:
    svc, store = service()
    svc.ingest(BINANCE, flat_bars(T0, 60), now=NOW)
    reads, heads, writes = len(store.range_reads), len(store.head_reads), len(store.writes)
    result = svc.ingest(BYBIT, flat_bars(T0 + 10 * MIN, 3), now=NOW)
    assert result.rechecked == ()
    binance_reads = [r for r in store.range_reads[reads:] if r[0] == BINANCE.id]
    assert binance_reads
    assert all(r[1] >= T0 + 10 * MIN and r[2] <= T0 + 13 * MIN for r in binance_reads)
    assert [h for h in store.head_reads[heads:] if h[0] == BINANCE.id] == []
    assert [w for w in store.writes[writes:] if w[0] == BINANCE.id] == []


def test_rebuild_leaves_a_week_without_base_bars_alone() -> None:
    svc, store = service()
    bars = flat_bars(START, 120)
    svc.ingest(CME_ES, bars, now=START + timedelta(days=30))
    before = store.frame(CME_ES, Timeframe.M15)
    assert not before.is_empty()
    store.bars[(CME_ES.id, Timeframe.M1)] = empty_candles()  # the 1m bars were archived
    svc.rebuild(CME_ES, START, START + timedelta(days=1))
    assert store.frame(CME_ES, Timeframe.M15).equals(before)


def _partly_archived(store: MemoryCandleStore, inst: Instrument, monday: datetime) -> None:
    """Two days of 1m and higher bars from `monday`, then Monday's 1m bars archived."""
    full = flat_bars(monday, 2 * 1440)
    store.upsert(inst.id, Timeframe.M1, full)
    for tf in (Timeframe.M15, Timeframe.H1, Timeframe.D1, Timeframe.W1):
        store.upsert(inst.id, tf, resample(full, tf))
    store.bars[(inst.id, Timeframe.M1)] = store.frame(inst, Timeframe.M1).filter(
        pl.col("ts_open") >= monday + timedelta(days=1)
    )


def test_rebuild_of_a_partly_archived_week_keeps_the_archived_days_higher_bars() -> None:
    svc, store = service()
    monday = datetime(2026, 9, 21, tzinfo=UTC)
    _partly_archived(store, CME_ES, monday)
    before = {tf: store.frame(CME_ES, tf) for tf in (Timeframe.M15, Timeframe.D1, Timeframe.W1)}
    svc.rebuild(CME_ES, monday, monday + timedelta(days=7))
    for tf, frame in before.items():
        assert store.frame(CME_ES, tf).equals(frame), tf  # unchanged data: same bars, none lost
    assert store.frame(CME_ES, Timeframe.D1)["ts_open"].to_list() == [
        monday,
        monday + timedelta(days=1),
    ]
    # A changed Tuesday minute is rebuilt; Monday's bars and the straddling 1w bar stay.
    changed = store.frame(CME_ES, Timeframe.M1).with_columns(
        pl.when(pl.col("ts_open") == monday + timedelta(days=1, hours=3))
        .then(500.0)
        .otherwise(pl.col("h"))
        .alias("h")
    )
    store.bars[(CME_ES.id, Timeframe.M1)] = changed
    svc.rebuild(CME_ES, monday, monday + timedelta(days=7))
    d1 = store.frame(CME_ES, Timeframe.D1)
    assert d1["h"].to_list()[0] == before[Timeframe.D1]["h"].to_list()[0]
    assert d1["h"].to_list()[1] == 500.0
    assert store.frame(CME_ES, Timeframe.W1).equals(before[Timeframe.W1])


def test_rebuild_of_a_week_archived_at_its_end_keeps_the_later_higher_bars() -> None:
    svc, store = service()
    monday = datetime(2026, 9, 21, tzinfo=UTC)
    full = flat_bars(monday, 2 * 1440)
    store.upsert(CME_ES.id, Timeframe.M1, full)
    for tf in (Timeframe.M15, Timeframe.H1, Timeframe.D1, Timeframe.W1):
        store.upsert(CME_ES.id, tf, resample(full, tf))
    # Tuesday's 1m bars were archived (the later part of the week), Monday's remain.
    store.bars[(CME_ES.id, Timeframe.M1)] = full.filter(
        pl.col("ts_open") < monday + timedelta(days=1)
    )
    before = {tf: store.frame(CME_ES, tf) for tf in (Timeframe.M15, Timeframe.D1, Timeframe.W1)}
    svc.rebuild(CME_ES, monday, monday + timedelta(days=7))
    for tf, frame in before.items():
        assert store.frame(CME_ES, tf).equals(frame), tf
    changed = store.frame(CME_ES, Timeframe.M1).with_columns(
        pl.when(pl.col("ts_open") == monday + timedelta(hours=3))
        .then(500.0)
        .otherwise(pl.col("h"))
        .alias("h")
    )
    store.bars[(CME_ES.id, Timeframe.M1)] = changed
    svc.rebuild(CME_ES, monday, monday + timedelta(days=7))
    d1 = store.frame(CME_ES, Timeframe.D1)
    assert d1["h"].to_list()[0] == 500.0
    assert d1["h"].to_list()[1] == before[Timeframe.D1]["h"].to_list()[1]
    assert store.frame(CME_ES, Timeframe.W1).equals(before[Timeframe.W1])


def test_a_listing_week_is_rebuilt_whole_each_time() -> None:
    svc, store = service()
    thursday = datetime(2026, 9, 3, 4, 0, tzinfo=UTC)  # the week's first bar, as at a listing
    svc.ingest(
        CME_ES, flat_bars(thursday, 2 * 1440), now=thursday + timedelta(days=60), resample=False
    )
    week = datetime(2026, 8, 31, tzinfo=UTC)
    svc.rebuild(CME_ES, week, week + timedelta(days=7))
    changed = store.frame(CME_ES, Timeframe.M1).with_columns(
        pl.when(pl.col("ts_open") == thursday + timedelta(hours=5))
        .then(900.0)
        .otherwise(pl.col("h"))
        .alias("h")
    )
    store.bars[(CME_ES.id, Timeframe.M1)] = changed
    svc.rebuild(CME_ES, week, week + timedelta(days=7))
    assert store.frame(CME_ES, Timeframe.D1)["h"].max() == 900.0
    assert store.frame(CME_ES, Timeframe.W1)["h"][0] == 900.0


def test_a_week_missing_its_first_minutes_is_rebuilt_whole() -> None:
    svc, store = service()
    monday = datetime(2026, 9, 21, tzinfo=UTC)
    bars = flat_bars(monday + timedelta(minutes=5), 3 * 1440)
    svc.ingest(CME_ES, bars, now=monday + timedelta(days=60), resample=False)
    svc.rebuild(CME_ES, monday, monday + timedelta(days=7))
    changed = store.frame(CME_ES, Timeframe.M1).with_columns(
        pl.when(pl.col("ts_open") == monday + timedelta(days=2, hours=1))
        .then(999.0)
        .otherwise(pl.col("h"))
        .alias("h")
    )
    store.bars[(CME_ES.id, Timeframe.M1)] = changed
    svc.rebuild(CME_ES, monday, monday + timedelta(days=7))
    assert store.frame(CME_ES, Timeframe.W1)["h"][0] == 999.0
