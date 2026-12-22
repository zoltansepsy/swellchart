from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from swellchart.data.frame import empty_candles
from swellchart.gaps.ledger import (
    BasisNow,
    PriceNow,
    current_basis,
    distance_pct,
    gap_size,
    latest_price,
    spot_level,
)
from tests.data_fakes import minute_bars

T = datetime(2026, 12, 21, 12, tzinfo=UTC)


def newest_first(frame: pl.DataFrame) -> pl.DataFrame:
    return frame.sort("ts_open", descending=True)


def test_latest_price_skips_spikes_and_uses_the_close_time() -> None:
    bars = minute_bars(T, [(10, 11, 9, 10.5), (10.5, 12, 10, 11.0), (11, 99, 1, 50)], spikes=[2])
    price = latest_price(newest_first(bars))
    assert price == PriceNow(11.0, T + timedelta(minutes=2))


def test_latest_price_without_bars() -> None:
    assert latest_price(empty_candles()) is None
    spike_only = minute_bars(T, [(1, 2, 0, 1)], spikes=[0])
    assert latest_price(spike_only) is None


def test_current_basis_from_the_spot_bar_opening_at_the_cme_close() -> None:
    cme = PriceNow(101_000.0, T + timedelta(minutes=1))
    spot = minute_bars(
        T, [(100_000.0, 100_010, 99_990, 100_005), (100_020.0, 100_030, 100_010, 100_025)]
    )
    b = current_basis(cme, spot, "BTCUSDT@binance-spot")
    assert b == BasisNow(101_000.0 - 100_020.0, cme.at, "BTCUSDT@binance-spot")


def test_current_basis_falls_back_to_an_older_spot_close() -> None:
    cme = PriceNow(101_000.0, T + timedelta(minutes=4))
    spot = minute_bars(T, [(100_000.0, 100_010, 99_990, 100_005)])
    b = current_basis(cme, spot, "S")
    assert b is not None
    assert b.basis == pytest.approx(101_000.0 - 100_005.0)
    far = PriceNow(101_000.0, T + timedelta(minutes=30))
    assert current_basis(far, spot, "S") is None
    assert current_basis(cme, empty_candles(), "S") is None


def test_distance_sign_and_spot_level_and_size() -> None:
    price = PriceNow(100.0, T)
    assert distance_pct(110.0, price) == pytest.approx(0.1)
    assert distance_pct(90.0, price) == pytest.approx(-0.1)
    assert distance_pct(90.0, None) is None
    basis = BasisNow(500.0, T, "S")
    assert spot_level(100_500.0, basis) == 100_000.0
    assert spot_level(None, basis) is None
    assert gap_size(99.0, 101.0, 100.0) == pytest.approx(0.02)
    assert gap_size(None, None, 100.0) is None
