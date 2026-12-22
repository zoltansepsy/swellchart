"""Seed list of BTC CME gap levels (spec: Gap module, Seed list for reconciliation).

The owner received this list from a trading contact a few months before December 2026. It gives
one price per gap, presumably the fill target, and no direction, edges or contract. It is loaded
into the `gap` table with source = seed and compared with the computed gaps; it is never treated
as ground truth.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time

from swellchart.domain import GapStatus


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


SEED_INSTRUMENT_KEY = "BTC@cme-continuous"


@dataclass(frozen=True, slots=True)
class SeedRow:
    """The `gap` row a seed level becomes (kind cme_session, tier primary, no direction, zone,
    contract or break)."""

    formed_at: datetime  # the list's Monday at 00:00 UTC
    fill_target: float  # the level
    status: GapStatus  # OPEN or FILLED, as on the list
    fill_pct: float  # 0.0 open, 1.0 filled
    notes: str


def seed_rows(seeds: Sequence[SeedGap] = SEED_GAPS) -> list[SeedRow]:
    out: list[SeedRow] = []
    for g in seeds:
        filled = g.status_on_list == "filled"
        note = "Seed list: filled" if filled else "Seed list: open"
        if filled and g.marked_invalid:
            note += ", marked no longer valid"
        out.append(
            SeedRow(
                datetime.combine(g.reopen_date, time(), UTC),
                float(g.level_usd),
                GapStatus.FILLED if filled else GapStatus.OPEN,
                1.0 if filled else 0.0,
                note,
            )
        )
    return out


@dataclass(frozen=True, slots=True)
class SeedDiff:
    insert: tuple[SeedRow, ...] = ()
    update: tuple[tuple[int, SeedRow], ...] = ()  # (gap id, desired row)
    delete: tuple[int, ...] = ()  # gap ids no longer on the list

    @property
    def changed(self) -> bool:
        return bool(self.insert or self.update or self.delete)


def diff_seed(
    existing: Mapping[datetime, tuple[int, SeedRow]], desired: Sequence[SeedRow]
) -> SeedDiff:
    """Key is `formed_at`; a row is updated when its level, status, fill or note differs."""
    wanted = {r.formed_at: r for r in desired}
    insert = tuple(r for r in desired if r.formed_at not in existing)
    update = tuple(
        (gid, wanted[at])
        for at, (gid, row) in sorted(existing.items())
        if at in wanted and row != wanted[at]
    )
    delete = tuple(gid for at, (gid, _) in sorted(existing.items()) if at not in wanted)
    return SeedDiff(insert, update, delete)
