"""Seed list of BTC CME gap levels (spec: Gap module, Seed list for reconciliation).

The owner received this list from a trading contact a few months before December 2026. It gives
one price per gap, presumably the fill target, and no direction, edges or contract. It is loaded
into the `gap` table with source = seed and compared with the computed gaps; it is never treated
as ground truth.
"""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class SeedGap:
    reopen_date: date  # the Monday on the list
    level_usd: float
    status_on_list: str  # "open" or "filled"
    marked_invalid: bool = False


SEED_GAPS: tuple[SeedGap, ...] = (
    SeedGap(date(2018, 12, 17), 3_145, "open"),
    SeedGap(date(2019, 2, 18), 3_565, "open"),
    SeedGap(date(2020, 7, 27), 9_615, "open"),
    SeedGap(date(2020, 10, 5), 10_550, "open"),
    SeedGap(date(2020, 10, 12), 11_110, "open"),
    SeedGap(date(2020, 10, 19), 11_360, "open"),
    SeedGap(date(2023, 1, 9), 16_895, "open"),
    SeedGap(date(2023, 3, 13), 19_965, "open"),
    SeedGap(date(2023, 10, 16), 26_840, "open"),
    SeedGap(date(2023, 10, 23), 29_685, "open"),
    SeedGap(date(2024, 2, 12), 47_770, "filled", marked_invalid=True),
    SeedGap(date(2024, 9, 9), 53_695, "filled", marked_invalid=True),
    SeedGap(date(2025, 10, 13), 116_990, "open"),
    SeedGap(date(2026, 1, 19), 95_665, "open"),
)
