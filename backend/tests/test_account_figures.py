"""Which equity and fee are in force."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

from swellchart.account.figures import Figures, figures
from swellchart.account.model import StoredConnection
from swellchart.account.store import NoAccount
from swellchart.domain import AccountStatus
from swellchart.planner.sizing import SizingWarningCode
from swellchart.settings import UserSettings
from tests.account_figure_fakes import synced
from tests.conftest import TRADER_ID
from tests.match_fakes import clock

NOW = clock(12)
SECOND = timedelta(seconds=1)


def of(connection: StoredConnection | None, *, now: datetime = NOW, **risk: Any) -> Figures:
    overrides = {"risk": risk}
    return figures(UserSettings.from_overrides(overrides).risk, overrides, connection, now)


def test_the_members_own_figure_is_used_unless_they_choose_bybit() -> None:
    used = of(synced(NOW), account_equity_usd=15_000.0)
    assert (used.equity.source, used.equity.usd, used.equity.problem) == ("manual", 15_000.0, None)
    assert used.risk.account_equity_usd == 15_000.0
    used = of(synced(NOW), account_equity_usd=15_000.0, equity_source="bybit")
    assert (used.equity.source, used.equity.usd) == ("bybit", 20_000.0)
    assert (used.risk.account_equity_usd, used.manual_usd) == (20_000.0, 15_000.0)


@pytest.mark.parametrize(
    ("connection", "source", "problem"),
    [
        (None, "manual", "no_manual_figure"),
        (None, "bybit", "not_connected"),
        (synced(NOW, equity=None), "bybit", "not_read"),
        (synced(NOW, equity="0"), "bybit", "not_positive"),
        (synced(NOW, equity="-5"), "bybit", "not_positive"),
    ],
)
def test_there_is_no_fallback_from_one_source_to_the_other(
    connection: StoredConnection | None, source: str, problem: str
) -> None:
    typed: dict[str, Any] = {} if source == "manual" else {"account_equity_usd": 15_000.0}
    used = of(connection, equity_source=source, **typed)
    assert (used.equity.usd, used.equity.problem, used.risk.account_equity_usd) == (
        None,
        problem,
        None,
    )
    assert used.equity.message


def test_a_figure_is_old_one_second_after_fifteen_minutes() -> None:
    limit = NOW - timedelta(minutes=15)
    fresh = of(synced(limit), equity_source="bybit")
    assert (fresh.equity.old, fresh.warnings) == (False, ())
    old = of(synced(limit - SECOND), equity_source="bybit")
    assert (old.equity.old, old.equity.usd) == (True, 20_000.0)
    assert [(w.code, w.message) for w in old.warnings] == [
        (
            SizingWarningCode.ACCOUNT_EQUITY_OLD,
            "Sized on your Bybit equity as read on 2026-12-23 11:44 UTC: the sync was not "
            "working when this was sized.",
        )
    ]
    # A member's own figure has no age.
    assert of(synced(limit - SECOND), account_equity_usd=1.0).warnings == ()


def test_the_fee_is_the_members_own_then_the_taker_rate_of_their_tier_then_the_default() -> None:
    assert (of(None).fee.source, of(None).fee.per_side) == ("default", 0.0005)
    assert of(synced(NOW, taker=None)).fee.source == "default"
    used = of(synced(NOW))
    assert (used.fee.source, used.fee.per_side, used.risk.fee_per_side) == (
        "account",
        0.00055,
        0.00055,
    )
    own = of(synced(NOW), fee_per_side=0.0001)
    assert (own.fee.source, own.fee.per_side, own.fee.read_at) == ("own", 0.0001, None)
    assert of(synced(NOW, taker="-0.0001")).fee.per_side == 0.0


def test_a_fee_older_than_a_day_is_named() -> None:
    assert of(synced(NOW - timedelta(days=1))).warnings == ()
    used = of(synced(NOW - timedelta(days=1) - SECOND))
    assert (used.fee.old, used.fee.per_side) == (True, 0.00055)
    assert [w.code for w in used.warnings] == [SizingWarningCode.ACCOUNT_FEE_OLD]
    assert "as read on 2026-12-22 11:59 UTC" in used.warnings[0].message


def test_a_stopped_connection_keeps_its_last_figures() -> None:
    stopped = synced(NOW - timedelta(days=2), status=AccountStatus.STOPPED)
    used = of(stopped, equity_source="bybit")
    assert (used.equity.usd, used.equity.old, used.fee.source) == (20_000.0, True, "account")


def test_nobody_reads_nothing() -> None:
    assert NoAccount().connection(TRADER_ID) is None
    assert NoAccount().positions(TRADER_ID) == []
