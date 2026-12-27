"""The Telegram message about a sudden move. Pure. The headlines are text from other people, cut,
made harmless and escaped; they are what was published around that time, never the cause."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from swellchart.alerts.messages import Text, local_time, stamp
from swellchart.moves.headlines import LEAD, Told
from swellchart.moves.rule import Direction, Move
from swellchart.news.sources import POST_HOSTS, link_host, name_of
from swellchart.news.text import SHORT_TITLE, harmless

SHOWN = 3  # headlines in a message: the rest is in the app
NO_HEADLINE = "No headline found around this time."
NOT_CONNECTED = "Fast news was not connected, so headlines may be missing."
NOT_THE_CAUSE = "Close in time does not prove the cause. Context, not a signal."
CONTEXT = "Context, not a signal."
LAST_TODAY = "This is the last message about sudden moves today. The app goes on recording them."


def sentence(move: Move, tz: ZoneInfo) -> str:
    """Direction, size and time first."""
    went = "rose" if move.direction is Direction.UP else "fell"
    minutes = max(1, round((move.ended_at - move.started_at).total_seconds() / 60))
    span = f"{minutes} minute" + ("" if minutes == 1 else "s")
    start = move.started_at.astimezone(tz).strftime("%H:%M")
    return (
        f"Bitcoin {went} {100 * move.size:.1f}% in {span} "
        f"({start} to {local_time(move.ended_at, tz)}), to {move.to_price:,.0f}."
    )


def headline_line(told: Told, move: Move, now: datetime, tz: ZoneInfo) -> str:
    first, shown = told.headline.first, told.shown
    # The source's own time, unless it says only a day or an old one.
    at = first.published_at
    if at is None or at < move.started_at - LEAD:
        at = first.listed_at
    if shown.author and link_host(shown.link) in POST_HOSTS:
        who = f"Post by @{shown.author}"
    else:
        who = name_of(shown.source, shown.link, shown.author)
    return f'{stamp(at, tz, now)} · {harmless(who)}: "{harmless(shown.title, SHORT_TITLE)}"'


def message(
    move: Move,
    told: Sequence[Told],
    *,
    tree_connected: bool | None,
    now: datetime,
    tz: ZoneInfo,
    last: bool,
) -> Text:
    """`told`: at most `SHOWN`. `last`: this one reaches the member's limit for the day."""
    first = sentence(move, tz)
    lines = [
        f"Usual for this hour: about {100 * move.usual:.1f}% in {move.window_minutes} minutes."
    ]
    if told:
        lines.append("Published around that time:")
        lines += [headline_line(t, move, now, tz) for t in told]
    else:
        lines.append(NO_HEADLINE)
    if tree_connected is not True:
        lines.append(NOT_CONNECTED)
    lines.append(NOT_THE_CAUSE if told else CONTEXT)
    if last:
        lines.append(LAST_TODAY)
    body = "\n".join([f"<b>{escape(first)}</b>", *(escape(line) for line in lines)])
    return Text(first, body)
