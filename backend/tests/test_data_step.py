from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from swellchart.data.step import BarData, LoadBars, compose_history, load_closed_bars
from swellchart.domain import Timeframe
from swellchart.pipeline import BarClose, run_bar_close
from swellchart.settings import AnalysisSettings
from tests.data_fakes import BINANCE, BITSTAMP, BYBIT, MemoryCandleStore, minute_bars

T0 = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


def bar_close(
    instrument: str, tf: Timeframe, as_of: datetime, settings: AnalysisSettings | None = None
) -> BarClose:
    return BarClose(instrument, tf, as_of, settings or AnalysisSettings())


def hourly_store() -> MemoryCandleStore:
    store = MemoryCandleStore()
    bars = minute_bars(T0, [(100 + i, 101 + i, 99 + i, 100 + i) for i in range(5)], tf=Timeframe.H1)
    with store.session() as s:
        s.upsert(BINANCE.id, Timeframe.H1, bars)
    return store


def test_only_closed_bars_up_to_as_of_are_loaded() -> None:
    step = LoadBars(reader=hourly_store())
    data = step(bar_close(BINANCE.key, Timeframe.H1, T0 + 3 * HOUR))
    assert isinstance(data, BarData)
    assert data.instrument == BINANCE
    assert data.bars["ts_open"].to_list() == [T0, T0 + HOUR, T0 + 2 * HOUR]


def test_at_most_the_lookback_is_loaded() -> None:
    settings = AnalysisSettings.from_overrides({"data": {"analysis_lookback_bars": 100}})
    store = MemoryCandleStore()
    bars = minute_bars(T0, [(1.0, 2.0, 1.0, 1.5)] * 150, tf=Timeframe.H1)
    with store.session() as s:
        s.upsert(BINANCE.id, Timeframe.H1, bars)
    data = LoadBars(reader=store)(bar_close(BINANCE.key, Timeframe.H1, T0 + 200 * HOUR, settings))
    assert data.bars.height == 100
    assert data.bars["ts_open"][-1] == T0 + 149 * HOUR


def test_no_lookback_loads_every_closed_bar() -> None:
    store = MemoryCandleStore()
    bars = minute_bars(T0, [(1.0, 2.0, 1.0, 1.5)] * 150, tf=Timeframe.H1)
    with store.session() as s:
        s.upsert(BINANCE.id, Timeframe.H1, bars)
    settings = AnalysisSettings.from_overrides({"data": {"analysis_lookback_bars": 100}})
    as_of = T0 + 150 * HOUR
    kept = load_closed_bars(store, BINANCE.key, Timeframe.H1, as_of, settings.data, lookback=100)
    every = load_closed_bars(store, BINANCE.key, Timeframe.H1, as_of, settings.data, lookback=None)
    assert (kept.bars.height, every.bars.height) == (100, 150)


def test_a_roll_segment_inside_a_bucket_closes_with_its_bucket() -> None:
    store = MemoryCandleStore()
    seg = minute_bars(T0 + timedelta(minutes=30), [(1.0, 2.0, 1.0, 1.5)], tf=Timeframe.H1)
    with store.session() as s:
        s.upsert(BINANCE.id, Timeframe.H1, seg)
    step = LoadBars(reader=store)
    assert step(
        bar_close(BINANCE.key, Timeframe.H1, T0 + HOUR - timedelta(minutes=1))
    ).bars.is_empty()
    assert step(bar_close(BINANCE.key, Timeframe.H1, T0 + HOUR)).bars.height == 1


def daily(start: datetime, n: int, price: float) -> pl.DataFrame:
    return minute_bars(start, [(price, price + 1, price - 1, price)] * n, tf=Timeframe.D1)


def btc_store() -> MemoryCandleStore:
    store = MemoryCandleStore()
    binance_start = datetime(2026, 12, 3, tzinfo=UTC)
    with store.session() as s:
        s.upsert(BITSTAMP.id, Timeframe.D1, daily(datetime(2026, 11, 28, tzinfo=UTC), 8, 50.0))
        s.upsert(BINANCE.id, Timeframe.D1, daily(binance_start, 4, 100.0))
    return store


def test_bitstamp_history_comes_before_the_wave_series_and_replaces_its_partial_first_bar() -> None:
    store = btc_store()
    # Bitstamp: Nov 28 .. Dec 5. Binance: Dec 3 .. Dec 6; Dec 3 is also a Bitstamp bar.
    data = LoadBars(reader=store)(
        bar_close(BINANCE.key, Timeframe.D1, datetime(2026, 12, 7, tzinfo=UTC))
    )
    stamps = [t.day for t in data.bars["ts_open"].to_list()]
    assert stamps == [28, 29, 30, 1, 2, 3, 4, 5, 6]
    opens = data.bars["o"].to_list()
    assert opens[:6] == [50.0] * 6  # Bitstamp, including the replaced Dec 3
    assert opens[6:] == [100.0] * 3


def test_other_instruments_and_timeframes_get_no_history() -> None:
    store = btc_store()
    step = LoadBars(reader=store)
    with store.session() as s:
        s.upsert(BYBIT.id, Timeframe.D1, daily(datetime(2026, 12, 3, tzinfo=UTC), 4, 100.0))
        s.upsert(BINANCE.id, Timeframe.H4, daily(datetime(2026, 12, 3, tzinfo=UTC), 4, 100.0))
    as_of = datetime(2026, 12, 20, tzinfo=UTC)
    assert step(bar_close(BYBIT.key, Timeframe.D1, as_of)).bars.height == 4
    assert step(bar_close(BINANCE.key, Timeframe.H4, as_of)).bars.height == 4


def test_compose_history_with_an_empty_primary_is_the_history() -> None:
    history = daily(datetime(2026, 12, 1, tzinfo=UTC), 2, 50.0)
    assert compose_history(history.clear(), history).equals(history)


def test_unknown_instrument_raises() -> None:
    with pytest.raises(LookupError, match="NOPE"):
        LoadBars(reader=MemoryCandleStore())(bar_close("NOPE", Timeframe.H1, T0))


def test_the_pipeline_runs_the_step() -> None:
    bar = run_bar_close(
        bar_close(BINANCE.key, Timeframe.H1, T0 + 3 * HOUR),
        steps=[LoadBars(reader=hourly_store())],
    )
    assert isinstance(bar.results["data"], BarData)
    assert bar.results["data"].bars.height == 3


def test_data_after_as_of_never_changes_the_window() -> None:
    settings = AnalysisSettings.from_overrides({"data": {"analysis_lookback_bars": 100}})
    bare, full = MemoryCandleStore(), MemoryCandleStore()
    for store, n in ((bare, 150), (full, 700)):
        bars = minute_bars(T0, [(1.0, 2.0, 1.0, 1.5)] * n, tf=Timeframe.H1)
        with store.session() as s:
            s.upsert(BINANCE.id, Timeframe.H1, bars)
    as_of = T0 + 140 * HOUR
    a = LoadBars(reader=bare)(bar_close(BINANCE.key, Timeframe.H1, as_of, settings))
    b = LoadBars(reader=full)(bar_close(BINANCE.key, Timeframe.H1, as_of, settings))
    assert a.bars.height == 100
    assert a.bars.equals(b.bars)


def test_history_is_not_spliced_into_a_full_window() -> None:
    settings = AnalysisSettings.from_overrides({"data": {"analysis_lookback_bars": 100}})
    store = MemoryCandleStore()
    first = datetime(2025, 1, 1, tzinfo=UTC)
    with store.session() as s:
        s.upsert(BITSTAMP.id, Timeframe.D1, daily(first - 600 * DAY, 900, 50.0))
        s.upsert(BINANCE.id, Timeframe.D1, daily(first, 300, 100.0))
    as_of = first + 400 * DAY
    data = LoadBars(reader=store)(bar_close(BINANCE.key, Timeframe.D1, as_of, settings))
    assert data.bars.height == 100
    assert set(data.bars["o"].to_list()) == {100.0}


def test_history_before_the_first_bar_ignores_bitstamp_bars_after_as_of() -> None:
    store = btc_store()
    data = LoadBars(reader=store)(
        bar_close(BINANCE.key, Timeframe.D1, datetime(2026, 12, 2, tzinfo=UTC))
    )
    assert [t.day for t in data.bars["ts_open"].to_list()] == [28, 29, 30, 1]


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        # Before the series' first bar (Dec 3): history, then the series, as in a full read.
        (30, [(1, 50.0), (2, 50.0), (3, 50.0), (4, 100.0), (5, 100.0), (6, 100.0)]),
        # Exactly the bar before the first one.
        (2, [(3, 50.0), (4, 100.0), (5, 100.0), (6, 100.0)]),
        # The first bar itself and later ones: the series' own bars only.
        (3, [(4, 100.0), (5, 100.0), (6, 100.0)]),
        (4, [(5, 100.0), (6, 100.0)]),
        (6, []),
    ],
)
def test_after_takes_history_only_before_the_series_first_stored_bar(
    after: int, expected: list[tuple[int, float]]
) -> None:
    store = btc_store()
    with store.session() as s:  # Bitstamp goes on past the series' newest bar
        s.upsert(BITSTAMP.id, Timeframe.D1, daily(datetime(2026, 12, 6, tzinfo=UTC), 2, 50.0))
    month = 11 if after > 20 else 12
    bars = load_closed_bars(
        store,
        BINANCE.key,
        Timeframe.D1,
        datetime(2026, 12, 9, tzinfo=UTC),
        AnalysisSettings().data,
        lookback=None,
        after=datetime(2026, month, after, tzinfo=UTC),
    ).bars
    got = [(t.day, o) for t, o in bars.select("ts_open", "o").iter_rows()]
    assert got == expected
