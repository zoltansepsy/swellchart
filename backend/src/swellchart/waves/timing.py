"""When a count's targets might be reached (#104): one time window per count, from the time its
own waves took. An estimate from the count's proportions, nothing more: no rule, score or plan
reads it. Pure functions.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from swellchart.domain import Pattern
from swellchart.waves.model import PATTERN_STRUCTURE, PATTERN_WAVES, Structure, WaveCount
from swellchart.waves.progress import Correction

# x the duration of the related wave: the near edge, the likeliest and the far edge.
RATIOS = (0.618, 1.0, 1.618)

# Per pattern: the wave in progress (1-based) -> the wave of the same count it is measured by.
_MOTIVE = {2: 1, 3: 1, 4: 2, 5: 1}
_AGAINST_A = {2: 1, 3: 1}
RELATED: dict[Pattern, dict[int, int]] = {
    Pattern.IMPULSE: _MOTIVE,
    Pattern.LEADING_DIAGONAL: {**_MOTIVE, 5: 3},
    Pattern.ENDING_DIAGONAL: {**_MOTIVE, 5: 3},
    Pattern.ZIGZAG: _AGAINST_A,
    Pattern.FLAT: _AGAINST_A,
    Pattern.CONTRACTING_TRIANGLE: {2: 1, 3: 1, 4: 2, 5: 3},
    Pattern.COMBINATION: {2: 1, 3: 1, 4: 2, 5: 3},  # X and Y against W, the second X, Z
}


@dataclass(frozen=True, slots=True)
class TimeWindow:
    start: datetime
    likely: datetime
    end: datetime
    basis: str  # the bare label of the related wave: "1", "A"


def window_of(
    pattern: Pattern,
    times: Sequence[datetime],
    *,
    in_progress: bool,
    correcting: bool,
    ab: tuple[datetime, datetime] | None = None,
) -> TimeWindow | None:
    """The window of a count whose points P0..Pk are at `times` (Pk the end so far when
    `in_progress`). `correcting`: a finished motive pattern whose correction is running, with `ab`
    the ends of its waves A and B once read. None when there is no finished wave to compare with,
    and for any other finished count."""
    k = len(times) - 1
    labels = [label for label, _ in PATTERN_WAVES[pattern]]

    def took(wave: int) -> timedelta:
        return times[wave] - times[wave - 1]

    if in_progress:
        related = RELATED[pattern].get(k)
        if related is None:
            return None
        return _window(times[k - 1], took(related), labels[related - 1])
    if not correcting or PATTERN_STRUCTURE[pattern] is not Structure.FIVE:
        return None
    if ab is not None:  # wave C against A, from the end of B
        a, b = ab
        return _window(b, a - times[k], "A")
    longer = max((2, 4), key=took)  # the first of two equally long
    return _window(times[k], took(longer), labels[longer - 1])


def time_window(count: WaveCount, correction: Correction | None) -> TimeWindow | None:
    """`window_of` for a count and what follows it."""
    ab = None
    if correction is not None and correction.a is not None and correction.b is not None:
        ab = (correction.a.ts, correction.b.ts)
    return window_of(
        count.pattern,
        [p.ts for p in count.points],
        in_progress=count.last_in_progress,
        correcting=correction is not None,
        ab=ab,
    )


def _window(start: datetime, related: timedelta, basis: str) -> TimeWindow:
    seconds = related.total_seconds()
    near, likely, far = (start + timedelta(seconds=round(r * seconds)) for r in RATIOS)
    return TimeWindow(near, likely, far, basis)


__all__ = ["RATIOS", "RELATED", "TimeWindow", "time_window", "window_of"]
