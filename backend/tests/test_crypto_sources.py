from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.data.exchanges import (
    CRYPTO_SOURCES,
    CryptoSource,
    FeedError,
    FeedUnavailable,
    RetryingClient,
    bars_between,
    fetch_bars,
    source_for,
)
from swellchart.data.frame import empty_candles
from swellchart.domain import Timeframe
from tests.crypto_fakes import FakeExchange
from tests.data_fakes import BINANCE, BITSTAMP, BYBIT, flat_bars

START = datetime(2026, 12, 1, tzinfo=UTC)
MIN = timedelta(minutes=1)


def source(page_limit: int = 1000, **kwargs: object) -> CryptoSource:
    return CryptoSource(
        "BTCUSDT@binance-spot",
        "fake",
        "BTC/USDT",
        Timeframe.M1,
        START,
        page_limit=page_limit,
        **kwargs,  # type: ignore[arg-type]
    )


def test_source_facts() -> None:
    by_key = {s.key: s for s in CRYPTO_SOURCES}
    ether = ["ETHUSDT@binance-spot", "ETHUSDT@bybit-perp"]
    assert list(by_key) == [BITSTAMP.key, BINANCE.key, BYBIT.key, *ether]
    assert (by_key[ether[0]].symbol, by_key[ether[1]].symbol) == ("ETH/USDT", "ETH/USDT:USDT")
    assert by_key[ether[0]].history_start == datetime(2017, 8, 17, 4, 0, tzinfo=UTC)
    assert by_key[ether[1]].history_start == datetime(2021, 3, 15, tzinfo=UTC)
    assert all(by_key[k].live and by_key[k].tf is Timeframe.M1 for k in ether)
    assert by_key[BITSTAMP.key].history_start == datetime(2011, 8, 18, tzinfo=UTC)
    assert by_key[BINANCE.key].history_start == datetime(2017, 8, 17, 4, 0, tzinfo=UTC)
    assert by_key[BYBIT.key].history_start == datetime(2020, 3, 25, 10, 36, tzinfo=UTC)
    assert all(s.page_limit <= 1000 for s in CRYPTO_SOURCES)
    assert by_key[BITSTAMP.key].paging == "window"
    assert not by_key[BITSTAMP.key].live
    assert [s.key for s in CRYPTO_SOURCES if s.perp] == [BYBIT.key]
    assert by_key[BINANCE.key].chunk == timedelta(days=7)
    assert by_key[BITSTAMP.key].chunk == timedelta(days=364)
    assert source_for(BYBIT.key).venue == "bybit"
    with pytest.raises(KeyError, match="No crypto source"):
        source_for("nope")


def test_after_paging() -> None:
    ex = FakeExchange(flat_bars(START, 2500))
    now = START + timedelta(days=2)
    pages = list(fetch_bars(ex, source(), START, START + 2500 * MIN, now=now))
    assert [r[1] for r in ex.requests] == [START, START + 1000 * MIN, START + 2000 * MIN]
    assert [r[2] for r in ex.requests] == [1000, 1000, 500]
    out = pl.concat(pages)
    assert out["ts_open"].to_list() == [START + i * MIN for i in range(2500)]


def test_gap_is_skipped() -> None:
    bars = pl.concat([flat_bars(START, 30), flat_bars(START + timedelta(hours=3), 30)])
    ex = FakeExchange(bars)
    out = pl.concat(
        list(
            fetch_bars(
                ex,
                source(page_limit=20),
                START,
                START + timedelta(hours=4),
                now=START + timedelta(days=1),
            )
        )
    )
    assert out.height == 60


def test_closed_bars_only() -> None:
    now = START + timedelta(minutes=10, seconds=5)
    ex = FakeExchange(flat_bars(START, 20))  # includes the forming 10:10 bar and future ones
    out = pl.concat(list(fetch_bars(ex, source(), START, START + timedelta(hours=1), now=now)))
    assert out["ts_open"].max() == START + 9 * MIN
    out = pl.concat(list(fetch_bars(ex, source(), START, START + 5 * MIN, now=now)))
    assert out.height == 5


def test_window_paging_walks_empty_windows() -> None:
    day = timedelta(days=1)
    data = flat_bars(START + 25 * day, 12, tf=Timeframe.D1)
    ex = FakeExchange(data, tf=Timeframe.D1, paging="window")
    src = CryptoSource("K", "fake", "BTC/USD", Timeframe.D1, START, page_limit=10, paging="window")
    out = pl.concat(list(fetch_bars(ex, src, START, START + 60 * day, now=START + 90 * day)))
    assert out["ts_open"].to_list() == data["ts_open"].to_list()


def test_no_progress_is_an_error() -> None:
    class Stuck(FakeExchange):
        def fetch_ohlcv(self, symbol, tf, since, limit):  # type: ignore[no-untyped-def]
            return flat_bars(since - 5 * MIN, 1).select("ts_open", "o", "h", "l", "c", "v")

    with pytest.raises(FeedError, match="no progress"):
        list(
            fetch_bars(
                Stuck(flat_bars(START, 1)),
                source(),
                START,
                START + 10 * MIN,
                now=START + timedelta(days=1),
            )
        )


@settings(max_examples=50, deadline=None)
@given(
    gaps=st.sets(st.integers(0, 119), max_size=40),
    limit=st.integers(1, 50),
    paging=st.sampled_from(["after", "window"]),
)
def test_pagination_returns_every_closed_bar(gaps: set[int], limit: int, paging: str) -> None:
    all_bars = flat_bars(START, 120)
    kept = all_bars.filter(~pl.int_range(pl.len()).is_in(sorted(gaps)))
    ex = FakeExchange(kept, paging=paging)  # type: ignore[arg-type]
    src = source(page_limit=limit, paging=paging)
    end = START + 100 * MIN
    pages = list(fetch_bars(ex, src, START, end, now=START + timedelta(days=1)))
    out = pl.concat(pages) if pages else empty_candles()
    want = kept.filter(pl.col("ts_open") < end)["ts_open"].to_list()
    assert out["ts_open"].to_list() == want if pages else not want


def test_bars_between() -> None:
    ex = FakeExchange(flat_bars(START, 10))
    out = bars_between(ex, source(), START, START + 5 * MIN, now=START + timedelta(days=1))
    assert out.height == 5
    assert "is_spike" in out.columns
    none = bars_between(
        ex,
        source(),
        START + timedelta(days=1),
        START + timedelta(days=2),
        now=START + timedelta(days=3),
    )
    assert none.is_empty()
    assert none.columns == empty_candles().columns


def test_retrying_client() -> None:
    ex = FakeExchange(flat_bars(START, 3))
    sleeps: list[float] = []
    client = RetryingClient(ex, sleep=sleeps.append)
    ex.failures = 2
    assert client.fetch_ohlcv("x", Timeframe.M1, START, 10).height == 3
    assert sleeps == [2, 4]
    ex.failures = 5
    with pytest.raises(FeedUnavailable):
        client.fetch_ohlcv("x", Timeframe.M1, START, 10)

    class Broken(FakeExchange):
        n = 0

        def fetch_ohlcv(self, symbol, tf, since, limit):  # type: ignore[no-untyped-def]
            self.n += 1
            raise FeedError("bad symbol")

    broken = Broken(flat_bars(START, 1))
    with pytest.raises(FeedError):
        RetryingClient(broken, sleep=sleeps.append).fetch_ohlcv("x", Timeframe.M1, START, 1)
    assert broken.n == 1
