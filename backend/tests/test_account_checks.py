"""The decisions about a key (M9·1; the table in the spec and the plan)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import get_args

import pytest

from swellchart.account import checks
from swellchart.account.errors import ErrorKind
from swellchart.account.model import AccountInfo, KeyFacts
from swellchart.domain import AccountReason, AccountStatus, MarginMode

NOW = datetime(2026, 12, 23, tzinfo=UTC)
GOOD = KeyFacts(
    read_only=True, key_type=1, can_withdraw=False, ip_bound=True, expires_at=None, uid="1"
)


@pytest.mark.parametrize(
    ("facts", "reason"),
    [
        (GOOD, None),
        (replace(GOOD, read_only=False), AccountReason.NOT_READ_ONLY),
        (replace(GOOD, can_withdraw=True), AccountReason.CAN_WITHDRAW),
        (replace(GOOD, key_type=2), AccountReason.THIRD_PARTY_KEY),
        (replace(GOOD, key_type=0), AccountReason.THIRD_PARTY_KEY),
        (replace(GOOD, ip_bound=False), AccountReason.IP_NOT_BOUND),
        (
            replace(GOOD, read_only=False, can_withdraw=True, key_type=2, ip_bound=False),
            AccountReason.NOT_READ_ONLY,
        ),
    ],
)
def test_refusal(facts: KeyFacts, reason: AccountReason | None) -> None:
    assert checks.refusal(facts) is reason


@pytest.mark.parametrize(
    ("status", "unified"), [(1, False), (2, False), (3, True), (6, True), (7, False)]
)
def test_unified(status: int, unified: bool) -> None:
    assert checks.unified(AccountInfo(status, MarginMode.ISOLATED)) is unified


def test_expiry_warns_at_14_and_2_days_once_each() -> None:
    expires = NOW + timedelta(days=30)
    warned: int | None = None
    given = []
    for hour in range(31 * 24):
        due = checks.expiry_warning(expires, warned, NOW + timedelta(hours=hour))
        if due is not None:
            warned = due
            given.append((due, (expires - NOW - timedelta(hours=hour)).days))
    assert given == [(14, 14), (2, 2)]


def test_expiry_first_seen_late() -> None:
    assert checks.expiry_warning(NOW + timedelta(days=10), None, NOW) == 14
    assert checks.expiry_warning(NOW + timedelta(days=10), 14, NOW) is None
    assert checks.expiry_warning(NOW + timedelta(days=1), None, NOW) == 2
    assert checks.expiry_warning(NOW + timedelta(days=1), 2, NOW) is None
    assert checks.expiry_warning(None, None, NOW) is None


STOPPED, BLOCKED, FAILING = AccountStatus.STOPPED, AccountStatus.BLOCKED, AccountStatus.FAILING
TABLE: dict[str, tuple[AccountStatus, AccountReason, int]] = {
    "rejected": (STOPPED, AccountReason.KEY_REJECTED, 3),
    "expired": (STOPPED, AccountReason.KEY_EXPIRED, 3),
    "ip": (BLOCKED, AccountReason.IP_MISMATCH, 2),
    "permission": (BLOCKED, AccountReason.MISSING_PERMISSION, 2),
    "not_unified": (BLOCKED, AccountReason.NOT_UNIFIED, 2),
    "restricted": (BLOCKED, AccountReason.RESTRICTED, 2),
    "busy": (FAILING, AccountReason.RATE_LIMITED, 2),
    "banned": (FAILING, AccountReason.RATE_LIMITED, 2),
    "unavailable": (FAILING, AccountReason.UNAVAILABLE, 2),
    "clock": (FAILING, AccountReason.CLOCK, 2),
    "unexpected": (FAILING, AccountReason.UNEXPECTED_ANSWER, 2),
}


def test_every_error_kind_has_its_verdict() -> None:
    assert set(TABLE) == set(get_args(ErrorKind))
    for kind in get_args(ErrorKind):
        assert checks.verdict(kind) == TABLE[kind], kind


def test_the_digest_depends_on_the_account_and_the_user() -> None:
    digest = checks.uid_digest(1, "24617700")
    assert digest == checks.uid_digest(1, "24617700")
    assert digest not in (checks.uid_digest(2, "24617700"), checks.uid_digest(1, "24617701"))
    assert "24617700" not in digest
