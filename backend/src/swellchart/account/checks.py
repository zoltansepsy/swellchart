"""Pure decisions about a member's key and account (spec: Key and permissions). Unknown means no:
what cannot be read is never "fine" (`parse` refuses it first)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

from swellchart.account.errors import ErrorKind
from swellchart.account.model import AccountInfo, KeyFacts
from swellchart.domain import AccountReason, AccountStatus

EXPIRY_WARNINGS_DAYS = (14, 2)
PERSONAL_KEY_TYPE = 1


def refusal(facts: KeyFacts) -> AccountReason | None:
    """Why this key is refused and deleted at once; None when it may be used."""
    if not facts.read_only:
        return AccountReason.NOT_READ_ONLY
    if facts.can_withdraw:
        return AccountReason.CAN_WITHDRAW
    if facts.key_type != PERSONAL_KEY_TYPE:
        return AccountReason.THIRD_PARTY_KEY
    if not facts.ip_bound:
        return AccountReason.IP_NOT_BOUND
    return None


def unified_status(status: int) -> bool:
    """Bybit's `unifiedMarginStatus`: 3 to 6 is a unified trading account, 1 a classic one."""
    return 3 <= status <= 6


def unified(info: AccountInfo) -> bool:
    return unified_status(info.unified_status)


def kept_warning(
    warned: int | None, warned_for: datetime | None, expires_at: datetime | None
) -> int | None:
    """What `expiry_warned_days` still means for a key that now expires at `expires_at`.

    A warning belongs to one expiry: `warned_for`, the `key_expires_at` stored with it. A key can
    get a new one (Bybit sets 7 days after a password change; the member renews it at Bybit), so
    when the expiry changes or disappears the warnings start again. Whoever stores a new
    `key_expires_at` must store this, or the warning due now, in the same write.
    """
    if expires_at is None or expires_at != warned_for:
        return None
    return warned


def expiry_warning(
    expires_at: datetime | None,
    warned: int | None,
    warned_for: datetime | None,
    now: datetime,
) -> int | None:
    """Which warning (14 or 2 days) is due now, each once per expiry. `warned` is the last one
    given, `warned_for` the expiry it was about (the stored `key_expires_at`)."""
    if expires_at is None:
        return None
    warned = kept_warning(warned, warned_for, expires_at)
    left = expires_at - now
    first, last = EXPIRY_WARNINGS_DAYS
    if left <= timedelta(days=last):
        return None if warned == last else last
    if left <= timedelta(days=first):
        return first if warned is None else None
    return None


def verdict(kind: ErrorKind) -> tuple[AccountStatus, AccountReason, int]:
    """What a failed read means, and after how many rounds in a row with the same kind it counts."""
    match kind:
        case "rejected":
            return AccountStatus.STOPPED, AccountReason.KEY_REJECTED, 3
        case "expired":
            return AccountStatus.STOPPED, AccountReason.KEY_EXPIRED, 3
        case "ip":
            return AccountStatus.BLOCKED, AccountReason.IP_MISMATCH, 2
        case "permission":
            return AccountStatus.BLOCKED, AccountReason.MISSING_PERMISSION, 2
        case "not_unified":
            return AccountStatus.BLOCKED, AccountReason.NOT_UNIFIED, 2
        case "restricted":
            return AccountStatus.BLOCKED, AccountReason.RESTRICTED, 2
        case "busy" | "banned":
            return AccountStatus.FAILING, AccountReason.RATE_LIMITED, 2
        case "unavailable":
            return AccountStatus.FAILING, AccountReason.UNAVAILABLE, 2
        case "relay":
            return AccountStatus.FAILING, AccountReason.RELAY_DOWN, 2
        case "clock":
            return AccountStatus.FAILING, AccountReason.CLOCK, 2
        case "unexpected":
            return AccountStatus.FAILING, AccountReason.UNEXPECTED_ANSWER, 2


def uid_digest(account_id: int, uid: str) -> str:
    """Tells a key of another Bybit user from a new key of the same one. Not anonymous: Bybit's
    user ids can be guessed. It only keeps the plain id out of the table."""
    return hashlib.sha256(f"{account_id}:{uid}".encode()).hexdigest()
