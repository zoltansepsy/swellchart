"""Which extreme of a bar came first (spec: Swing detection)."""

from __future__ import annotations

from swellchart.swings.zigzag import BarOrder


def ohlc_order(o: float, h: float, l: float, c: float) -> BarOrder:  # noqa: E741
    """Fallback when 1m data cannot decide:
    - an open nearer the high gives "HL" (open, high, low, close);
    - an open nearer the low gives "LH";
    - an open exactly in the middle gives "HL" if c < o, else "LH"."""
    to_high, to_low = h - o, o - l
    if to_high < to_low:
        return "HL"
    if to_low < to_high:
        return "LH"
    return "HL" if c < o else "LH"
