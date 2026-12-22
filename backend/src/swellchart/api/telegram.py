"""Telegram linking and the user's alerts (spec: UI, alerts and API › API, Alerts (Telegram)):
/telegram, /telegram/link-code, /telegram/test and /alerts.

All of it is personal: every store call passes the caller's user id. The API never calls Telegram
and has no bot token; the worker sends.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import AwareDatetime, BaseModel

from swellchart.alerts import messages
from swellchart.alerts.links import (
    LINK_CODE_TTL,
    TelegramStore,
    chat_label,
    deep_link,
    get_telegram_store,
    new_link_code,
)
from swellchart.alerts.model import AlertDraft, NotLinked
from swellchart.alerts.store import AlertStore, get_alert_store
from swellchart.api.auth import UserDep
from swellchart.domain import AlertReason, AlertStatus, AlertType

router = APIRouter(tags=["alerts"])


def get_now() -> datetime:
    return datetime.now(UTC)


TelegramStoreDep = Annotated[TelegramStore, Depends(get_telegram_store)]
AlertStoreDep = Annotated[AlertStore, Depends(get_alert_store)]
NowDep = Annotated[datetime, Depends(get_now)]


class TelegramLinkOut(BaseModel):
    chat_label: str
    linked_at: AwareDatetime
    blocked: bool


class TelegramOut(BaseModel):
    bot_username: str | None  # None: the worker has no bot token
    link: TelegramLinkOut | None


class LinkCodeOut(BaseModel):
    code: str
    expires_at: AwareDatetime
    deep_link: str  # https://t.me/<bot>?start=<code>
    command: str  # "/start <code>"


class AlertOut(BaseModel):
    id: int
    type: AlertType
    status: AlertStatus
    reason: AlertReason | None
    paused: bool
    summary: str
    link: str | None
    created_at: AwareDatetime
    deliver_after: AwareDatetime
    sent_at: AwareDatetime | None


class AlertsOut(BaseModel):
    alerts: list[AlertOut]  # newest first


class TestAlertOut(BaseModel):
    alert_id: int


@router.get("/telegram")
def telegram_status(user: UserDep, store: TelegramStoreDep) -> TelegramOut:
    found = store.status(user.user_id)
    link = found.link
    return TelegramOut(
        bot_username=found.bot_username,
        link=None
        if link is None
        else TelegramLinkOut(
            chat_label=chat_label(link),
            linked_at=link.linked_at,
            blocked=link.blocked_at is not None,
        ),
    )


@router.post("/telegram/link-code", status_code=status.HTTP_201_CREATED)
def create_link_code(user: UserDep, store: TelegramStoreDep, now: NowDep) -> LinkCodeOut:
    bot = store.status(user.user_id).bot_username
    if bot is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Telegram is not set up on the server yet"
        )
    code, digest = new_link_code()
    expires = now + LINK_CODE_TTL
    store.create_code(user.user_id, digest, expires)
    return LinkCodeOut(
        code=code,
        expires_at=expires,
        deep_link=deep_link(bot, code),
        command=f"/start {code}",
    )


@router.delete("/telegram", status_code=status.HTTP_204_NO_CONTENT)
def unlink(user: UserDep, store: TelegramStoreDep, now: NowDep) -> None:
    store.unlink(user.user_id, now)


@router.post("/telegram/test", status_code=status.HTTP_202_ACCEPTED)
def send_test_alert(user: UserDep, store: AlertStoreDep, now: NowDep) -> TestAlertOut:
    text = messages.test_message()
    draft = AlertDraft(
        user_id=user.user_id,
        type=AlertType.TEST,
        dedupe_key="test",
        dedupe_window=timedelta(0),
        summary=text.summary,
        message=text.body,
        link=None,
        ref_id=None,
        event_id=None,
        feeds=(),
        deliver_after=now,  # urgent: quiet hours do not hold a test
        held=False,
    )
    try:
        alert_id = store.enqueue_test(user.user_id, draft, now)
    except NotLinked:
        raise HTTPException(status.HTTP_409_CONFLICT, "Link a Telegram chat first") from None
    if alert_id is None:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "One test alert a minute")
    return TestAlertOut(alert_id=alert_id)


@router.get("/alerts")
def recent_alerts(
    user: UserDep, store: AlertStoreDep, limit: int = Query(20, ge=1, le=100)
) -> AlertsOut:
    return AlertsOut(
        alerts=[
            AlertOut(
                id=a.id,
                type=a.type,
                status=a.status,
                reason=a.reason,
                paused=a.paused,
                summary=a.summary,
                link=a.link,
                created_at=a.created_at,
                deliver_after=a.deliver_after,
                sent_at=a.sent_at,
            )
            for a in store.recent(user.user_id, limit)
        ]
    )
