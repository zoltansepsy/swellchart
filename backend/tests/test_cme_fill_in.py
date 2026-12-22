from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl

from swellchart.data.cme import CME_MBT, FILL_COLUMNS, mbt_fill_in, product_for
from swellchart.data.frame import Candle
from swellchart.domain import Timeframe
from tests.data_fakes import minute_bars
from tests.databento_fakes import (
    NOW,
    FakeDatabento,
    cme_definitions,
    cme_rows,
    rig,
)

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


# Through CmeIngest.window ----------------------------------------------------------------------

BTC_PRODUCT = product_for("BTC@cme-continuous")
BTC_ID, MBT_ID = 201, 301


def btc_client(missing: tuple[int, ...] = (4,)) -> FakeDatabento:
    ts = T - timedelta(hours=12)
    exp = datetime(2026, 12, 25, 21, tzinfo=UTC)
    definitions = cme_definitions(
        [
            (BTC_ID, "BTCZ6", "F", exp, 2026, 12, 5.0, 5.0, ts),
            (MBT_ID, "MBTZ6", "F", exp, 2026, 12, 5.0, 0.1, ts),
        ]
    )
    bars = pl.concat(
        [
            cme_rows("BTC.v.0", T, 10, iid=BTC_ID, price=95000.0, step=1.0, skip=missing),
            cme_rows("MBT.v.0", T, 10, iid=MBT_ID, price=94000.0, step=1.0),
        ]
    )
    return FakeDatabento(bars, definitions)


def test_the_window_fills_in_from_mbt() -> None:
    r = rig(btc_client())
    w = r.ingest.window(
        BTC_PRODUCT, T, T + timedelta(minutes=10), r.guard(), now=NOW, resample=True
    )
    assert r.client.fetched()[0].symbols == ("BTC.v.0", "BTC.v.1", "MBT.v.0")
    btc = r.by_key("BTC@cme-continuous")
    mbt = r.by_key("MBT@cme-continuous")
    bars = r.candles.frame(btc, Timeframe.M1)
    assert bars.height == 10
    filled = bars.filter(pl.col("ts_open") == T + timedelta(minutes=4)).row(0, named=True)
    assert (filled["o"], filled["v"], filled["contract_symbol"]) == (94004.0, 0.0, "BTCZ2026")
    assert w.filled == (T + timedelta(minutes=4),)
    assert r.cme.fill_rows[btc.id] == {T + timedelta(minutes=4): (mbt.id, "MBTZ2026")}
    # MBT is never stored as candles, and fill-ins never reach the contract's own series.
    assert r.candles.frame(mbt, Timeframe.M1).is_empty()
    assert r.candles.frame(r.by_key("MBTZ2026@cme-future"), Timeframe.M1).is_empty()
    own = r.candles.frame(r.by_key("BTCZ2026@cme-future"), Timeframe.M1)
    assert own.height == 9
    assert T + timedelta(minutes=4) not in own["ts_open"].to_list()
    assert r.cme.rolls(btc.id, T, T + timedelta(days=1)) == []


def test_a_later_real_bar_replaces_the_fill_in() -> None:
    client = btc_client()
    r = rig(client)
    end = T + timedelta(minutes=10)
    r.ingest.window(BTC_PRODUCT, T, end, r.guard(), now=NOW, resample=True)
    btc = r.by_key("BTC@cme-continuous")
    client.add_bars(cme_rows("BTC.v.0", T + timedelta(minutes=4), 1, iid=BTC_ID, price=95004.0))
    r.ingest.window(BTC_PRODUCT, T, end, r.guard(), now=NOW, resample=True)
    bar = r.candles.frame(btc, Timeframe.M1).filter(pl.col("ts_open") == T + timedelta(minutes=4))
    assert bar.row(0, named=True)["o"] == 95004.0
    assert bar["v"][0] == 10.0
    assert r.cme.fill_rows[btc.id] == {}


def test_no_mbt_symbol_before_mbt_existed() -> None:
    r = rig(btc_client())
    before = datetime(2021, 4, 1, tzinfo=UTC)
    r.ingest.window(
        BTC_PRODUCT, before, before + timedelta(days=1), r.guard(), now=NOW, resample=True
    )
    assert r.client.fetched()[0].symbols == ("BTC.v.0", "BTC.v.1")
    assert CME_MBT.history_start == datetime(2021, 5, 2, tzinfo=UTC)
