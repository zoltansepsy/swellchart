"""Telegram messages about sudden moves, to the members who switched them on. They need not follow
a market. Alert text never reaches the log."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from psycopg import Error as DatabaseError

from swellchart.alerts.messages import screen_link, with_link
from swellchart.alerts.model import (
    MOVE_MAX_AGE,
    AlertDraft,
    BriefMember,
    SentMove,
)
from swellchart.alerts.quiet import in_quiet_hours
from swellchart.alerts.rules import with_releases
from swellchart.alerts.store import AlertStore
from swellchart.data.store import MarketReader
from swellchart.db import why
from swellchart.domain import AlertStatus, AlertType
from swellchart.moves import headlines, messages
from swellchart.moves.store import MoveStore, StoredMove
from swellchart.news.store import NewsStore
from swellchart.releases.model import Release

log = logging.getLogger("swellchart.worker")

# One an hour: the moves of a wild hour are one story. A move twice as large as the last one told
# is new enough to be said once more.
HOUR = timedelta(hours=1)
PER_HOUR = 1
MUCH_LARGER = 2.0
PER_DAY = 5  # per UTC day: on a wild day, more would be noise
_TOLD = (AlertStatus.PENDING, AlertStatus.SENDING, AlertStatus.SENT)


def _key(stored: StoredMove) -> str:
    return f"price_move:{stored.id}"


def may_tell(stored: StoredMove, before: Sequence[SentMove], now: datetime) -> tuple[bool, bool]:
    """Whether one more message is within the limits, and whether it is the day's last. `before`:
    the member's messages about moves since the start of the day or an hour ago."""
    told = sorted((m for m in before if m.status in _TOLD), key=lambda m: m.created_at)
    midnight = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    today = sum(m.created_at >= midnight for m in told)
    if today >= PER_DAY:
        return False, False
    hour = [m for m in told if m.created_at > now - HOUR]
    if len(hour) >= PER_HOUR:
        once_more = len(hour) == PER_HOUR and stored.move.size >= MUCH_LARGER * hour[-1].size
        if not once_more:
            return False, False
    return True, today == PER_DAY - 1


class MoveAlertJob:
    def __init__(
        self,
        alerts: AlertStore,
        moves: MoveStore,
        news: NewsStore,
        reader: MarketReader,
        *,
        web_url: str | None,
        clock: Callable[[], datetime],
        releases: Callable[[datetime], Sequence[Release]] = lambda now: (),
    ) -> None:
        self._alerts = alerts
        self._moves = moves
        self._news = news
        self._reader = reader
        self._web_url = web_url
        self._clock = clock
        self._releases = releases

    def run(self) -> int:
        """The number of messages queued."""
        now = self._clock()
        found = [
            m
            for m in self._moves.detected_since(now - MOVE_MAX_AGE)
            if now - m.move.ended_at < MOVE_MAX_AGE
        ]
        if not found:
            return 0
        links = self._moves.links([m.id for m in found])
        ids = sorted({i for of in links.values() for i in of})
        stored = {h.first.id: h for h in self._news.items(ids)}
        told = {
            m.id: headlines.nearest(
                headlines.distinct((stored[i] for i in links[m.id] if i in stored), m.detected_at),
                m.move.started_at,
                messages.SHOWN,
            )
            for m in found
        }
        near = self._releases(now)
        markets = {i.id: i.key for i in self._reader.instruments()}
        queued = 0
        for member in self._alerts.brief_members():
            try:
                queued += self._member(member, found, told, markets, near, now)
            except DatabaseError as exc:  # its message can quote the alert's text
                log.error("price move alerts: user %s failed: %s", member.user_id, why(exc))
            except Exception as exc:
                log.error(
                    "price move alerts: user %s failed: %s", member.user_id, type(exc).__name__
                )
        return queued

    def _member(
        self,
        member: BriefMember,
        found: Sequence[StoredMove],
        told: dict[int, list[headlines.Told]],
        markets: dict[int, str],
        near: Sequence[Release],
        now: datetime,
    ) -> int:
        s = member.settings
        if not member.valid or not s.price_move:
            return 0
        tz = ZoneInfo(s.timezone)
        if in_quiet_hours(now, s.quiet_hours, tz):
            return 0
        midnight = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        queued = 0
        for stored in found:  # oldest first
            # What happened in quiet hours is not sent after them either.
            if in_quiet_hours(stored.move.ended_at, s.quiet_hours, tz):
                continue
            before = self._alerts.move_alerts(member.user_id, min(midnight, now - HOUR))
            if _key(stored) in {m.dedupe_key for m in before}:
                continue
            allowed, last = may_tell(stored, before, now)
            if not allowed:
                continue
            market = markets[stored.instrument_id]
            draft = self._draft(member, stored, told[stored.id], market, near, now, tz, last=last)
            queued += self._alerts.commit_move_alerts([draft], now)
        return queued

    def _draft(
        self,
        member: BriefMember,
        stored: StoredMove,
        told: Sequence[headlines.Told],
        market: str,
        near: Sequence[Release],
        now: datetime,
        tz: ZoneInfo,
        *,
        last: bool,
    ) -> AlertDraft:
        text = messages.message(
            stored.move,
            told,
            tree_connected=stored.tree_connected,
            now=now,
            tz=tz,
            last=last,
        )
        text = with_releases(text, AlertType.PRICE_MOVE, near, now, tz)
        # The chart, until there is a list of the moves.
        link = screen_link(self._web_url, "/chart", instrument=market)
        return AlertDraft(
            user_id=member.user_id,
            type=AlertType.PRICE_MOVE,
            dedupe_key=_key(stored),
            dedupe_window=timedelta(0),
            summary=text.summary,
            message=with_link(text.body, link),
            link=link,
            ref_id=None,
            event_id=None,
            feeds=(),
            deliver_after=now,
            held=False,
            # The size for the limits, the end for the expiry.
            payload={"size": stored.move.size, "ended_at": stored.move.ended_at.isoformat()},
        )
