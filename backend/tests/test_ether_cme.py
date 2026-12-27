"""CME ether futures (#142): MET fills ETH as MBT fills BTC, ether's gaps get a spot price, and
nothing about Bitcoin changes."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from swellchart.data.cme import (
    CME_FILLERS,
    CME_PRODUCTS,
    CmeProduct,
    active_products,
    product_for,
)
from swellchart.data.cme_ingest import CmeBackfill
from swellchart.data_cli import main
from swellchart.domain import Timeframe
from swellchart.gaps.session_gaps import spot_key_for
from swellchart.settings import AnalysisSettings
from tests.data_fakes import BINANCE, ETH_BINANCE, ETH_BYBIT
from tests.databento_fakes import (
    CME_ETH,
    CME_MET,
    NOW,
    FakeDatabento,
    cme_definitions,
    cme_rows,
    rig,
)
from tests.session_fakes import CME_BTC_P
from tests.test_cme_cli import make as cme_cli
from tests.test_cme_cli import run as run_cme
from tests.test_gaps_cli import make as gaps_cli

T = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
ETH_ID, MET_ID = 401, 501
ETH_PRODUCT = product_for("ETH@cme-continuous")
BTC_PRODUCT = product_for("BTC@cme-continuous")


def ether_client(*, start: datetime = T, tick: float = 0.5) -> FakeDatabento:
    """ETH lacks its minute 4; MET and MBT trade every minute."""
    ts = start - timedelta(hours=12)
    exp = datetime(start.year, 12, 31, tzinfo=UTC)
    definitions = cme_definitions(
        [
            (ETH_ID, "ETHZ1", "F", exp, start.year, 12, tick, 50.0, ts),
            (MET_ID, "METZ1", "F", exp, start.year, 12, tick, 0.1, ts),
        ]
    )
    bars = pl.concat(
        [
            cme_rows("ETH.v.0", start, 10, iid=ETH_ID, price=4000.0, step=1.0, skip=(4,)),
            cme_rows("MET.v.0", start, 10, iid=MET_ID, price=3000.0, step=1.0),
            cme_rows("MBT.v.0", start, 10, iid=301, price=94000.0),
        ]
    )
    return FakeDatabento(bars, definitions)


def test_the_products() -> None:
    assert ETH_PRODUCT.fill_from is not None
    assert (ETH_PRODUCT.history_start, ETH_PRODUCT.fill_from.history_start) == (
        datetime(2021, 2, 7, tzinfo=UTC),
        datetime(2021, 12, 5, tzinfo=UTC),
    )
    assert {k: p.root for k, p in CME_FILLERS.items()} == {
        "MBT@cme-continuous": "BTC",
        "MET@cme-continuous": "ETH",
    }
    assert CME_PRODUCTS[-1] is ETH_PRODUCT  # the others keep their order


def test_only_bitcoin_is_active_by_default() -> None:
    data = AnalysisSettings().data
    assert [p.root for p in active_products(data.cme_products)] == ["BTC"]


def test_met_fills_ether() -> None:
    r = rig(ether_client())
    end = T + timedelta(minutes=10)
    done = r.ingest.window(ETH_PRODUCT, T, end, r.guard(), now=NOW, resample=True)
    assert r.client.fetched()[0].symbols == ("ETH.v.0", "ETH.v.1", "MET.v.0")
    eth, met = r.by_key(CME_ETH.key), r.by_key(CME_MET.key)
    bars = r.candles.frame(eth, Timeframe.M1)
    filled = bars.filter(pl.col("ts_open") == T + timedelta(minutes=4)).row(0, named=True)
    assert (filled["o"], filled["v"], filled["contract_symbol"]) == (3004.0, 0.0, "ETHZ2026")
    assert done.filled == (T + timedelta(minutes=4),)
    assert r.cme.fill_rows[eth.id] == {T + timedelta(minutes=4): (met.id, "METZ2026")}
    assert r.candles.frame(met, Timeframe.M1).is_empty()
    assert r.candles.frame(r.by_key("BTC@cme-continuous"), Timeframe.M1).is_empty()


def test_neither_micro_contract_fills_the_other_coin() -> None:
    end = T + timedelta(days=1)
    asked = {
        p.root: {s for r in _requests(p, T, end) for s in r} for p in (BTC_PRODUCT, ETH_PRODUCT)
    }
    assert asked == {
        "BTC": {"BTC.v.0", "BTC.v.1", "MBT.v.0"},
        "ETH": {"ETH.v.0", "ETH.v.1", "MET.v.0"},
    }


def _requests(product: CmeProduct, lo: datetime, hi: datetime) -> list[tuple[str, ...]]:
    return [r.symbols for r in CmeBackfill.requests_for(product, lo, hi)]


def test_the_price_step_of_2021_is_only_logged(caplog: pytest.LogCaptureFixture) -> None:
    start = datetime(2021, 6, 7, 10, 0, tzinfo=UTC)
    r = rig(ether_client(start=start, tick=0.25))
    with caplog.at_level(logging.ERROR):
        r.ingest.window(
            ETH_PRODUCT, start, start + timedelta(minutes=10), r.guard(), now=NOW, resample=True
        )
    assert "definition has tick_size 0.25" in caplog.text
    assert r.candles.frame(r.by_key(CME_ETH.key), Timeframe.M1).height == 9
    # before MET existed: nothing asked of it, nothing filled
    assert r.client.fetched()[0].symbols == ("ETH.v.0", "ETH.v.1")


def test_ether_gaps_are_priced_against_ether_spot() -> None:
    settings = AnalysisSettings()
    assert "ETH" in settings.gaps.markets
    assert spot_key_for(CME_ETH, settings) == ETH_BINANCE.key
    assert spot_key_for(CME_BTC_P, settings) == BINANCE.key
    assert spot_key_for(ETH_BYBIT, settings) is None


@pytest.mark.parametrize(("filler", "coin"), [("MBT", "BTC"), ("MET", "ETH")])
def test_a_filler_is_refused_as_a_product(
    filler: str, coin: str, capsys: pytest.CaptureFixture[str]
) -> None:
    deps, fake, _ = cme_cli()
    assert run_cme(deps, "backfill", f"{filler}@cme-continuous") == 2
    assert fake.requests == []
    gaps_deps, _, _ = gaps_cli()
    argv = ["gaps", "history", f"{filler}@cme-continuous"]
    assert main(argv, gaps_deps=lambda: gaps_deps) == 2
    said = f"{filler} is only a fill-in source for {coin}"
    assert capsys.readouterr().err.count(said) == 2
