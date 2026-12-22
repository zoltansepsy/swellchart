"""Delivers due alerts (spec: Alerts). Claim, then send outside any transaction, then record.

Delivery is at-least-once at Telegram's edge: a crash after Telegram accepted a message but before
its result is stored sends it again after `CLAIM_TIMEOUT`. A rare duplicate is preferred to a lost
invalidation.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from swellchart.alerts.messages import render_batch
from swellchart.alerts.model import Claimed, Delivery, Outcome
from swellchart.alerts.ratelimit import RateLimiter
from swellchart.alerts.store import AlertStore
from swellchart.alerts.telegram import TelegramClient, TelegramError

log = logging.getLogger(__name__)

UNAUTHORIZED_LOG_EVERY = timedelta(minutes=10)

_OUTCOMES: dict[str, Outcome] = {
    "retry_after": "retry_after",
    "forbidden": "blocked",
    "bad_request": "rejected",
    "unauthorized": "unauthorized",
    "conflict": "transient",
    "transient": "transient",
}


@dataclass(frozen=True, slots=True)
class SendReport:
    sent: int = 0  # alerts
    retried: int = 0
    failed: int = 0


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


class AlertSender:
    def __init__(
        self,
        store: AlertStore,
        telegram: TelegramClient,
        limiter: RateLimiter,
        *,
        max_per_run: int = 100,
    ) -> None:
        self._store = store
        self._telegram = telegram
        self._limiter = limiter
        self._max = max_per_run
        self._unauthorized_logged: datetime | None = None

    def run(self, now: datetime) -> SendReport:
        sent = retried = failed = 0
        bad_token = False
        for claimed in self._store.claim_due(now, self._max):
            results = self._deliver(claimed, now, bad_token)
            self._store.finish(results, now)
            for d in results:
                bad_token = bad_token or d.outcome == "unauthorized"
                n = len(d.alert_ids)
                if d.outcome == "sent":
                    sent += n
                elif d.outcome in ("retry_after", "transient"):
                    retried += n
                elif d.outcome in ("blocked", "rejected"):
                    failed += n
        if bad_token and (
            self._unauthorized_logged is None
            or now - self._unauthorized_logged >= UNAUTHORIZED_LOG_EVERY
        ):
            log.error("Telegram refused the bot token: check TELEGRAM_BOT_TOKEN")
            self._unauthorized_logged = now
        report = SendReport(sent, retried, failed)
        if sent or retried or failed:
            log.info("alerts delivery: %s", report)
        return report

    def _deliver(self, claimed: Claimed, now: datetime, bad_token: bool) -> list[Delivery]:
        results: list[Delivery] = []
        # An answer that also holds for the user's other messages: they are not tried.
        stop: tuple[Outcome, str | None, float | None] | None = (
            ("unauthorized", None, None) if bad_token else None
        )
        for text, ids in render_batch(claimed.alerts, _zone(claimed.tz), now):

            def result(
                outcome: Outcome,
                *,
                message_id: int | None = None,
                error: str | None = None,
                retry_after: float | None = None,
                ids: tuple[int, ...] = ids,
            ) -> Delivery:
                return Delivery(
                    claimed.user_id,
                    claimed.chat_id,
                    ids,
                    outcome,
                    message_id,
                    error,
                    retry_after,
                )

            if stop is not None:
                results.append(result(stop[0], error=stop[1], retry_after=stop[2]))
                continue
            self._limiter.wait(claimed.chat_id)
            try:
                message_id = self._telegram.send_message(claimed.chat_id, text)
            except TelegramError as exc:
                outcome = _OUTCOMES[exc.kind]
                if outcome == "retry_after":
                    self._limiter.back_off(claimed.chat_id, exc.retry_after or 0)
                if outcome in ("retry_after", "blocked", "unauthorized"):
                    stop = (outcome, exc.description, exc.retry_after)
                results.append(
                    result(outcome, error=exc.description, retry_after=exc.retry_after)
                )
            else:
                results.append(result("sent", message_id=message_id))
        return results
