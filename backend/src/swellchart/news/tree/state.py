"""How the connection to Tree News is doing, from what the worker writes: `news_source` says when
it was last heard and why it failed, the newest stored item when something last arrived. A break
is shown as one, never as quiet news."""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum

from swellchart.domain import ContextSourceError
from swellchart.news.model import SourceState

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


def tree_state(
    state: SourceState, newest: datetime | None, now: datetime
) -> tuple[TreeState, datetime | None]:
    """The state and since when; None: never."""
    if state.error is ContextSourceError.REFUSED:
        return TreeState.NOT_ALLOWED, state.read_at
    if state.error is not None or state.read_at is None or now - state.read_at > LOST_AFTER:
        return TreeState.LOST, state.read_at
    # Silent only after this long connected without an item: right after a start or a break
    # there is nothing to tell yet.
    since = max((t for t in (newest, connected_since(state)) if t is not None), default=None)
    if since is not None and now - since > SILENT_AFTER:
        return TreeState.SILENT, since
    return TreeState.CONNECTED, None
