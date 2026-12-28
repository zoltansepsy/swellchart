"""The records the alert engine, sender, bot and API share."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from swellchart.domain import AlertReason, AlertStatus, AlertType, EventType
from swellchart.settings import AlertSettings

MAX_EVENT_AGE = timedelta(hours=1)  # older events are marked handled without alerts
# A gap event is also old when price formed, entered or filled the gap this long ago, however new
# its row is: after an outage, a backfill or a new market, the run that finds it writes it late.
MAX_GAP_AGE = timedelta(hours=24)
# An alert not sent this long after it was made is dropped, whatever held it. A wait the member's
# own settings ask for gets HELD_GRACE past its end, so quiet hours never expire one.
MAX_ALERT_AGE = timedelta(hours=24)
HELD_GRACE = timedelta(hours=1)
# A headline that could not be sent this soon is dropped: it is no longer news.
NEWS_MAX_AGE = timedelta(minutes=10)
# A message about a sudden move is of use only just after it.
MOVE_MAX_AGE = timedelta(minutes=10)
DONE_GRACE = timedelta(minutes=30)  # how long a handled event's marker is kept
PAUSE_MAX_AGE = timedelta(hours=6)  # an alert paused by a stale feed longer than this is dropped
CLAIM_TIMEOUT = timedelta(minutes=2)  # a claim older than this was left by a crash
TEST_ALERT_INTERVAL = timedelta(minutes=1)
# "Feed stale" waits this long: a short gap, such as two refused polls, ends before it is sent.
FEED_STALE_GRACE = timedelta(minutes=2)
FEED_ALERTS = (AlertType.FEED_STALE, AlertType.FEED_RECOVERED)
# Quiet hours never hold these.
UNHELD_ALERTS = (
    *FEED_ALERTS,
    AlertType.TEST,
    AlertType.ACCOUNT_KEY,
    AlertType.POSITION_NEAR_LIQUIDATION,
)
RETRY_DELAYS = (
    timedelta(seconds=10),
    timedelta(seconds=30),
    timedelta(minutes=2),
    timedelta(minutes=10),
    timedelta(minutes=30),
)
MAX_ATTEMPTS = 6
TELEGRAM_TEXT_LIMIT = 4096
LATE_AFTER = timedelta(minutes=2)  # an alert delivered later than this shows when it happened


@dataclass(frozen=True, slots=True)
class FeedEvent:
    """One `event` row."""

    id: int
    ts: datetime
    type: EventType
    ref_id: str | None
    user_id: UUID | None
    payload: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Recipient:
    """A member with a linked, unblocked chat."""

    user_id: UUID
    chat_id: int
    is_admin: bool
    settings: AlertSettings | None  # None: the stored overrides no longer validate


@dataclass(frozen=True, slots=True)
class BriefMember:
    """A member who can receive messages, for the daily brief."""

    user_id: UUID
    settings: AlertSettings  # the defaults (brief off) when the stored ones do not validate
    last_due_at: datetime | None  # when the last queued brief was due
    valid: bool = True  # False: the stored settings do not validate


@dataclass(frozen=True, slots=True)
class AlertDraft:
    user_id: UUID
    type: AlertType
    dedupe_key: str
    dedupe_window: timedelta
    summary: str
    message: str
    link: str | None
    ref_id: str | None
    event_id: int | None
    feeds: tuple[int, ...]
    deliver_after: datetime
    held: bool  # waiting for the user's quiet hours to end
    payload: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SentMove:
    """A stored message about a sudden move, for the limits."""

    dedupe_key: str
    created_at: datetime
    size: float  # of the move it told of
    status: AlertStatus


@dataclass(frozen=True, slots=True)
class CommitResult:
    alerts: int = 0  # rows written, suppressed included
    suppressed: int = 0
    held: int = 0


@dataclass(frozen=True, slots=True)
class StoredAlert:
    id: int
    type: AlertType
    status: AlertStatus
    reason: AlertReason | None
    paused: bool
    summary: str
    link: str | None
    created_at: datetime
    deliver_after: datetime
    sent_at: datetime | None


@dataclass(frozen=True, slots=True)
class ClaimedAlert:
    id: int
    type: AlertType
    summary: str
    message: str
    created_at: datetime
    attempts: int


@dataclass(frozen=True, slots=True)
class Claimed:
    """One user's alerts claimed for sending."""

    user_id: UUID
    chat_id: int
    tz: str  # the user's time zone
    alerts: tuple[ClaimedAlert, ...]


# "deferred": claimed but not tried, so it goes back without counting an attempt.
Outcome = Literal[
    "sent", "retry_after", "transient", "blocked", "rejected", "unauthorized", "deferred"
]


@dataclass(frozen=True, slots=True)
class Delivery:
    """What happened to one message (one or more alerts)."""

    user_id: UUID
    chat_id: int
    alert_ids: tuple[int, ...]
    outcome: Outcome
    message_id: int | None = None
    error: str | None = None
    retry_after: float | None = None


@dataclass(frozen=True, slots=True)
class TelegramLink:
    username: str | None
    first_name: str | None
    linked_at: datetime
    blocked_at: datetime | None


@dataclass(frozen=True, slots=True)
class TelegramStatus:
    bot_username: str | None  # None: the worker has no bot token
    link: TelegramLink | None


@dataclass(frozen=True, slots=True)
class Fire:
    """A gap proximity alert fired for a user: the pair is disarmed."""

    user_id: UUID
    gap_id: int
    distance: float


@dataclass(frozen=True, slots=True)
class Rearm:
    user_id: UUID
    gap_id: int


class NotLinked(Exception):  # noqa: N818
    """The user has no chat that can receive messages."""
