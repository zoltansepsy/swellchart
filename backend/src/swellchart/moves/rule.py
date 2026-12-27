"""When a price move is sudden. Pure: candles in, a move or nothing out. It says what the price
did, never why.

A move is measured from the lowest price in a window (a rise) or the highest (a fall) to the last
close: a price that went out and came back has not moved that way. It has to be large in itself and
large for that hour of the day (`usual`), and a second market has to have moved with it, so that a
fault or a thin order book of one venue is not reported."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import NamedTuple

import polars as pl

MINUTE = timedelta(minutes=1)
# Window in minutes and the smallest move worth a look within it, shortest first.
WINDOWS: tuple[tuple[int, float], ...] = ((5, 0.012), (15, 0.020))
LONGEST = timedelta(minutes=max(minutes for minutes, _ in WINDOWS))
TIMES_USUAL = 6  # a wild hour asks for more than a quiet one
CONFIRMS = 0.5  # the second market has moved at least this share as far, the same way
PAUSE = timedelta(minutes=60)  # one swing is one move, not one for every minute of it
# Inside the pause: the price goes on by this many times the threshold, or turns and makes a move of
# this many times its own.
FURTHER = 2


class Direction(StrEnum):
    UP = "up"
    DOWN = "down"


class Bar(NamedTuple):
    ts: datetime  # the minute it opened
    h: float
    l: float  # noqa: E741
    c: float


@dataclass(frozen=True, slots=True)
class Move:
    direction: Direction
    window_minutes: int
    started_at: datetime  # the open of the minute with the price it is measured from
    ended_at: datetime  # the close of the last minute
    from_price: float
    to_price: float
    size: float  # a fraction of `from_price`
    usual: float  # the usual size for this window and hour
    threshold: float  # the size it had to reach


def bars(candles: pl.DataFrame) -> list[Bar]:
    """One-minute candles in time order, without those flagged as spikes."""
    kept = candles.filter(~pl.col("is_spike")).sort("ts_open")
    return [Bar(*row) for row in kept.select("ts_open", "h", "l", "c").iter_rows()]


def threshold(floor: float, usual: float) -> float:
    return max(floor, TIMES_USUAL * usual)


def _window(series: Sequence[Bar], end: datetime, minutes: int) -> list[Bar]:
    start = end - timedelta(minutes=minutes)
    return [b for b in series if start <= b.ts < end]


def _sizes(window: Sequence[Bar]) -> dict[Direction, tuple[float, Bar, float]]:
    """For each direction: the size, the bar it is measured from and that bar's price."""
    close = window[-1].c
    # Of equal prices the latest: the shorter move.
    low = min(reversed(window), key=lambda b: b.l)
    high = max(reversed(window), key=lambda b: b.h)
    return {
        Direction.UP: ((close - low.l) / low.l, low, low.l),
        Direction.DOWN: ((high.h - close) / high.h, high, high.h),
    }


def find(
    main: Sequence[Bar], second: Sequence[Bar], end: datetime, usual: Mapping[int, float]
) -> Move | None:
    """The move that has just happened: `end` is the close of the newest minute, and both markets
    must have that minute. The shortest window that counts."""
    last = end - MINUTE
    for series in (main, second):
        if not series or series[-1].ts != last:
            return None
    for minutes, floor in WINDOWS:
        window, other = _window(main, end, minutes), _window(second, end, minutes)
        needed = threshold(floor, usual[minutes])
        direction, (size, bar, price) = max(_sizes(window).items(), key=lambda kv: kv[1][0])
        if size >= needed and _sizes(other)[direction][0] >= CONFIRMS * size:
            return Move(
                direction=direction,
                window_minutes=minutes,
                started_at=bar.ts,
                ended_at=end,
                from_price=price,
                to_price=window[-1].c,
                size=size,
                usual=usual[minutes],
                threshold=needed,
            )
    return None


class Earlier(NamedTuple):
    """What the pause asks of the last move."""

    direction: Direction
    detected_at: datetime
    to_price: float
    threshold: float


def may_follow(
    move: Move,
    earlier: Earlier | None,
    main: Sequence[Bar],
    now: datetime,
    usual: Mapping[int, float],
) -> bool:
    """Whether `move` is a new one after `earlier`. Inside the pause the price must have gone
    clearly further the same way, or turned in a move of its own size; after it, the price must have
    been calm at some time since `earlier`."""
    if earlier is None:
        return True
    over = earlier.detected_at + PAUSE
    if now < over:
        if move.direction is not earlier.direction:
            return move.size >= FURTHER * move.threshold
        step = FURTHER * earlier.threshold
        if move.direction is Direction.UP:
            return move.to_price >= earlier.to_price * (1 + step)
        return move.to_price <= earlier.to_price * (1 - step)
    return _calmed(main, earlier.detected_at, move.ended_at, usual)


def _calmed(
    main: Sequence[Bar], since: datetime, end: datetime, usual: Mapping[int, float]
) -> bool:
    """Whether some minute from `since` up to before `end` ended with no window at its
    threshold. An earlier move from before the candles given says nothing against this one."""
    if not main or since < main[0].ts + LONGEST:
        return True
    at = since.replace(second=0, microsecond=0)
    if at < since:
        at += MINUTE
    while at < end:
        windows = [(_window(main, at, m), threshold(floor, usual[m]), m) for m, floor in WINDOWS]
        if all(w and max(s for s, _, _ in _sizes(w).values()) < needed for w, needed, _ in windows):
            return True
        at += MINUTE
    return False
