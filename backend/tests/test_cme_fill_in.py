from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl

from swellchart.data.cme import FILL_COLUMNS, mbt_fill_in
from swellchart.data.frame import Candle
from tests.data_fakes import minute_bars

T = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
BTC = "BTCZ2026"
MBT = "MBTZ2026"


def btc(n: int = 10, skip: tuple[int, ...] = (), contract: str = BTC, start: datetime = T):  # type: ignore[no-untyped-def]
    frame = minute_bars(start, [(100.0, 101.0, 99.0, 100.5, 5.0)] * n, contract=contract)
    keep = [start + timedelta(minutes=i) for i in range(n) if i not in skip]
    return frame.filter(pl.col("ts_open").is_in(keep))


def mbt(minutes: list[int], contract: str = MBT, start: datetime = T) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "ts_open": [start + timedelta(minutes=m) for m in minutes],
            "o": [50.0] * len(minutes),
            "h": [51.0] * len(minutes),
            "l": [49.0] * len(minutes),
            "c": [50.5] * len(minutes),
            "contract_symbol": [contract] * len(minutes),
        },
        schema={
            "ts_open": pl.Datetime("us", "UTC"),
            "o": pl.Float64,
            "h": pl.Float64,
            "l": pl.Float64,
            "c": pl.Float64,
            "contract_symbol": pl.String,
        },
    )


def prior(contract: str | None = BTC) -> Candle:
    return Candle(T - timedelta(minutes=1), 1.0, 2.0, 0.5, 1.5, 1.0, contract, False)


def test_an_interior_minute_is_filled() -> None:
    out = mbt_fill_in(btc(skip=(4,)), mbt([4]), before=None)
    assert out.columns == list(FILL_COLUMNS)
    assert out.row(0, named=True) == {
        "ts_open": T + timedelta(minutes=4),
        "o": 50.0,
        "h": 51.0,
        "l": 49.0,
        "c": 50.5,
        "v": 0.0,
        "contract_symbol": BTC,
        "is_spike": False,
        "source_contract": MBT,
    }


def test_existing_minutes_are_never_filled() -> None:
    assert mbt_fill_in(btc(), mbt([3, 4]), before=None).is_empty()


def test_another_expiry_is_not_filled() -> None:
    assert mbt_fill_in(btc(skip=(4,)), mbt([4], contract="MBTF2027"), before=None).is_empty()


def test_no_previous_bar_no_fill() -> None:
    assert mbt_fill_in(btc(skip=(0,)), mbt([0]), before=None).is_empty()


def test_before_makes_a_first_minute_fill_possible() -> None:
    out = mbt_fill_in(btc(skip=(0,)), mbt([0]), before=prior())
    assert out["ts_open"].to_list() == [T]
    assert mbt_fill_in(btc(skip=(0,)), mbt([0]), before=prior("BTCF2027")).is_empty()
    assert mbt_fill_in(btc(skip=(0,)), mbt([0]), before=prior(None)).is_empty()


def test_the_window_edge() -> None:
    window = btc(n=5)
    assert mbt_fill_in(window, mbt([5]), before=None)["ts_open"].to_list() == [
        T + timedelta(minutes=5)
    ]
    tomorrow = mbt([0], start=T + timedelta(days=1))
    assert mbt_fill_in(window, tomorrow, before=None).is_empty()
    # The next BTC bar belongs to another contract: a roll may lie in between.
    after = btc(n=3, contract="BTCF2027", start=T + timedelta(minutes=6))
    both = pl.concat([window, after])
    assert mbt_fill_in(both, mbt([5]), before=None).is_empty()


def test_before_mbt_existed() -> None:
    assert mbt_fill_in(btc(), mbt([]), before=None).is_empty()
