"""Fakes for the gap read side: the seed store and (below) the gap reader."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from datetime import datetime

from swellchart.gaps.seed import SeedRow, diff_seed
from swellchart.gaps.seed_store import SeedSync


class MemorySeedStore:
    def __init__(self) -> None:
        self.rows: dict[datetime, tuple[int, SeedRow]] = {}
        self.calls: list[tuple[int, bool]] = []
        self._next = 1
        self.error: Exception | None = None

    def sync(self, instrument_id: int, rows: Sequence[SeedRow], *, dry_run: bool) -> SeedSync:
        self.calls.append((instrument_id, dry_run))
        if self.error:
            raise self.error
        diff = diff_seed(self.rows, rows)
        if not dry_run:
            for r in diff.insert:
                self.rows[r.formed_at] = (self._next, r)
                self._next += 1
            for gid, r in diff.update:
                self.rows[r.formed_at] = (gid, r)
            gone = set(diff.delete)
            self.rows = {k: v for k, v in self.rows.items() if v[0] not in gone}
        total = (
            len(self.rows) if not dry_run else len(self.rows) + len(diff.insert) - len(diff.delete)
        )
        return SeedSync(len(diff.insert), len(diff.update), len(diff.delete), total)


# The gap reader ---------------------------------------------------------------------------------

from swellchart.domain import Direction, GapKind, GapSource, GapStatus, GapTier, Timeframe  # noqa: E402
from swellchart.gaps.read_store import GapFilter, GapPage, GapRow  # noqa: E402
from swellchart.gaps.seed_match import SeedInputs  # noqa: E402
from swellchart.gaps.stats import StatsRow  # noqa: E402


def gap_row(
    id: int = 1,
    instrument_id: int = 4,
    *,
    kind: GapKind = GapKind.CME_SESSION,
    tier: GapTier = GapTier.PRIMARY,
    tf: Timeframe | None = None,
    source: GapSource = GapSource.COMPUTED,
    formed_at: datetime | None = None,
    direction: Direction | None = Direction.UP,
    zone_low: float | None = 100.0,
    zone_high: float | None = 101.0,
    fill_target: float = 100.0,
    status: GapStatus = GapStatus.OPEN,
    fill_pct: float = 0.0,
    filled_at: datetime | None = None,
    hidden: bool = False,
    tracked: bool = True,
    basis: float | None = None,
) -> GapRow:
    from datetime import UTC

    return GapRow(
        id, instrument_id, kind, tier, tf, source,
        formed_at or datetime(2026, 12, 14, 23, tzinfo=UTC),
        direction, zone_low, zone_high, fill_target, "BTCZ6", basis, status, fill_pct, filled_at,
        None, hidden, None, tracked,
    )  # fmt: skip


class MemoryGapReader:
    def __init__(self, rows: Sequence[GapRow] = (), observations: Sequence[StatsRow] = ()) -> None:
        self.rows = list(rows)
        self.observations = list(observations)
        self.marks: dict[int, datetime] = {}
        self.version: tuple[object, ...] = (1,)
        self.inputs: SeedInputs | None = None
        self.list_calls: list[tuple[GapFilter, int, int]] = []
        self.observation_calls: list[tuple[GapFilter, datetime]] = []
        self.seed_calls: list[tuple[int, datetime, datetime]] = []
        self.open_calls: list[set[int]] = []

    def list_gaps(self, f: GapFilter, *, limit: int, offset: int) -> GapPage:
        self.list_calls.append((f, limit, offset))
        rows = [r for r in self.rows if self._keep(r, f)]
        rows.sort(key=lambda r: (r.formed_at, r.id), reverse=True)
        return GapPage(len(rows), rows[offset : offset + limit])

    @staticmethod
    def _keep(r: GapRow, f: GapFilter) -> bool:
        return (
            (not f.ids or r.id in f.ids)
            and (not f.instrument_ids or r.instrument_id in f.instrument_ids)
            and (not f.kinds or r.kind in f.kinds)
            and (not f.tiers or r.tier in f.tiers)
            and (not f.statuses or r.status in f.statuses)
            and (not f.tfs or r.tf in f.tfs)
            and (not f.directions or r.direction in f.directions)
            and (f.hidden == "all" or r.hidden == (f.hidden == "hidden"))
            and (f.source is None or r.source is f.source)
            and (f.formed_from is None or r.formed_at >= f.formed_from)
            and (f.formed_to is None or r.formed_at < f.formed_to)
            and (
                f.filled_from is None or (r.filled_at is not None and r.filled_at >= f.filled_from)
            )
            and (f.filled_to is None or (r.filled_at is not None and r.filled_at < f.filled_to))
        )

    def fill_observations(self, f: GapFilter, now: datetime) -> list[StatsRow]:
        self.observation_calls.append((f, now))
        return list(self.observations)

    def stats_version(self) -> tuple[object, ...]:
        return self.version

    def watermarks(self) -> dict[int, datetime]:
        return dict(self.marks)

    def seed_inputs(self, instrument_id: int, start: datetime, end: datetime) -> SeedInputs:
        self.seed_calls.append((instrument_id, start, end))
        return self.inputs or SeedInputs((), (), None, {}, None)

    def open_gap_ids(self, ids: Collection[int]) -> set[int]:
        self.open_calls.append(set(ids))
        return {
            r.id
            for r in self.rows
            if r.id in ids and r.filled_at is None and r.status is not GapStatus.FILLED
        }
