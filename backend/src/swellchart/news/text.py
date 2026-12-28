"""Every sentence about a headline in Telegram. Pure. A headline is text from other people: it is
cut and then escaped. News is context, never a signal."""

from __future__ import annotations

import re
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from swellchart.alerts.messages import Text, stamp
from swellchart.domain import NewsSource, NewsTopic
from swellchart.news.clean import MAX_TITLE, cut
from swellchart.news.model import Marked
from swellchart.news.sources import POST_HOSTS, link_host, name_of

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
# A dot inside a word or an address, not the one of a number such as 3.5.
_DOT = re.compile(r"\.(?=[^\W\d])|(?<!\d)\.(?=\d)")
# Where Telegram would read a /command, a #hashtag or a $CASHTAG: at the start or after a character
# of no word. A sum such as $3.5 has no letter first; `$1INCH` is the one cashtag without.
_TAPPABLE = re.compile(r"(?<!\w)([/#](?=\w)|\$(?=[^\W\d_]|1INCH))")


def harmless(text: str, limit: int = MAX_TITLE) -> str:
    """Cut, and with nothing Telegram would make tappable: no web address (hack headlines name
    phishing sites), @name, hashtag, cashtag or bot command (`/stop` would unlink the reader). A
    word joiner shows nothing."""
    text = _DOT.sub(".\u2060", cut(text, limit))
    text = _TAPPABLE.sub("\\1\u2060", text)
    return text.replace("://", ":\u2060//").replace("@", "@\u2060")


def _title(m: Marked, limit: int) -> str:
    """The latest title; a post as what somebody said."""
    latest = m.headline.latest
    title = harmless(latest.title, limit)
    if latest.author and link_host(latest.link) in POST_HOSTS:
        return f'Post by {harmless("@" + latest.author)}: "{title}"'
    return title


def _name(m: Marked) -> str:
    latest = m.headline.latest
    return harmless(name_of(m.version.source, latest.link, latest.author))


def brief_line(m: Marked, now: datetime, tz: ZoneInfo) -> str:
    """Plain text: the caller escapes it."""
    title = _title(m, SHORT_TITLE)
    return f"{stamp(m.version.received_at, tz, now)} · {title} · {_name(m)}"


def alert(m: Marked, now: datetime, tz: ZoneInfo, *, last: bool) -> Text:
    """`last`: this one reaches the member's limit for the hour."""
    topic = TOPIC_NAMES[m.version.topic]
    received = f"{_name(m)}, received {stamp(m.version.received_at, tz, now)}."
    lines = [
        f"<b>{escape(f'News · {topic}')}</b>",
        escape(_title(m, MAX_TITLE)),
        escape(f"{received} Context, not a signal."),
    ]
    # The news list does not show Tree News.
    if last and m.version.source is not NewsSource.TREE:
        lines.append(escape(LIMIT_REACHED))
    return Text(f"{topic}: {_title(m, SHORT_TITLE)}", "\n".join(lines))
