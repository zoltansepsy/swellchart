"""Every sentence about a headline in Telegram. Pure. A headline is text from other people: it is
cut and then escaped. News is context, never a signal."""

from __future__ import annotations

from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from swellchart.alerts.messages import Text, stamp
from swellchart.domain import NewsTopic
from swellchart.news.clean import MAX_TITLE, cut
from swellchart.news.model import Marked
from swellchart.news.sources import NAMES

# As the web app names them (web/src/features/news/text.ts).
TOPIC_NAMES = {
    NewsTopic.HACK_OUTAGE: "Hacks and outages",
    NewsTopic.ETF: "ETFs",
    NewsTopic.REGULATION: "Regulation",
    NewsTopic.MACRO: "US macro",
    NewsTopic.EXCHANGE: "Exchanges",
    NewsTopic.OTHER: "Other",
}
SHORT_TITLE = 120  # in the brief and in a message's one-line summary
LIMIT_REACHED = "More headlines this hour are in the app."


def brief_line(m: Marked, now: datetime, tz: ZoneInfo) -> str:
    """Plain text: the caller escapes it."""
    title = cut(m.headline.latest.title, SHORT_TITLE)
    return f"{stamp(m.version.received_at, tz, now)} · {title} · {NAMES[m.version.source]}"


def alert(m: Marked, now: datetime, tz: ZoneInfo, *, last: bool) -> Text:
    """`last`: this one reaches the member's limit for the hour."""
    topic = TOPIC_NAMES[m.version.topic]
    title = m.headline.latest.title
    received = f"{NAMES[m.version.source]}, received {stamp(m.version.received_at, tz, now)}."
    lines = [
        f"<b>{escape(f'News · {topic}')}</b>",
        escape(cut(title, MAX_TITLE)),
        escape(f"{received} Context, not a signal."),
    ]
    if last:
        lines.append(escape(LIMIT_REACHED))
    return Text(f"{topic}: {cut(title, SHORT_TITLE)}", "\n".join(lines))
