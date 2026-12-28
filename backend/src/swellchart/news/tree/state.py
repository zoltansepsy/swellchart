"""How the connection to Tree News is doing, from what the worker writes: `news_source` says when
it was last heard and why it failed, the newest stored item when something last arrived. A break
is shown as one, never as quiet news."""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum

from swellchart.domain import ContextSourceError
from swellchart.news.model import SourceState
from swellchart.news.sources import CLOCK_SLACK

# "Heard" is written once a minute; this long without it, the connection or the worker is down.
LOST_AFTER = timedelta(minutes=3)
SILENT_AFTER = timedelta(hours=3)


class TreeState(StrEnum):
    CONNECTED = "connected"
    LOST = "connection lost"
    SILENT = "silent"
    NOT_ALLOWED = "not allowed"


def connected_since(state: SourceState) -> datetime | None:
    """When the connection now up began; the writer keeps it where a feed keeps its ETag."""
    try:
        at = datetime.fromisoformat(state.etag or "")
    except ValueError:
        return None
    return at if at.tzinfo else None


class FastNews(StrEnum):
    """What the news list says of the fast source."""

    CONNECTED = "connected"
    LOST = "lost"
    SILENT = "silent"
    NOT_ALLOWED = "not_allowed"
    NOT_IN_USE = "not_in_use"
    NEVER_CONNECTED = "never_connected"


def fast_news(
    state: SourceState | None, newest: datetime | None, now: datetime
) -> tuple[FastNews, datetime | None]:
    """The state and since when; None: it says no time."""
    if state is None:
        return FastNews.NEVER_CONNECTED, None
    if state.switched_off:
        return FastNews.NOT_IN_USE, None
    found, since = tree_state(state, newest, now)
    match found:
        case TreeState.NOT_ALLOWED:
            return FastNews.NOT_ALLOWED, since
        case _ if state.read_at is None:
            return FastNews.NEVER_CONNECTED, None
        case TreeState.LOST:
            return FastNews.LOST, since
        case TreeState.SILENT:
            return FastNews.SILENT, since
        case TreeState.CONNECTED:
            began = connected_since(state)
            if began is not None and began - now > CLOCK_SLACK:
                began = None
            return FastNews.CONNECTED, began


def tree_state(
    state: SourceState, newest: datetime | None, now: datetime
) -> tuple[TreeState, datetime | None]:
    """The state and since when; None: never, or not known."""
    if state.error is ContextSourceError.REFUSED:
        return TreeState.NOT_ALLOWED, state.read_at
    if state.read_at is not None and state.read_at - now > CLOCK_SLACK:  # the clock was wrong
        return TreeState.LOST, None
    if state.error is not None or state.read_at is None or now - state.read_at > LOST_AFTER:
        return TreeState.LOST, state.read_at
    # Silent only after this long connected without an item: right after a start or a break
    # there is nothing to tell yet.
    since = max((t for t in (newest, connected_since(state)) if t is not None), default=None)
    if since is not None and now - since > SILENT_AFTER:
        return TreeState.SILENT, since
    return TreeState.CONNECTED, None
