"""Golden wave counts: the owner's hand-labelled BTC counts must pass the hard rules.

Drop JSON files into tests/golden/waves/ (format in its README). Until one exists the case test
skips. #20 adds "ranks in the top 5" against stored candles.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import AwareDatetime, BaseModel, ConfigDict

from swellchart.domain import Degree, Direction, Pattern, PivotKind, Timeframe
from swellchart.settings import WaveSettings
from swellchart.waves import Point, SubwaveChecker, WaveCount, validate
from tests.wave_fakes import first_kind, other

GOLDEN = Path(__file__).parent / "golden" / "waves"


class GoldenPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ts: AwareDatetime
    price: float


class GoldenPivot(GoldenPoint):
    kind: PivotKind


class GoldenCount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    instrument: str
    timeframe: Timeframe
    degree: Degree
    pattern: Pattern
    direction: Direction
    points: list[GoldenPoint]
    last_in_progress: bool = False
    finer: list[GoldenPivot] = []
    source: str | None = None
    notes: str | None = None

    def count(self, settings: WaveSettings) -> WaveCount:
        kind = first_kind(self.direction)
        pts: list[Point] = []
        for i, p in enumerate(self.points):
            last = i == len(self.points) - 1
            conf = None if (last and self.last_in_progress) else p.ts
            pts.append(Point(p.ts, p.price, kind, conf))
            kind = other(kind)
        return WaveCount(
            self.pattern,
            self.direction,
            tuple(pts),
            settings.price_scale.get(self.degree, "linear"),
            self.last_in_progress,
        )

    def finer_pivots(self) -> list[Point]:
        return [Point(p.ts, p.price, p.kind, p.ts) for p in self.finer]


CASES = sorted(GOLDEN.glob("*.json"))


@pytest.mark.parametrize("path", CASES, ids=[p.stem for p in CASES])
def test_golden_count_passes_the_hard_rules(path: Path) -> None:
    golden = GoldenCount.model_validate_json(path.read_text())
    settings = WaveSettings()
    checker = SubwaveChecker(golden.finer_pivots(), settings)
    result = validate(golden.count(settings), settings, checker)
    assert result.accepted, f"{golden.name}: " + "; ".join(
        f"{r.rule.value}: {r.detail}" for r in result.failures
    )


@pytest.mark.skipif(bool(CASES), reason="golden counts exist")
def test_no_golden_counts_yet() -> None:
    pytest.skip("no golden wave counts yet (owner question in docs/decisions.md)")


def test_the_example_file_parses_and_passes() -> None:
    golden = GoldenCount.model_validate_json((GOLDEN / "example.json.sample").read_text())
    settings = WaveSettings()
    assert validate(golden.count(settings), settings).accepted


def test_a_timestamp_without_an_offset_is_a_validation_error() -> None:
    with pytest.raises(ValueError, match="ts"):
        GoldenPoint.model_validate({"ts": "2024-01-01T00:00:00", "price": 1})
