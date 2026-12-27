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


def tree_state(
    state: SourceState, newest: datetime | None, now: datetime
) -> tuple[TreeState, datetime | None]:
    """The state and since when; None: never."""
    if state.error is ContextSourceError.REFUSED:
        return TreeState.NOT_ALLOWED, state.read_at
    if state.error is not None or state.read_at is None or now - state.read_at > LOST_AFTER:
        return TreeState.LOST, state.read_at
    if newest is None or now - newest > SILENT_AFTER:
        return TreeState.SILENT, newest
    return TreeState.CONNECTED, None
