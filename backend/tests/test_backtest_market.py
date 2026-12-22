"""The replay's market reader: nothing after the horizon, and the perpetual's proxy."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from swellchart.backtest.market import ReplayMarket
from swellchart.backtest.sources import ReplaySources
from swellchart.data.archive import ArchivedMonth, content_digest, encode_parquet, sha256_hex
from swellchart.data.history import OneMinuteHistory
from swellchart.domain import Timeframe
from swellchart.planner.plans import perp_basis
from swellchart.settings import AnalysisSettings
from tests.archive_fakes import MemoryArchiveStore, MemoryStorage
from tests.backtest_fakes import bars_from_minutes, minutes_from_path, shifted, sources
from tests.data_fakes import BINANCE, BITSTAMP, BYBIT, CME_BTC, MemoryCandleStore

START = datetime(2024, 1, 31, 22, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)


def store_with_minutes(n: int = 240) -> MemoryCandleStore:
    """Spot minutes crossing into February; the perpetual's start an hour later, 10 higher."""
    store = MemoryCandleStore()
    spot = minutes_from_path(START, [100 + i * 0.1 for i in range(n + 1)])
    store.upsert(BINANCE.id, Timeframe.M1, spot)
    store.upsert(BYBIT.id, Timeframe.M1, shifted(spot.slice(60), 10))
    store.upsert(BINANCE.id, Timeframe.H1, bars_from_minutes(spot, Timeframe.H1))
    return store


def load(store: MemoryCandleStore, src: ReplaySources | None = None, **kw: int) -> ReplayMarket:
    settings = AnalysisSettings.from_overrides({"data": {"timeframes": ["1h"]}})
    return ReplayMarket.load(
        src or sources(store),
        settings,
        BINANCE,
        BYBIT,
        [],
        minute_start=START,
        end=START + timedelta(days=2),
    )


def test_nothing_before_advance_and_nothing_past_the_horizon() -> None:
    market = load(store_with_minutes())
    assert market.read_candles(BINANCE.id, Timeframe.H1, start=None, end=None, limit=10).is_empty()
    as_of = START + timedelta(hours=1, minutes=30)
    market.advance(as_of)
    hours = market.read_candles(BINANCE.id, Timeframe.H1, start=None, end=None, limit=10)
    # The 23:00 bar closes at 00:00, after the horizon, and so is not returned.
    assert hours["ts_open"].to_list() == [START]
    minutes = market.read_candles(
        BINANCE.id, Timeframe.M1, start=None, end=as_of + timedelta(hours=5), limit=10_000
    )
    assert minutes["ts_open"][0] == as_of - MINUTE  # newest first, closed by the horizon
    assert minutes.height == 90
    with pytest.raises(ValueError, match="cannot go back"):
        market.advance(as_of - MINUTE)


def test_order_start_and_limit_across_a_month() -> None:
    market = load(store_with_minutes())
    market.advance(START + timedelta(hours=4))
    rows = market.read_candles(
        BINANCE.id,
        Timeframe.M1,
        start=START + timedelta(minutes=110),
        end=None,
        limit=20,
    )
    assert rows.height == 20
    assert rows["ts_open"][0] == START + timedelta(minutes=239)
    assert rows["ts_open"].is_sorted(descending=True)
    everything = market.read_candles(BINANCE.id, Timeframe.M1, start=None, end=None, limit=1000)
    assert everything.height == 240
    assert len(market.cache[BINANCE.id]) == 2
    assert market.first_ts(BINANCE.id, Timeframe.M1) == START
    assert market.first_ts(CME_BTC.id, Timeframe.M1) is None


def test_the_cache_keeps_a_few_months_per_instrument() -> None:
    store = MemoryCandleStore()
    for month in range(1, 8):
        start = datetime(2024, month, 1, tzinfo=UTC)
        store.upsert(BINANCE.id, Timeframe.M1, minutes_from_path(start, [1, 2]))
    market = load(store)
    market._minute_start = datetime(2024, 1, 1, tzinfo=UTC)
    market.advance(datetime(2024, 8, 1, tzinfo=UTC))
    rows = market.read_candles(BINANCE.id, Timeframe.M1, start=None, end=None, limit=100)
    assert rows.height == 7
    assert len(market.cache[BINANCE.id]) == 4


def test_the_spot_minutes_stand_in_before_the_perpetual_existed() -> None:
    market = load(store_with_minutes())
    market.advance(START + timedelta(hours=3))
    kw = {"start": START, "end": None, "limit": 1000}
    spot = market.read_candles(BINANCE.id, Timeframe.M1, **kw)  # type: ignore[arg-type]
    perp = market.read_candles(BYBIT.id, Timeframe.M1, **kw)  # type: ignore[arg-type]
    before = START + timedelta(hours=1)
    assert perp.filter(perp["ts_open"] < before).equals(spot.filter(spot["ts_open"] < before))
    assert perp["c"][0] == pytest.approx(spot["c"][0] + 10)
    market_early = load(store_with_minutes())
    market_early.advance(before)
    basis = perp_basis(
        market_early.read_candles(BYBIT.id, Timeframe.M1, **kw),  # type: ignore[arg-type]
        market_early.read_candles(BINANCE.id, Timeframe.M1, **kw),  # type: ignore[arg-type]
    )
    assert basis is not None
    assert basis.value == 0


def test_the_replayed_instruments_are_watched_and_data_never_changes() -> None:
    store = MemoryCandleStore()
    market = load(store)
    by_key = {i.key: i for i in market.instruments()}
    assert by_key[BITSTAMP.key].watched is False  # no 1d or 1w replayed: no history series
    assert market.data_version(BINANCE.id, Timeframe.H1) == 0
    assert market.changes_since(BINANCE.id, Timeframe.H1, 0) == []
    assert market.changes_since(BINANCE.id, Timeframe.H1, 1) is None
    settings = AnalysisSettings.from_overrides({"data": {"timeframes": ["1h", "1d"]}})
    daily = ReplayMarket.load(
        sources(store), settings, BINANCE, BYBIT, [], minute_start=START, end=START
    )
    assert next(i for i in daily.instruments() if i.id == BITSTAMP.id).watched is True


def test_archived_months_are_read() -> None:
    store = store_with_minutes()
    src = sources(store)
    archive = src.archive
    assert isinstance(archive, MemoryArchiveStore)
    january = store.frame(BINANCE, Timeframe.M1).filter(
        store.frame(BINANCE, Timeframe.M1)["ts_open"] < datetime(2024, 2, 1, tzinfo=UTC)
    )
    data = encode_parquet(january)
    storage = MemoryStorage()
    storage.put("jan", data, content_type="application/vnd.apache.parquet")
    archive.rows[(BINANCE.id, date(2024, 1, 1))] = ArchivedMonth(
        BINANCE.id,
        date(2024, 1, 1),
        "jan",
        january.height,
        january["ts_open"][0],
        january["ts_open"][-1],
        len(data),
        sha256_hex(data),
        content_digest(january),
        START,
    )
    store.bars[(BINANCE.id, Timeframe.M1)] = store.frame(BINANCE, Timeframe.M1).slice(
        january.height
    )
    src.history = OneMinuteHistory(archive, storage, cached_months=1)
    market = load(store, src)
    market.advance(START + timedelta(hours=4))
    rows = market.read_candles(BINANCE.id, Timeframe.M1, start=None, end=None, limit=1000)
    assert rows.height == 240
    assert src.first_minute(BINANCE) == START
