"""The trend filter's words (#112). It is risk control: nothing here says what to trade."""

from __future__ import annotations

from typing import Any

from swellchart.trend.model import SERIES_KEY, VOTES, TrendDay
from swellchart.trend.rules import publish


def percent(x: float) -> str:
    """0 is "0%", less than one percent says so, anything else is a whole percent."""
    if x == 0:
        return "0%"
    if x < 0.01:
        return "under 1%"
    return f"{round(x * 100)}%"


def change(before: TrendDay, after: TrendDay, band: float) -> dict[str, Any] | None:
    """The event's payload when the newest day changes the limit users last saw, else None.

    Only a later day counts, and only past the no-flicker rule against the old value, so a small
    correction of yesterday's close is not news."""
    if after.day <= before.day:
        return None
    if publish(before.size_limit, after.size_limit, band) == before.size_limit:
        return None
    now, was = percent(after.size_limit), percent(before.size_limit)
    if after.size_limit == 0:
        kind, summary = "flat", f"Flat · stand aside on the long side, size limit was {was}"
    else:
        kind = "up" if before.size_limit == 0 else "level"
        summary = f"Up ({after.votes_up} of {VOTES}) · size limit {now}, was {was}"
    return {
        "kind": kind,
        "instrument": SERIES_KEY,
        "known_at": after.known_at.isoformat(),
        "size_limit": after.size_limit,
        "previous_limit": before.size_limit,
        "score": after.score,
        "votes_up": after.votes_up,
        "volatility": after.volatility,
        "summary": summary,
    }
