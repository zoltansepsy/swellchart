from __future__ import annotations

import math

import polars as pl
import pytest
from hypothesis import given
from hypothesis import strategies as st

from swellchart.indicators import (
    Wilder,
    atr,
    ema,
    macd,
    rma,
    rsi,
    true_range,
    with_indicators,
)


def close_to(actual: list[float | None], expected: list[float | None]) -> None:
    assert len(actual) == len(expected)
    for a, e in zip(actual, expected, strict=True):
        if e is None:
            assert a is None
        else:
            assert a is not None
            assert a == pytest.approx(e, rel=1e-9)


HLC = [(10, 8, 9), (11, 9, 10.5), (12, 10, 11), (15, 11, 14), (14, 12, 12), (13, 9, 10),
       (20, 19, 19.5)]  # fmt: skip


def hlc_frame() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "h": [float(x[0]) for x in HLC],
            "l": [float(x[1]) for x in HLC],
            "c": [float(x[2]) for x in HLC],
        }
    )


def test_true_range_starts_with_the_bar_range() -> None:
    assert true_range(hlc_frame()).to_list() == [2, 2, 2, 4, 2, 4, 10]


def test_atr_matches_hand_computed_values() -> None:
    close_to(atr(hlc_frame(), 3).to_list(), [None, None, 2.0, 8 / 3, 22 / 9, 80 / 27, 430 / 81])


def test_rsi_matches_hand_computed_values() -> None:
    out = rsi(pl.Series([10.0, 11, 12, 11, 13, 13]), 3).to_list()
    close_to(out, [None, None, None, 200 / 3, 250 / 3, 250 / 3])


def test_rsi_rising_is_100_and_flat_is_50() -> None:
    assert rsi(pl.Series([float(i) for i in range(1, 10)]), 3).to_list()[3:] == [100.0] * 6
    assert rsi(pl.Series([5.0] * 8), 3).to_list()[3:] == [50.0] * 5


def test_macd_matches_hand_computed_values() -> None:
    out = macd(pl.Series([1.0, 2, 4, 8, 16, 32]), 2, 3, 2)
    close_to(out["macd"].to_list(), [None, None, 5 / 6, 11 / 9, 239 / 108, 2791 / 648])
    close_to(out["signal"].to_list(), [None, None, None, 37 / 36, 589 / 324, 845 / 243])
    close_to(out["hist"].to_list(), [None, None, None, 7 / 36, 32 / 81, 1613 / 1944])


def test_default_warm_up_lengths() -> None:
    n = 40
    bars = pl.DataFrame(
        {
            "h": [101.0 + i % 3 for i in range(n)],
            "l": [99.0 - i % 2 for i in range(n)],
            "c": [100.0 + (i % 5) for i in range(n)],
        }
    )
    out = with_indicators(bars)

    def first(col: str) -> int:
        return next(i for i, v in enumerate(out[col].to_list()) if v is not None)

    assert first("atr_14") == 13
    assert first("rsi_14") == 14
    assert first("macd") == 25
    assert first("macd_signal") == 33
    assert first("macd_hist") == 33


def test_ema_and_rma_seed_with_the_mean() -> None:
    values = pl.Series([1.0, 2.0, 3.0, 4.0])
    assert rma(values, 2).to_list() == [None, 1.5, 2.25, 3.125]
    close_to(ema(values, 3).to_list(), [None, None, 2.0, 3.0])


def test_period_below_one_raises() -> None:
    with pytest.raises(ValueError, match="period"):
        Wilder(0)
    with pytest.raises(ValueError, match="period"):
        rma(pl.Series([1.0, 2.0]), 0)


def test_a_null_after_the_start_raises() -> None:
    with pytest.raises(ValueError, match="null"):
        rma(pl.Series([1.0, None, 3.0]), 2)


def test_leading_nulls_are_allowed() -> None:
    assert rma(pl.Series([None, 1.0, 3.0]), 2).to_list() == [None, None, 2.0]


floats = st.floats(min_value=-1e6, max_value=1e6, allow_nan=False)


@given(st.lists(floats, min_size=1, max_size=60), st.integers(min_value=1, max_value=20))
def test_wilder_matches_rma(values: list[float], period: int) -> None:
    w = Wilder(period)
    streamed = [w.update(x) for x in values]
    batch = rma(pl.Series(values), period).to_list()
    assert len(streamed) == len(batch)
    for a, b in zip(streamed, batch, strict=True):
        if b is None:
            assert a is None
        else:
            assert a is not None
            assert math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


@given(st.lists(st.floats(min_value=1, max_value=1e4), min_size=5, max_size=60))
def test_rsi_stays_within_bounds(closes: list[float]) -> None:
    for v in rsi(pl.Series(closes), 4).to_list():
        assert v is None or 0.0 <= v <= 100.0


@given(st.floats(min_value=0.01, max_value=100), st.integers(min_value=3, max_value=40))
def test_constant_range_without_gaps_gives_atr_equal_to_the_range(r: float, n: int) -> None:
    bars = pl.DataFrame({"h": [100.0 + r] * n, "l": [100.0] * n, "c": [100.0 + r / 2] * n})
    for v in atr(bars, 3).to_list()[2:]:
        assert v == pytest.approx(r)


@given(
    st.lists(floats, min_size=1, max_size=60),
    st.integers(min_value=1, max_value=20),
    st.integers(min_value=0, max_value=60),
)
def test_a_restored_wilder_continues_exactly(values: list[float], period: int, k: int) -> None:
    k = min(k, len(values))
    w = Wilder(period)
    for x in values[:k]:
        w.update(x)
    restored = Wilder.restore(period, w.state())
    assert restored.state() == w.state()
    for x in values[k:]:
        assert restored.update(x) == w.update(x)
    assert restored.state() == w.state()
