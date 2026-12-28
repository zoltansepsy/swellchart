"""The Telegram message about a sudden move. Pure. The headlines are text from other people, cut,
made harmless and escaped; they are what was published around that time, never the cause."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

from swellchart.alerts.messages import Text, local_time, stamp
from swellchart.moves.headlines import LEAD, Told
from swellchart.moves.rule import Direction, Move
from swellchart.news.sources import POST_HOSTS, link_host, name_of
from swellchart.news.text import SHORT_TITLE, harmless

SHOWN = 3  # headlines in a message: the rest is in the app
NO_HEADLINE = "No headline found so far."
NOT_CONNECTED = "Fast news was not connected the whole time, so headlines may be missing."
NOT_IN_USE = "The fastest news source is not in use, so headlines may be missing."
NOT_THE_CAUSE = "Close in time does not prove the cause. Context, not a signal."
CONTEXT = "Context, not a signal."


def no_more_today(now: datetime, tz: ZoneInfo) -> str:
    """The day of the limit is the UTC one: its end as the member's clock shows it."""
    midnight = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    end = (midnight + timedelta(days=1)).astimezone(tz).strftime("%H:%M")
    return (
        f"No more messages about sudden moves until {end} (your time). "
        "The app goes on recording them."
    )


def usual_line(move: Move) -> str:
    # What would be shown as 0.0% says nothing.
    usual = "less than 0.1%" if move.usual < 0.0005 else f"about {100 * move.usual:.1f}%"
    return f"Usual for this hour: {usual} within any {move.window_minutes} minutes."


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
    lines = [usual_line(move)]
    if told:
        lines.append("Published around that time:")
        lines += [headline_line(t, move, now, tz) for t in told]
    else:
        lines.append(NO_HEADLINE)
    if tree_connected is not True:
        lines.append(NOT_IN_USE if tree_connected is None else NOT_CONNECTED)
    lines.append(NOT_THE_CAUSE if told else CONTEXT)
    if last:
        lines.append(no_more_today(now, tz))
    body = "\n".join([f"<b>{escape(first)}</b>", *(escape(line) for line in lines)])
    return Text(first, body)
