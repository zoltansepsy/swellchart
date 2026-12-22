"""Stored gap references are as of a count's last search; the API checks them against the gaps now.

A timeframe re-runs only at its own next bar close, so a gap that filled since can still sit in a
count's target zones or in its `gaps_beyond`. Readers drop those at read time (spec: Gap module ›
Links to the wave engine).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from swellchart.contract import ScenarioOut
from swellchart.gaps.read_store import GapReader
from swellchart.waves.snapshot import Snapshot


def snapshot_gap_ids(snaps: Iterable[Snapshot]) -> set[int]:
    """Every gap a count's zones or invalidation name."""
    ids: set[int] = set()
    for s in snaps:
        ids.update(g.gap_id for g in s.gaps_beyond)
        ids.update(int(r.ref) for z in s.targets for r in z.confluence if r.kind != "higher_tf")
    return ids


def open_ids(reader: GapReader, snaps: Iterable[Snapshot]) -> set[int]:
    """The gaps among those the snapshots name that are open now (no query when none are named)."""
    ids = snapshot_gap_ids(snaps)
    return reader.open_gap_ids(ids) if ids else set()


def drop_closed(reader: GapReader, outs: Sequence[ScenarioOut]) -> None:
    """Remove the gaps that are no longer open from each scenario's `invalidation.gaps_beyond`
    (one query for all of them, none when no scenario names a gap)."""
    ids = {g.gap_id for out in outs for g in out.invalidation.gaps_beyond}
    drop_closed_in(outs, reader.open_gap_ids(ids) if ids else set())


def drop_closed_in(outs: Iterable[ScenarioOut], open_gaps: set[int]) -> None:
    """The same, with the open gaps already known."""
    for out in outs:
        out.invalidation.gaps_beyond = [
            g for g in out.invalidation.gaps_beyond if g.gap_id in open_gaps
        ]
