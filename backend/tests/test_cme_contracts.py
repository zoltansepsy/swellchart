from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from swellchart.data.cme import (
    CME_MBT,
    CME_PRODUCTS,
    ContractInfo,
    check_definition,
    contract_from_raw,
    contract_key,
    contract_symbol,
    equivalent_contract,
    product_for,
)
from tests.data_fakes import CME_BTC, CME_ES, INSTRUMENTS


def test_contract_symbol() -> None:
    assert contract_symbol("BTC", 2026, 12) == "BTCZ2026"
    assert contract_symbol("ES", 2027, 3) == "ESH2027"
    with pytest.raises(ValueError, match="month"):
        contract_symbol("BTC", 2026, 13)
    assert contract_key("BTCZ2026") == "BTCZ2026@cme-future"


@pytest.mark.parametrize(
    ("root", "raw", "on", "expected"),
    [
        ("BTC", "BTCF8", date(2017, 12, 5), (2018, 1)),
        ("GC", "GCZ7", date(2017, 12, 27), (2017, 12)),
        ("ES", "ESZ7", date(2026, 12, 21), (2027, 12)),
        ("CL", "CLF7", date(2026, 12, 21), (2027, 1)),
        ("ES", "ESZ27", date(2020, 1, 1), (2027, 12)),
    ],
)
def test_contract_from_raw(root: str, raw: str, on: date, expected: tuple[int, int]) -> None:
    assert contract_from_raw(root, raw, on) == expected


@pytest.mark.parametrize(("root", "raw"), [("ES", "ESZ"), ("ES", "NQZ7"), ("ES", "ESA7")])
def test_bad_raw_symbols(root: str, raw: str) -> None:
    with pytest.raises(ValueError, match="contract"):
        contract_from_raw(root, raw, date(2026, 12, 21))


def test_equivalent_contract() -> None:
    assert equivalent_contract("MBTZ2026", "MBT", "BTC") == "BTCZ2026"
    with pytest.raises(ValueError, match="start"):
        equivalent_contract("ESZ2026", "MBT", "BTC")


def test_products() -> None:
    keys = {i.key for i in INSTRUMENTS}
    assert [p.key for p in CME_PRODUCTS] == [
        "BTC@cme-continuous",
        "ES@cme-continuous",
        "NQ@cme-continuous",
        "GC@cme-continuous",
        "CL@cme-continuous",
        "ETH@cme-continuous",
    ]
    assert CME_BTC.key in keys
    es = product_for("ES@cme-continuous")
    assert es.symbols == ("ES.v.0", "ES.v.1")
    assert CME_MBT.symbols == ("MBT.v.0",)
    assert product_for("BTC@cme-continuous").fill_from is CME_MBT
    with pytest.raises(KeyError):
        product_for("MBT@cme-continuous")


def info(tick: float | None, multiplier: float | None) -> ContractInfo:
    return ContractInfo(
        "ES", "ESZ2026", "ESZ6", 101, datetime(2026, 12, 18, tzinfo=UTC), tick, multiplier
    )


def test_definition_check() -> None:
    assert check_definition(CME_ES, info(0.25, 50)) == []
    assert check_definition(CME_ES, info(None, None)) == []
    (issue,) = check_definition(CME_ES, info(0.1, 50))
    assert (issue.field, issue.expected, issue.actual) == ("tick_size", 0.25, 0.1)
    assert [i.field for i in check_definition(CME_ES, info(0.5, 20))] == ["tick_size", "multiplier"]
