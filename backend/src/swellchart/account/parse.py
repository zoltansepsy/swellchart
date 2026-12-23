"""Bybit's JSON into the account's types, strictly: an answer that cannot be read is an error, not
a guess. A silently skipped position would hide risk.

Every problem is a `BybitError("unexpected")` naming the field, never its value.
"""

from __future__ import annotations

import contextlib
import ipaddress
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from swellchart.account.errors import BybitError
from swellchart.account.model import (
    AccountInfo,
    CoinBalance,
    FeeRates,
    Fill,
    KeyFacts,
    OrderRead,
    PositionRead,
    Wallet,
)
from swellchart.domain import FillKind, FillSide, MarginMode, Side

Row = Mapping[str, Any]

FEE_SYMBOL = "BTCUSDT"  # whose fee tier is read

_DECIMAL = re.compile(r"-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]{1,3})?")
_MAX_EXPONENT = 30  # far beyond any price or amount, and well inside a float
_SIDES = {"Buy": FillSide.BUY, "Sell": FillSide.SELL}
_MARGIN_MODES = {
    "ISOLATED_MARGIN": MarginMode.ISOLATED,
    "REGULAR_MARGIN": MarginMode.CROSS,
    "PORTFOLIO_MARGIN": MarginMode.PORTFOLIO,
}
_FILL_KINDS = {
    "Trade": FillKind.TRADE,
    "AdlTrade": FillKind.ADL,
    "BustTrade": FillKind.LIQUIDATION,
    "Delivery": FillKind.SETTLEMENT,
    "Settle": FillKind.SETTLEMENT,
    "BlockTrade": FillKind.BLOCK,
}
_NOT_FILLS = frozenset({"Funding", "UNKNOWN"})


def _bad(name: str) -> BybitError:
    return BybitError("unexpected", name)


# Values -------------------------------------------------------------------------------------------


def decimal_of(raw: object, name: str) -> Decimal:
    """A required number, as Bybit writes numbers: in a string."""
    if not (isinstance(raw, str) and len(raw) <= 40 and _DECIMAL.fullmatch(raw)):
        raise _bad(name)
    value = Decimal(raw)
    if not value.is_finite() or (value and abs(value.adjusted()) > _MAX_EXPONENT):
        raise _bad(name)
    return value if value else Decimal(0)


def decimal_maybe(raw: object, name: str) -> Decimal | None:
    """None when Bybit gives none; zero is a figure."""
    return None if raw is None or raw == "" else decimal_of(raw, name)


def decimal_or_none(raw: object, name: str) -> Decimal | None:
    """None when Bybit gives none or zero, which is how it says "unset"."""
    return decimal_maybe(raw, name) or None


def _price(raw: object, name: str) -> Decimal | None:
    value = decimal_or_none(raw, name)
    if value is not None and value < 0:
        raise _bad(name)
    return value


def _positive(raw: object, name: str) -> Decimal:
    value = decimal_of(raw, name)
    if value <= 0:
        raise _bad(name)
    return value


def _text(raw: object, name: str, *, longest: int, empty: bool = False) -> str:
    if not (isinstance(raw, str) and len(raw) <= longest and raw.isprintable()):
        raise _bad(name)
    if not raw and not empty:
        raise _bad(name)
    return raw


def _int(raw: object, name: str) -> int:
    if type(raw) is not int:  # not isinstance: True == 1
        raise _bad(name)
    return raw


def _flag(raw: object, name: str) -> bool:
    """A boolean that may be missing."""
    if raw is None:
        return False
    if type(raw) is not bool:
        raise _bad(name)
    return raw


def _millis(raw: object, name: str) -> datetime | None:
    """A time in milliseconds; None when missing or 0."""
    if raw is None or raw == "":
        return None
    text = str(raw) if type(raw) is int else raw
    if not (isinstance(text, str) and re.fullmatch(r"[0-9]{1,14}", text)):
        raise _bad(name)
    if int(text) == 0:
        return None
    try:
        return datetime.fromtimestamp(int(text) / 1000, UTC)
    except (ValueError, OverflowError, OSError):
        pass
    raise _bad(name)


def _object(raw: object, name: str) -> Row:
    if not isinstance(raw, dict):
        raise _bad(name)
    return raw


def _list(raw: object, name: str) -> Sequence[Any]:
    if not isinstance(raw, list):
        raise _bad(name)
    return raw


def _side(raw: object, name: str) -> FillSide:
    if not isinstance(raw, str) or raw not in _SIDES:
        raise _bad(name)
    return _SIDES[raw]


def _position_idx(raw: object) -> int:
    value = _int(raw, "positionIdx")
    if value not in (0, 1, 2):
        raise _bad("positionIdx")
    return value


def _row_of(result: object, field: str, value: str) -> Row:
    """The row of `list` that is what was asked for: never just the first one."""
    for raw in _list(_object(result, "result").get("list"), "list"):
        row = _object(raw, "list")
        if row.get(field) == value:
            return row
    raise _bad(field)


# The key and the account --------------------------------------------------------------------------


def key_facts(result: object) -> KeyFacts:
    """`/v5/user/query-api`. A missing or odd permission field never counts as "fine"."""
    row = _object(result, "result")
    permissions = _object(row.get("permissions"), "permissions")
    wallet = _list(permissions.get("Wallet"), "permissions.Wallet")
    if not all(isinstance(entry, str) for entry in wallet):
        raise _bad("permissions.Wallet")
    if "ips" not in row:
        raise _bad("ips")
    uid = row.get("userID")
    if type(uid) is int:
        uid = str(uid)
    if not (isinstance(uid, str) and re.fullmatch(r"[0-9]{1,30}", uid)):
        raise _bad("userID")
    return KeyFacts(
        read_only=_int(row.get("readOnly"), "readOnly") == 1,
        key_type=_int(row.get("type"), "type"),
        can_withdraw=any("withdraw" in entry.lower() for entry in wallet),
        ip_bound=_ip_bound(row["ips"]),
        expires_at=_expiry(row.get("expiredAt")),
        uid=uid,
    )


def _ip_bound(raw: object) -> bool:
    """Whether every address the key may be used from is named. Empty, null and `*` are not."""
    if raw is None:
        return False
    entries = _list(raw, "ips")
    if not all(isinstance(entry, str) for entry in entries):
        raise _bad("ips")
    if not entries or any("*" in entry or not entry.strip() for entry in entries):
        return False
    bound = True
    for entry in entries:
        address = None
        with contextlib.suppress(ValueError):
            address = ipaddress.ip_address(entry.strip())
        if address is None:
            raise _bad("ips")
        bound = bound and not address.is_unspecified  # 0.0.0.0 names no one
    return bound


def _expiry(raw: object) -> datetime | None:
    """A key that does not expire answers 1970."""
    if raw is None or raw == "":
        return None
    when = None
    if isinstance(raw, str) and len(raw) <= 40:
        with contextlib.suppress(ValueError):
            when = datetime.fromisoformat(raw)
    if when is None or when.tzinfo is None:
        raise _bad("expiredAt")
    if when.year < 2000:
        return None
    if when.year > 9000:  # no room for arithmetic near the end of time
        raise _bad("expiredAt")
    return when.astimezone(UTC)


def account_info(result: object) -> AccountInfo:
    row = _object(result, "result")
    mode = row.get("marginMode")
    if not isinstance(mode, str) or mode not in _MARGIN_MODES:
        raise _bad("marginMode")
    status = _int(row.get("unifiedMarginStatus"), "unifiedMarginStatus")
    if not 0 <= status <= 100:
        raise _bad("unifiedMarginStatus")
    return AccountInfo(unified_status=status, margin_mode=_MARGIN_MODES[mode])


def wallet(result: object) -> Wallet:
    account = _row_of(result, "accountType", "UNIFIED")
    coins = account.get("coin")
    return Wallet(
        equity_usd=decimal_of(account.get("totalEquity"), "totalEquity"),
        coins=() if coins is None else tuple(_coin(c) for c in _list(coins, "coin")),
    )


def _coin(raw: object) -> CoinBalance:
    row = _object(raw, "coin")
    return CoinBalance(
        coin=_text(row.get("coin"), "coin", longest=20),
        wallet=decimal_maybe(row.get("walletBalance"), "walletBalance"),
        equity=decimal_maybe(row.get("equity"), "equity"),
        usd_value=decimal_maybe(row.get("usdValue"), "usdValue"),
        position_im=decimal_maybe(row.get("totalPositionIM"), "totalPositionIM"),
        order_im=decimal_maybe(row.get("totalOrderIM"), "totalOrderIM"),
    )


def fee_rates(result: object) -> FeeRates:
    row = _row_of(result, "symbol", FEE_SYMBOL)
    maker = decimal_of(row.get("makerFeeRate"), "makerFeeRate")
    taker = decimal_of(row.get("takerFeeRate"), "takerFeeRate")
    if not (-1 < maker < 1 and -1 < taker < 1):
        raise _bad("feeRate")
    return FeeRates(maker=maker, taker=taker)


# Positions, orders, fills -------------------------------------------------------------------------


def position(raw: object, settle_coin: str) -> PositionRead | None:
    """None for an entry without a position (side "" or size 0)."""
    row = _object(raw, "position")
    side = row.get("side")
    size = decimal_of(row.get("size"), "size")
    if side == "" or size == 0:
        return None
    if size < 0:
        raise _bad("size")
    margin = decimal_maybe(row.get("positionIM"), "positionIM")
    if margin is not None and margin < 0:
        raise _bad("positionIM")
    added = _int(row.get("autoAddMargin"), "autoAddMargin")  # "on" can lose more than its margin
    if added not in (0, 1):
        raise _bad("autoAddMargin")
    return PositionRead(
        symbol=_text(row.get("symbol"), "symbol", longest=60),
        position_idx=_position_idx(row.get("positionIdx")),
        side=Side.LONG if _side(side, "side") is FillSide.BUY else Side.SHORT,
        qty=size,
        entry_price=_positive(row.get("avgPrice"), "avgPrice"),
        mark_price=_price(row.get("markPrice"), "markPrice"),
        liq_price=_price(row.get("liqPrice"), "liqPrice"),
        leverage=_price(row.get("leverage"), "leverage"),
        margin=margin,
        settle_coin=settle_coin,
        auto_add_margin=added == 1,
        unrealised_pnl=decimal_maybe(row.get("unrealisedPnl"), "unrealisedPnl"),
        stop_loss=_price(row.get("stopLoss"), "stopLoss"),
        take_profit=_price(row.get("takeProfit"), "takeProfit"),
        trailing_stop=_price(row.get("trailingStop"), "trailingStop"),
        opened_at=_millis(row.get("openTime"), "openTime"),
    )


def order(raw: object) -> OrderRead:
    row = _object(raw, "order")
    direction = row.get("triggerDirection")
    direction = 0 if direction is None else _int(direction, "triggerDirection")
    if direction not in (0, 1, 2):
        raise _bad("triggerDirection")
    stop_type = row.get("stopOrderType")
    if stop_type == "UNKNOWN":  # what Bybit answers for a plain order
        stop_type = ""
    return OrderRead(
        symbol=_text(row.get("symbol"), "symbol", longest=60),
        position_idx=_position_idx(row.get("positionIdx")),
        side=_side(row.get("side"), "side"),
        status=_text(row.get("orderStatus"), "orderStatus", longest=40),
        stop_type=""
        if stop_type is None
        else _text(stop_type, "stopOrderType", longest=40, empty=True),
        qty=_price(row.get("qty"), "qty"),
        price=_price(row.get("price"), "price"),
        trigger_price=_price(row.get("triggerPrice"), "triggerPrice"),
        trigger_direction=direction,
        reduce_only=_flag(row.get("reduceOnly"), "reduceOnly"),
        close_on_trigger=_flag(row.get("closeOnTrigger"), "closeOnTrigger"),
    )


def fill(raw: object) -> Fill | None:
    """None for what is not a fill (funding, an unknown type, no quantity)."""
    row = _object(raw, "execution")
    exec_type = _text(row.get("execType"), "execType", longest=40)
    if exec_type in _NOT_FILLS:
        return None
    qty = decimal_of(row.get("execQty"), "execQty")
    if qty == 0:
        return None
    if qty < 0:
        raise _bad("execQty")
    ts = _millis(row.get("execTime"), "execTime")
    if ts is None:
        raise _bad("execTime")
    closed = decimal_maybe(row.get("closedSize"), "closedSize") or Decimal(0)
    if not 0 <= closed <= qty:
        raise _bad("closedSize")
    symbol = _text(row.get("symbol"), "symbol", longest=60)
    fee_coin = row.get("feeCurrency")
    if fee_coin is None or fee_coin == "":
        # Linear fees are in the settle coin: USDT's symbols name it, USDC's (BTCPERP) do not.
        fee_coin = "USDT" if "USDT" in symbol else "USDC"
    maker = row.get("isMaker")
    return Fill(
        exec_id=_text(row.get("execId"), "execId", longest=100),
        order_id=_text(row.get("orderId"), "orderId", longest=100, empty=True),
        symbol=symbol,
        ts=ts,
        side=_side(row.get("side"), "side"),
        kind=_FILL_KINDS.get(exec_type, FillKind.OTHER),
        qty=qty,
        price=_positive(row.get("execPrice"), "execPrice"),
        closed_qty=closed,
        fee=decimal_maybe(row.get("execFee"), "execFee") or Decimal(0),
        fee_coin=_text(fee_coin, "feeCurrency", longest=20),
        maker=_flag(maker, "isMaker"),
    )
