"""Every sentence about a release. Pure. A release moves the price in no known direction, and
"was due" is all the app knows: it has the schedule, not whether the figures came out."""

from __future__ import annotations

import math
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from swellchart.alerts.messages import Text, stamp
from swellchart.releases.model import NAMES, Release

_WARNING = "moves are larger than usual around releases."


def duration_text(minutes: int) -> str:
    """ "1 minute", "60 minutes", "1 h 20 min", "2 h"."""
    if minutes <= 60:
        return "1 minute" if minutes == 1 else f"{minutes} minutes"
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest} min" if rest else f"{hours} h"


def _minutes_until(r: Release, now: datetime) -> int:
    return math.ceil((r.ts - now).total_seconds() / 60)


def warning_line(r: Release, now: datetime, tz: ZoneInfo) -> str:
    """The line on an alert made near a release, with its time, so that a held alert stays
    true."""
    name, at = NAMES[r.event], stamp(r.ts, tz, now)
    if now < r.ts:
        return f"{name} in {duration_text(_minutes_until(r, now))} ({at}): {_WARNING}"
    past = int((now - r.ts).total_seconds() // 60)
    if past < 1:
        return f"{name} is due now ({at}): {_WARNING}"
    return f"{name} was due {duration_text(past)} ago ({at}): {_WARNING}"


def heads_up(r: Release, now: datetime, tz: ZoneInfo) -> Text:
    title = f"{NAMES[r.event]} in {duration_text(max(1, _minutes_until(r, now)))}"
    body = "\n".join(
        [
            f"<b>{escape(title)}</b>",
            escape(f"Due {stamp(r.ts, tz, now)}. Moves are larger than usual around releases."),
            "From the official schedule. Not a trade signal.",
        ]
    )
    return Text(title, body)
