"""Fakes for the gap read side: the seed store and (below) the gap reader."""

from __future__ import annotations

from collections.abc import Sequence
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
