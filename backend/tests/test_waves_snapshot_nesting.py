"""#22's additions to the snapshot: parent, confluence refs, gaps beyond, notation, rows."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from swellchart.contract import ScenarioOut
from swellchart.domain import Degree, GapKind, Pattern, Timeframe
from swellchart.waves.position import Zone
from swellchart.waves.progress import Correction
from swellchart.waves.refs import ConfluenceRef, GapRef, confluence_from_json, confluence_to_json
from swellchart.waves.snapshot import Snapshot
from swellchart.waves.trees import describe
from tests.nest_fakes import snap

REF = ConfluenceRef(
    "cme_gap", "12", "CME gap fill target, 2025-10-13 (gap 12)", 1.0, 130.5, None, None, 131.0
)
FVG = ConfluenceRef(
    "fvg", "13", "1h FVG 2025-10-13 08:00 UTC (gap 13)", 0.5, None, 129.0, 130.0, None
)
GAP = GapRef(21, GapKind.CME_SESSION, "CME gap fill target, 2025-10-06 (gap 21)", 99.4, 0.006)
LEGS = [(0, 100), (240, 120), (480, 110), (720, 125)]


def full() -> Snapshot:
    return snap(
        "btc-4h-000001",
        Timeframe.H4,
        Degree.INTERMEDIATE,
        LEGS,
        parent_id="btc-1d-000002",
        targets=(Zone(130.0, 131.0, ("3 = 1 × 1", "1d: (3) = 1 × (1)"), 3.5, (REF, FVG)),),
        gaps_beyond=(GAP,),
        subwave=(3, 5),
    )


def as_row(s: Snapshot) -> dict[str, Any]:
    return {**s.to_row(), "head_current": True}


def test_a_snapshot_round_trips_through_its_row() -> None:
    s = full()
    row = as_row(s)
    assert row["parent_id"] == "btc-1d-000002"
    assert row["targets"][0]["confluence"] == [REF.name, FVG.name]
    assert row["invalidation"]["gaps_beyond"][0]["gap_id"] == 21
    back = Snapshot.from_row(row, s.instrument)
    assert back == s


def test_rows_written_before_nesting_still_load() -> None:
    row = as_row(full())
    for t in row["targets"]:
        del t["refs"]
    del row["invalidation"]["gaps_beyond"]
    row["parent_id"] = None
    back = Snapshot.from_row(row, "x")
    assert back.parent_id is None
    assert back.gaps_beyond == ()
    assert back.targets[0].confluence == ()


def test_confluence_json_round_trip() -> None:
    for r in (REF, FVG):
        assert confluence_from_json(confluence_to_json(r)) == r


def test_the_fingerprint_covers_parent_confluence_and_gaps() -> None:
    s = full()
    assert replace(s, parent_id=None).fingerprint() != s.fingerprint()
    renamed = replace(REF, name="CME gap fill target, 2025-10-14 (gap 12)")
    zone = replace(s.targets[0], confluence=(renamed, FVG))
    assert replace(s, targets=(zone,)).fingerprint() != s.fingerprint()
    assert replace(s, gaps_beyond=()).fingerprint() != s.fingerprint()
    # Prices of a confluence ref (the basis drifts) and the in-progress end are not in it.
    moved = replace(REF, price=130.7, raw_price=131.2)
    zone = replace(s.targets[0], confluence=(moved, FVG))
    assert replace(s, targets=(zone,)).fingerprint() == s.fingerprint()


def test_the_contract_carries_notation_children_and_gaps() -> None:
    out = full().to_contract(children=["btc-1h-000009"])
    assert isinstance(out, ScenarioOut)
    assert out.parent_id == "btc-1d-000002"
    assert out.children == ["btc-1h-000009"]
    assert out.position_notation == "wave 3 of (3) in progress"
    assert out.position == "wave 3 in progress, subwave 3 of 5"  # stays plain
    assert [w.label for w in out.waves] == ["1", "2", "3"]
    assert [w.notation for w in out.waves] == ["(1)", "(2)", "(3)"]
    assert out.targets[0].confluence == [REF.name, FVG.name]
    assert out.invalidation.gaps_beyond[0].gap_id == 21
    assert out.invalidation.gaps_beyond[0].kind is GapKind.CME_SESSION


def test_a_complete_count_reads_complete() -> None:
    s = snap(
        "z",
        Timeframe.H4,
        Degree.MINOR,
        [(0, 100), (10, 120), (20, 110), (30, 140)],
        pattern=Pattern.ZIGZAG,
        in_progress=False,
    )
    assert s.to_contract().position_notation == "zigzag complete"


def test_a_correction_round_trips_and_adds_nothing_when_there_is_none() -> None:
    plain = full()
    assert "correction" not in plain.to_row()["labels"]
    extreme = replace(plain.points[-1], price=90.0, confirmed_at=None)
    done = replace(
        plain,
        in_progress=False,
        points=(*plain.points[:-1], replace(plain.points[-1], confirmed_at=plain.points[-1].ts)),
        correction=Correction(extreme, plain.points[1], None),
    )
    assert Snapshot.from_row(as_row(done), done.instrument) == done
    assert done.fingerprint() != replace(done, correction=None).fingerprint()
    moved = replace(done, correction=Correction(replace(extreme, price=80.0), plain.points[1]))
    assert moved.fingerprint() == done.fingerprint()
    assert done.to_contract().position_notation == "impulse complete, correction in progress"
    assert describe(done) == "impulse complete, correction in progress"
