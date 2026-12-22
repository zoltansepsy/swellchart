from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from swellchart.data.cme import detect_rolls
from swellchart.data.frame import Candle
from tests.data_fakes import minute_bars

T = datetime(2026, 12, 10, 23, 58, tzinfo=UTC)
ROW = (100.0, 101.0, 99.0, 100.5)


def bars(contracts: list[str | None], start: datetime = T):  # type: ignore[no-untyped-def]
    rows = [(100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i) for i in range(len(contracts))]
    return minute_bars(start, rows, contract=contracts)


def candle(contract: str | None, close: float = 7.0) -> Candle:
    return Candle(T - timedelta(minutes=1), 6.0, 8.0, 5.0, close, 1.0, contract, False)


def test_no_roll() -> None:
    assert detect_rolls(bars(["A", "A", "A"]), before=None) == []
    assert detect_rolls(bars(["A", "A"]), before=candle("A")) == []
    assert detect_rolls(bars([]), before=None) == []


def test_a_roll_mid_window() -> None:
    (roll,) = detect_rolls(bars(["A", "A", "B", "B"]), before=None)
    assert roll.ts == T + timedelta(minutes=2)
    assert (roll.from_contract, roll.to_contract) == ("A", "B")
    assert roll.last_price_from == 101.5  # close of bar 1
    assert roll.first_price_to == 102.0  # open of bar 2


def test_a_roll_at_the_first_bar_against_before() -> None:
    (roll,) = detect_rolls(bars(["B", "B"]), before=candle("A", close=7.0))
    assert roll.ts == T
    assert roll.last_price_from == 7.0
    assert roll.first_price_to == 100.0


def test_a_roll_back_is_two_rolls() -> None:
    rolls = detect_rolls(bars(["A", "B", "A"]), before=None)
    assert [(r.from_contract, r.to_contract) for r in rolls] == [("A", "B"), ("B", "A")]


def test_a_missing_contract_is_an_error() -> None:
    with pytest.raises(ValueError, match="contract_symbol"):
        detect_rolls(bars(["A", None]), before=None)
