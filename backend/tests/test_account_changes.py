"""Positions over time: episodes, events and the warnings between reads (M9·1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any

from swellchart.account.changes import PositionDiff, apply_flags, diff_positions, watch
from swellchart.account.model import ProtectedPosition, StoredPosition
from swellchart.domain import AlertType, MarginMode, Side
from tests.account_fakes import protected
from tests.bybit_fakes import NOW

ISOLATED = MarginMode.ISOLATED
MINUTE = timedelta(minutes=1)


def diff(
    old: Sequence[StoredPosition],
    new: Sequence[ProtectedPosition],
    mode: MarginMode = ISOLATED,
    minutes: int = 0,
) -> PositionDiff:
    at = NOW + minutes * MINUTE
    return diff_positions(old, new, mode, at, at)


def changes(found: PositionDiff) -> list[str]:
    return [payload["change"] for _, payload in found.events]


def test_opening_changing_and_closing() -> None:
    first = diff([], [protected(stop="41000")])
    assert changes(first) == ["opened"]
    [row] = first.rows
    assert (row.no_stop_since, row.read_at) == (None, NOW)

    # Price and profit move; nothing to tell.
    moved = protected(stop="41000", mark_price=Decimal("44000"), unrealised_pnl=Decimal("9"))
    same = diff(first.rows, [moved], minutes=5)
    assert (same.events, same.expire, same.gone) == ((), (), ())
    assert same.rows[0].mark_price == Decimal("44000")

    for change in (
        protected(stop="40000"),
        protected(stop="41000", qty=Decimal("0.02")),
        protected(stop="41000", leverage=Decimal("10")),
        protected(stop="41000", auto_add_margin=True),
        protected(stop="41000", trailing_stop=Decimal("5")),
    ):
        assert changes(diff(first.rows, [change])) == ["changed"], change

    closed = diff(first.rows, [])
    assert (changes(closed), closed.gone) == (["closed"], (("BTCUSDT", 0),))
    assert set(closed.expire) == {
        (AlertType.POSITION_NO_STOP, "BTCUSDT:0"),
        (AlertType.POSITION_NEAR_LIQUIDATION, "BTCUSDT:0"),
    }


def test_the_liquidation_price_counts_in_isolated_mode_only() -> None:
    [row] = diff([], [protected(liq_price=Decimal("30000"))]).rows
    moved = [protected(liq_price=Decimal("31000"))]
    assert changes(diff([row], moved)) == ["changed"]
    assert diff([row], moved, MarginMode.CROSS).events == ()


def test_a_flip_or_a_new_opening_is_another_episode() -> None:
    [row] = diff([], [protected()]).rows
    row = replace(row, no_stop_alerted_at=NOW, near_liq_at=NOW, instrument_id=3)
    for new in (protected(side=Side.SHORT), protected(opened_at=NOW)):
        found = diff([row], [new], minutes=5)
        assert changes(found) == ["closed", "opened"]
        [fresh] = found.rows
        assert (fresh.no_stop_since, fresh.no_stop_alerted_at, fresh.near_liq_at) == (
            NOW + 5 * MINUTE,
            None,
            None,
        )


def test_no_stop_is_remembered_until_a_stop_appears() -> None:
    [row] = diff([], [protected()]).rows
    assert row.no_stop_since == NOW
    row = replace(row, no_stop_alerted_at=NOW)
    [later] = diff([row], [protected()], minutes=5).rows
    assert (later.no_stop_since, later.no_stop_alerted_at) == (NOW, NOW)
    found = diff([later], [protected(stop="41000")], minutes=10)
    assert (found.rows[0].no_stop_since, found.rows[0].no_stop_alerted_at) == (None, None)
    assert found.expire == ((AlertType.POSITION_NO_STOP, "BTCUSDT:0"),)
    # A trailing stop may still wait for its activation price.
    [trailing] = diff([later], [protected(trailing_stop=Decimal("5"))], minutes=10).rows
    assert trailing.no_stop_since == NOW


def flags(
    row: StoredPosition,
    mark: str | None = None,
    mode: MarginMode = ISOLATED,
    after: timedelta = timedelta(),
    read: timedelta = timedelta(),
) -> list[tuple[str, bool]]:
    now = NOW + after
    marks = {} if mark is None else {("BTCUSDT", 0): Decimal(mark)}
    return [(f.flag, f.on) for f in watch([row], marks, mode, now - read, now)]


def position(**changed: Any) -> StoredPosition:
    [row] = diff([], [protected(stop="41000", **changed)]).rows
    return row


def test_no_stop_waits_two_minutes_and_fires_once() -> None:
    [row] = diff([], [protected()]).rows
    assert flags(row, after=timedelta(seconds=119)) == []
    assert flags(row, after=2 * MINUTE) == [("no_stop", True)]
    told = apply_flags([row], watch([row], {}, ISOLATED, NOW, NOW + 2 * MINUTE), NOW)
    assert flags(told[0], after=5 * MINUTE) == []


def test_near_liquidation_re_arms_beyond_six_per_cent() -> None:
    row = position(liq_price=Decimal("100"), mark_price=Decimal("120"))
    assert flags(row) == []
    assert flags(row, "105.1") == []
    assert flags(row, "105") == [("near_liquidation", True)]
    assert flags(row, "95") == [("near_liquidation", True)]  # a short, from below
    told = replace(row, near_liq_at=NOW)
    assert flags(told, "104") == []
    assert flags(told, "106") == []
    assert flags(told, "106.1") == [("near_liquidation", False)]


def test_cross_margin_no_liquidation_price_and_stale_data_say_nothing() -> None:
    row = position(liq_price=Decimal("100"), mark_price=Decimal("101"))
    assert flags(row) == [("near_liquidation", True)]
    assert flags(row, mode=MarginMode.CROSS) == []
    assert flags(replace(row, liq_price=None)) == []
    assert flags(row, read=timedelta(minutes=11)) == [("near_liquidation", True)]
    assert flags(row, read=timedelta(minutes=12)) == []
    assert watch([row], {}, ISOLATED, None, NOW) == []
