"""What an open position can lose."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from swellchart.account.live import read_live
from swellchart.account.model import StoredPosition
from swellchart.account.risk import RiskBasis, loss, position_risk, positions_usd
from swellchart.domain import MarginMode, Side
from swellchart.settings import RiskSettings, UserSettings
from tests.account_fakes import MemoryAccountStore
from tests.account_figure_fakes import connect, held, stops, synced, worked_positions
from tests.conftest import TRADER_ID
from tests.match_fakes import clock

NOW = clock(12)
# The taker rate of the worked example.
RISK = RiskSettings(fee_per_side=0.00055, slippage=0.0002)


def of(p: StoredPosition, mode: MarginMode | None = MarginMode.ISOLATED) -> tuple[Any, str]:
    found = position_risk(p, mode, RISK)
    return (-1.0 if found.usd is None else found.usd), found.basis.value


def test_the_worked_example() -> None:
    store = MemoryAccountStore()
    connect(store, TRADER_ID, synced(NOW), worked_positions(NOW))
    live = read_live(store, TRADER_ID, UserSettings().risk, {}, NOW)
    btc, eth, sol = (
        position_risk(p, MarginMode.ISOLATED, live.figures.risk) for p in live.positions
    )
    assert btc.usd == pytest.approx(212.2, abs=1e-6)
    assert eth.usd == pytest.approx(709.625, abs=1e-6)
    assert sol.usd == pytest.approx(150.0, abs=1e-6)
    assert [r.basis.value for r in (btc, eth, sol)] == ["stop", "liquidation", "margin"]
    assert positions_usd(live) == pytest.approx(1_071.825, abs=1e-6)
    connect(store, TRADER_ID, synced(NOW), worked_positions(NOW, eth_auto_add=True))
    live = read_live(store, TRADER_ID, UserSettings().risk, {}, NOW)
    assert positions_usd(live) is None


def test_partial_stops_count_for_what_they_close() -> None:
    p = held(
        "0.2", at=NOW, liq_price=Decimal(85_000), **stops(("94000", "0.05"), ("93000", "0.05"))
    )
    expected = (
        loss(Side.LONG, 0.05, 95_000, 94_000, RISK)
        + loss(Side.LONG, 0.05, 95_000, 93_000, RISK)
        + loss(Side.LONG, 0.1, 95_000, 85_000, RISK)
    )
    assert of(p) == (pytest.approx(expected), "liquidation")


def test_a_stop_in_profit_risks_nothing() -> None:
    assert of(held("1", at=NOW, stop="99000")) == (0.0, "stop")


@pytest.mark.parametrize("liq", [None, "96000"])
def test_without_a_liquidation_price_on_the_losing_side_the_margin_counts(
    liq: str | None,
) -> None:
    p = held(
        "2",
        at=NOW,
        liq_price=None if liq is None else Decimal(liq),
        margin=Decimal(300),
        **stops(("94000", "1")),
    )
    partial = loss(Side.LONG, 1, 95_000, 94_000, RISK)
    assert of(p) == (pytest.approx(partial + 150), "margin")
    assert of(replace(p, margin=None)) == (-1.0, "unknown")


def test_auto_add_margin_and_the_whole_account_have_no_limit_without_a_full_stop() -> None:
    covered = held("1", at=NOW, stop="94000", auto_add_margin=True)
    assert of(covered)[1] == "stop"
    bare = held("1", at=NOW, liq_price=Decimal(90_000), auto_add_margin=True)
    assert of(bare) == (-1.0, "unlimited")
    for mode in (MarginMode.CROSS, MarginMode.PORTFOLIO):
        liquidating = replace(bare, auto_add_margin=False)
        assert of(liquidating, mode) == (-1.0, "unlimited")
        assert of(held("1", at=NOW, stop="94000"), mode)[1] == "stop"
    # A key that is not checked yet counts as isolated.
    assert of(replace(bare, auto_add_margin=False), None)[1] == "liquidation"


_PRICE = st.integers(50, 150)
_QTY = st.integers(1, 20)


def made(
    side: Side, qty: int, stop: tuple[int, int] | None, liq: int | None, margin: int | None
) -> StoredPosition:
    return held(
        str(qty),
        side,
        at=NOW,
        entry="100",
        liq_price=None if liq is None else Decimal(liq),
        margin=None if margin is None else Decimal(margin),
        **({} if stop is None else stops((str(stop[0]), str(stop[1])))),
    )


@given(
    st.sampled_from(Side),
    _QTY,
    st.none() | st.tuples(_PRICE, _QTY),
    st.none() | _PRICE,
    st.none() | st.integers(0, 500),
)
def test_properties(
    side: Side, qty: int, stop: tuple[int, int] | None, liq: int | None, margin: int | None
) -> None:
    free = RiskSettings(fee_per_side=0, slippage=0)

    def risk(p: StoredPosition) -> float | None:
        return position_risk(p, MarginMode.ISOLATED, free).usd

    p = made(side, qty, stop, liq, margin)
    base = risk(p)
    assume(base is not None)
    assert base is not None
    assert base >= 0
    # A long and a short mirror each other around the entry.
    other = Side.SHORT if side is Side.LONG else Side.LONG
    mirrored = made(
        other,
        qty,
        None if stop is None else (200 - stop[0], stop[1]),
        None if liq is None else 200 - liq,
        margin,
    )
    assert risk(mirrored) == pytest.approx(base)
    if stop is not None:
        further = stop[0] - 1 if side is Side.LONG else stop[0] + 1
        assert (risk(made(side, qty, (further, stop[1]), liq, margin)) or 0) >= base - 1e-9
    else:
        assert risk(made(side, qty, (100, qty), liq, margin)) is not None
    if stop is None and liq is not None:
        assert (risk(made(side, qty + 1, stop, liq, margin)) or 0) >= base - 1e-9


def test_a_stop_never_turns_a_limited_risk_into_an_unlimited_one() -> None:
    bare = held("1", at=NOW, liq_price=Decimal(90_000))
    stopped = replace(bare, **stops(("94000", "0.5")))
    assert position_risk(stopped, MarginMode.ISOLATED, RISK).basis is not RiskBasis.UNLIMITED
