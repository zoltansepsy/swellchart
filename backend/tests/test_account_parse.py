"""Reading Bybit's answers (M9·1): the documented shapes, the odd values, and nothing but a result
or a `BybitError` for anything at all."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.account import parse
from swellchart.account.errors import BybitError
from swellchart.account.model import CoinBalance
from swellchart.domain import FillKind, FillSide, MarginMode, Side
from tests.bybit_fakes import (
    ACCOUNT_INFO,
    EXECUTION,
    FEE_RATE,
    NOW,
    ORDER,
    POSITION,
    QUERY_API,
    WALLET,
    FakeBybit,
    ok,
    reader,
)


def dec(value: str) -> Decimal:
    return Decimal(value)


def refused(call: Callable[[], object], field: str) -> None:
    with pytest.raises(BybitError) as failed:
        call()
    assert failed.value.kind == "unexpected"
    assert str(failed.value) == f"unexpected ({field}, code None)"
    assert failed.value.__context__ is None


def test_the_documented_examples() -> None:
    fake = FakeBybit()
    bybit = reader(fake)
    facts = bybit.key_facts()
    assert (facts.read_only, facts.key_type, facts.can_withdraw, facts.ip_bound) == (
        True,
        1,
        False,
        True,
    )
    assert (facts.expires_at, facts.uid) == (None, "24617700")
    assert "24617700" not in repr(facts)
    info = bybit.account_info()
    assert (info.unified_status, info.margin_mode) == (5, MarginMode.ISOLATED)
    wallet = bybit.wallet()
    assert wallet.equity_usd == dec("3.31216591")
    assert wallet.coins == (
        CoinBalance("USDT", dec("2.5"), dec("2.5"), dec("2.49"), dec("0"), None),
    )
    [position] = bybit.positions()
    assert (position.symbol, position.side, position.qty, position.entry_price) == (
        "BTCUSDT",
        Side.LONG,
        dec("0.01"),
        dec("43000.5"),
    )
    assert (position.liq_price, position.stop_loss, position.take_profit) == (
        None,
        dec("41000"),
        None,
    )
    assert (position.settle_coin, position.margin, position.unrealised_pnl) == (
        "USDT",
        dec("86"),
        dec("-1.2"),
    )
    assert position.opened_at == datetime(2023, 12, 19, 15, 33, 20, tzinfo=UTC)
    [order] = bybit.orders()
    assert (order.side, order.stop_type, order.price, order.trigger_price) == (
        FillSide.SELL,
        "StopLoss",
        None,
        dec("41000"),
    )
    fills = bybit.fills(NOW - timedelta(days=7), NOW, 20)
    assert fills is not None
    [fill] = fills
    assert (fill.kind, fill.closed_qty, fill.fee, fill.fee_coin, fill.maker) == (
        FillKind.TRADE,
        dec("0"),
        dec("0.2365"),
        "USDT",
        False,
    )
    fees = bybit.fee_rates()
    assert (fees.maker, fees.taker) == (dec("0.0002"), dec("0.00055"))
    assert [dict(r.url.params) for r in fake.requests[3:]] == [
        {"category": "linear", "settleCoin": "USDT", "limit": "200"},
        {"category": "linear", "settleCoin": "USDC", "limit": "200"},
        {"category": "linear", "settleCoin": "USDT", "openOnly": "0", "limit": "50"},
        {"category": "linear", "settleCoin": "USDC", "openOnly": "0", "limit": "50"},
        {
            "category": "linear",
            "startTime": str(int((NOW - timedelta(days=7)).timestamp() * 1000)),
            "endTime": str(int(NOW.timestamp() * 1000)),
            "limit": "100",
        },
        {"category": "linear", "symbol": "BTCUSDT"},
    ]


def test_more_fill_pages_than_allowed_give_none_of_them() -> None:
    fake = FakeBybit()
    fake.pages["/v5/execution/list"] = {"": [[EXECUTION], [EXECUTION]]}
    bybit = reader(fake)
    assert bybit.fills(NOW, NOW, 1) is None
    found = bybit.fills(NOW, NOW, 2)
    assert found is not None
    assert len(found) == 2


def test_endless_position_pages_are_an_error() -> None:
    fake = FakeBybit()
    fake.pages["/v5/position/list"] = {"USDT": [[POSITION]] * 51}
    with pytest.raises(BybitError):
        reader(fake).positions()


def test_one_unreadable_position_fails_the_read() -> None:
    fake = FakeBybit()
    fake.script["/v5/position/list"] = [ok({"list": [POSITION, {**POSITION, "avgPrice": ""}]})]
    with pytest.raises(BybitError):
        reader(fake).positions()


@pytest.mark.parametrize("raw", ["", None, "0", "0.00", "-0.0", "0E-100"])
def test_empty_and_zero_mean_unset(raw: str | None) -> None:
    assert parse.decimal_or_none(raw, "x") is None


@pytest.mark.parametrize(
    "raw",
    ["NaN", "Infinity", "-Infinity", "sNaN", "1e31", "1E-31", "1e999", "9" * 41, " 1", "1_000",
     "0x10", "1.", ".5", 1, 1.5, True, ["1"], {}],
    ids=repr,
)  # fmt: skip
def test_an_odd_number_is_refused_without_its_value(raw: object) -> None:
    refused(lambda: parse.decimal_or_none(raw, "x"), "x")
    refused(lambda: parse.decimal_of(raw, "x"), "x")


@pytest.mark.parametrize(
    "field", ["symbol", "side", "size", "avgPrice", "positionIdx", "autoAddMargin"]
)
def test_a_position_needs_its_fields(field: str) -> None:
    row = {k: v for k, v in POSITION.items() if k != field}
    refused(lambda: parse.position(row, "USDT"), field)


def test_no_position_is_skipped_quietly() -> None:
    assert parse.position({**POSITION, "side": ""}, "USDT") is None
    assert parse.position({**POSITION, "size": "0"}, "USDT") is None
    refused(lambda: parse.position({**POSITION, "side": "buy"}, "USDT"), "side")
    refused(lambda: parse.position({**POSITION, "size": "-1"}, "USDT"), "size")
    refused(lambda: parse.position({**POSITION, "positionIdx": 3}, "USDT"), "positionIdx")
    refused(lambda: parse.position({**POSITION, "positionIdx": True}, "USDT"), "positionIdx")
    refused(lambda: parse.position({**POSITION, "stopLoss": "-1"}, "USDT"), "stopLoss")


def test_hedge_mode_and_the_optional_fields() -> None:
    short = parse.position(
        {k: POSITION[k] for k in ("symbol", "avgPrice", "size")}
        | {"side": "Sell", "positionIdx": 2, "autoAddMargin": 1},
        "USDC",
    )
    assert short is not None
    assert (short.side, short.position_idx, short.settle_coin) == (Side.SHORT, 2, "USDC")
    assert (short.stop_loss, short.liq_price, short.opened_at, short.auto_add_margin) == (
        None,
        None,
        None,
        True,
    )


def test_fills_that_are_not_trades() -> None:
    assert parse.fill({**EXECUTION, "execType": "Funding"}) is None
    assert parse.fill({**EXECUTION, "execType": "UNKNOWN"}) is None
    assert parse.fill({**EXECUTION, "execQty": "0"}) is None
    kinds = {
        "BustTrade": FillKind.LIQUIDATION,
        "Settle": FillKind.SETTLEMENT,
        "New": FillKind.OTHER,
    }
    for raw, kind in kinds.items():
        found = parse.fill({**EXECUTION, "execType": raw, "symbol": "BTCPERP"})
        assert found is not None
        assert (found.kind, found.fee_coin) == (kind, "USDC")
    refused(lambda: parse.fill({**EXECUTION, "closedSize": "1"}), "closedSize")
    refused(lambda: parse.fill({**EXECUTION, "execTime": "0"}), "execTime")
    refused(lambda: parse.fill({**EXECUTION, "execId": "a\x00"}), "execId")


@pytest.mark.parametrize(
    "field",
    ["execId", "orderId", "symbol", "side", "execQty", "execPrice", "execTime", "execType"],
)
def test_a_fill_needs_its_fields(field: str) -> None:
    refused(lambda: parse.fill({k: v for k, v in EXECUTION.items() if k != field}), field)


@pytest.mark.parametrize("field", ["symbol", "side", "positionIdx", "orderStatus"])
def test_an_order_needs_its_fields(field: str) -> None:
    refused(lambda: parse.order({k: v for k, v in ORDER.items() if k != field}), field)


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"readOnly": None}, "readOnly"),
        ({"readOnly": True}, "readOnly"),
        ({"readOnly": "1"}, "readOnly"),
        ({"type": None}, "type"),
        ({"type": "1"}, "type"),
        ({"permissions": None}, "permissions"),
        ({"permissions": []}, "permissions"),
        ({"permissions": {}}, "permissions.Wallet"),
        ({"permissions": {"Wallet": "Withdraw"}}, "permissions.Wallet"),
        ({"permissions": {"Wallet": [1]}}, "permissions.Wallet"),
        ({"ips": "*"}, "ips"),
        ({"ips": [None]}, "ips"),
        ({"ips": ["everywhere"]}, "ips"),
        ({"ips": ["203.0.113.0/24"]}, "ips"),
        ({"userID": None}, "userID"),
        ({"userID": True}, "userID"),
        ({"expiredAt": "soon"}, "expiredAt"),
        ({"expiredAt": "2027-01-01T00:00:00"}, "expiredAt"),
        ({"expiredAt": 1}, "expiredAt"),
    ],
)
def test_what_cannot_be_read_is_not_fine(change: dict[str, Any], field: str) -> None:
    refused(lambda: parse.key_facts({**QUERY_API, **change}), field)


@pytest.mark.parametrize("field", ["readOnly", "type", "permissions", "ips", "userID"])
def test_a_missing_key_field_is_not_fine(field: str) -> None:
    refused(lambda: parse.key_facts({k: v for k, v in QUERY_API.items() if k != field}), field)


@pytest.mark.parametrize(
    ("ips", "bound"),
    [
        (None, False),
        ([], False),
        (["*"], False),
        (["203.0.113.7", "*"], False),
        ([""], False),
        (["0.0.0.0"], False),  # noqa: S104
        (["::"], False),
        (["203.0.113.7", "2001:db8::1"], True),
    ],
)
def test_ip_binding(ips: list[str] | None, bound: bool) -> None:
    assert parse.key_facts({**QUERY_API, "ips": ips}).ip_bound is bound


@pytest.mark.parametrize(
    "entry", ["Withdraw", "withdraw", " WITHDRAWAL ", "SubMemberWithdraw", "FiatWithdraw"]
)
def test_withdraw_in_any_spelling(entry: str) -> None:
    facts = parse.key_facts({**QUERY_API, "permissions": {"Wallet": ["AccountTransfer", entry]}})
    assert facts.can_withdraw


def test_the_row_asked_for_is_the_one_read() -> None:
    [unified] = WALLET["list"]
    fund = {**unified, "accountType": "FUND", "totalEquity": "999"}
    assert parse.wallet({"list": [fund, unified]}).equity_usd == dec("3.31216591")
    [btc] = FEE_RATE["list"]
    eth = {**btc, "symbol": "ETHUSDT", "takerFeeRate": "0.9"}
    assert parse.fee_rates({"list": [eth, btc]}).taker == dec("0.00055")
    refused(lambda: parse.wallet({"list": [fund]}), "accountType")
    refused(lambda: parse.wallet({"list": []}), "accountType")
    refused(lambda: parse.fee_rates({"list": [eth]}), "symbol")


def test_an_expiry_date() -> None:
    facts = parse.key_facts({**QUERY_API, "expiredAt": "2027-03-01T12:00:00Z"})
    assert facts.expires_at == datetime(2027, 3, 1, 12, tzinfo=UTC)


JSON = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=True)
    | st.text(max_size=20)
    | st.sampled_from(["", "0", "1", "-1", "NaN", "1e999", "99999999999999", "Buy", "Trade", "*"]),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=8), inner),
    max_leaves=8,
)

EXAMPLES: list[tuple[Callable[[Any], object], dict[str, Any]]] = [
    (parse.key_facts, QUERY_API),
    (parse.account_info, ACCOUNT_INFO),
    (parse.wallet, WALLET),
    (
        parse.wallet,
        {
            "list": [
                {
                    "accountType": "UNIFIED",
                    "totalEquity": "1",
                    "coin": [WALLET["list"][0]["coin"][0]],
                }
            ]
        },
    ),
    (parse.fee_rates, FEE_RATE),
    (lambda row: parse.position(row, "USDT"), POSITION),
    (parse.order, ORDER),
    (parse.fill, EXECUTION),
]


@settings(max_examples=200, deadline=None)
@given(st.data())
def test_anything_gives_a_result_or_a_bybit_error(data: st.DataObject) -> None:
    read, example = data.draw(st.sampled_from(EXAMPLES))
    changed = dict(example) | data.draw(
        st.dictionaries(st.sampled_from(sorted(example)), JSON, max_size=3)
    )
    raw = data.draw(st.just(changed) | JSON)
    with contextlib.suppress(BybitError):
        read(raw)
