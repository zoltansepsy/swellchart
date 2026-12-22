from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta

import pytest

from swellchart.data.frame import CANDLE_SCHEMA
from swellchart.data.timeframes import bucket_start
from swellchart.domain import Direction, Guideline, PivotKind
from swellchart.settings import PriceScale, WaveSettings
from swellchart.waves import (
    BarContext,
    Evaluation,
    FlatShape,
    FlatVariant,
    ImpulseShape,
    Penalty,
    SubwaveChecker,
    SubwaveStatus,
    SyntheticSpec,
    ZigzagShape,
    evaluate,
    generate,
)
from swellchart.waves.synthetic import Shape, SyntheticWave, allocate
from tests.wave_fakes import DOWN, UP

S = WaveSettings()
G = Guideline


def judge(sw: SyntheticWave, *, level: int = 1, bars: bool = True) -> Evaluation:
    checker = SubwaveChecker(sw.finer(level), S)
    ctx = BarContext.of(sw.bars, timeframe=sw.spec.timeframe) if bars else None
    return evaluate(sw.count(), S, subwaves=checker, bars=ctx)


def test_default_impulse() -> None:
    sw = generate(SyntheticSpec())
    ev = judge(sw)
    assert ev.validation.accepted
    assert all(c is not None and c.status is SubwaveStatus.MATCH for c in ev.validation.subwaves)
    assert ev.score is not None
    b = ev.score.breakdown
    for gl in (G.W2_RETRACE, G.W3_EXTENSION, G.W4_RETRACE, G.W5_LENGTH):
        assert b[gl] >= 0.999
    assert b[G.ALTERNATION] >= 0.99
    assert b[G.VOLUME] == 1.0
    assert b[G.SUBDIVISION] == 1.0
    assert ev.score.penalties == {}
    assert ev.score.value >= 0.75


@pytest.mark.parametrize("scale", ["linear", "log"])
@pytest.mark.parametrize("direction", [Direction.UP, Direction.DOWN])
@pytest.mark.parametrize(
    "shape", [ImpulseShape(), ZigzagShape(), FlatShape()], ids=["impulse", "zigzag", "flat"]
)
def test_default_shapes_are_accepted_in_every_variant(
    shape: Shape, direction: Direction, scale: PriceScale
) -> None:
    sw = generate(SyntheticSpec(shape=shape, direction=direction, scale=scale))
    ev = judge(sw)
    assert ev.validation.accepted, ev.validation.failures
    assert ev.score is not None
    assert ev.score.penalties == {}


def test_default_zigzag_and_flat_score_high() -> None:
    zz = judge(generate(SyntheticSpec(shape=ZigzagShape())), bars=False)
    assert zz.score is not None
    assert zz.score.breakdown[G.ZIGZAG_B_RETRACE] >= 0.999
    assert zz.score.breakdown[G.ZIGZAG_C_VS_A] >= 0.999
    # three guidelines at 1 and the neutral prior (w0 = 2, score 0.5): (3 + 2 * 0.5) / 5 = 0.8
    assert zz.score.value >= 0.75
    fl = judge(generate(SyntheticSpec(shape=FlatShape())), bars=False)
    assert fl.score is not None
    assert fl.validation.flat_variant is FlatVariant.REGULAR
    assert fl.score.breakdown[G.FLAT_B_RETRACE] >= 0.999
    assert fl.score.breakdown[G.FLAT_C_VS_A] >= 0.999
    assert fl.score.value >= 0.75  # all guidelines 1, shrunk by the neutral prior


def test_expanded_and_running_flats() -> None:
    expanded = judge(generate(SyntheticSpec(shape=FlatShape(b=1.3, c=1.618))), bars=False)
    assert expanded.validation.flat_variant is FlatVariant.EXPANDED
    assert expanded.score is not None
    assert expanded.score.breakdown[G.FLAT_B_RETRACE] >= 0.999
    assert expanded.score.breakdown[G.FLAT_C_VS_A] >= 0.999
    running = judge(generate(SyntheticSpec(shape=FlatShape(b=1.2, c=0.9))), bars=False)
    assert running.validation.accepted
    assert running.validation.flat_variant is FlatVariant.RUNNING
    assert running.score is not None
    assert running.score.penalties == {Penalty.RUNNING_FLAT: S.running_flat_penalty}


@pytest.mark.parametrize("shape", [ImpulseShape(), ZigzagShape(), FlatShape()])
def test_depth_one_leaves_every_wave_unresolved(shape: Shape) -> None:
    sw = generate(SyntheticSpec(shape=shape, depth=1))
    ev = evaluate(sw.count(), S, subwaves=SubwaveChecker(sw.finer(0), S))
    assert ev.validation.accepted
    assert all(
        c is not None and c.status is SubwaveStatus.UNRESOLVED for c in ev.validation.subwaves
    )
    assert ev.score is not None
    assert ev.score.penalties == {
        Penalty.UNRESOLVED_SUBWAVES: pytest.approx(S.unresolved_subwave_penalty)
    }
    with pytest.raises(ValueError, match="no level"):
        sw.finer(1)


def test_depth_three_nests() -> None:
    sw = generate(SyntheticSpec(depth=3, bars=1200))
    assert len(sw.levels) == 3
    assert len(sw.levels[2]) > len(sw.levels[1]) > len(sw.levels[0])
    assert judge(sw, level=1).validation.accepted
    assert judge(sw, level=2).validation.accepted


@pytest.mark.parametrize("seed", range(20))
@pytest.mark.parametrize(
    "shape", [ImpulseShape(), ZigzagShape(), FlatShape()], ids=["impulse", "zigzag", "flat"]
)
def test_ratio_noise_keeps_counts_valid(shape: Shape, seed: int) -> None:
    sw = generate(SyntheticSpec(shape=shape, ratio_noise=0.03, seed=seed))
    ev = judge(sw)
    assert ev.validation.accepted, ev.validation.failures


# ---- bars --------------------------------------------------------------------------------------


@pytest.mark.parametrize("scale", ["linear", "log"])
def test_bars_are_valid_candles_through_every_point(scale: PriceScale) -> None:
    sw = generate(SyntheticSpec(path_noise=0.5, scale=scale, seed=3, depth=3, bars=1200))
    frame = sw.bars
    assert dict(frame.schema) == CANDLE_SCHEMA
    rows = frame.to_dicts()
    for r in rows:
        assert r["h"] >= max(r["o"], r["c"])
        assert r["l"] <= min(r["o"], r["c"])
        assert bucket_start(r["ts_open"], sw.spec.timeframe) == r["ts_open"]
    by_ts = {r["ts_open"]: i for i, r in enumerate(rows)}
    fine = sw.levels[-1]
    for p in fine:
        r = rows[by_ts[p.ts]]
        assert (r["h"] if p.kind is PivotKind.HIGH else r["l"]) == p.price
    for a, b in itertools.pairwise(fine):
        lo, hi = min(a.price, b.price), max(a.price, b.price)
        for r in rows[by_ts[a.ts] + 1 : by_ts[b.ts] + 1]:
            assert lo <= r["l"]
            assert r["h"] <= hi


def test_path_noise_and_seed() -> None:
    quiet = generate(SyntheticSpec(ratio_noise=0.02, seed=7))
    noisy = generate(SyntheticSpec(ratio_noise=0.02, seed=7, path_noise=0.5))
    assert quiet.levels == noisy.levels
    assert not quiet.bars.equals(noisy.bars)
    again = generate(SyntheticSpec(ratio_noise=0.02, seed=7, path_noise=0.5))
    assert again.bars.equals(noisy.bars)
    assert again.points == noisy.points
    assert generate(SyntheticSpec(ratio_noise=0.02, seed=8)).points != quiet.points


def test_levels_alternate() -> None:
    sw = generate(SyntheticSpec())
    kinds = [p.kind for p in sw.levels[1]]
    assert kinds[0] is PivotKind.LOW
    assert all(a is not b for a, b in itertools.pairwise(kinds))
    assert [p.price for p in sw.levels[0]] == [p.price for p in sw.points]
    down = generate(SyntheticSpec(direction=DOWN))
    assert down.points[0].kind is PivotKind.HIGH
    assert generate(SyntheticSpec(direction=UP)).count().direction is UP


def test_count_in_progress() -> None:
    sw = generate(SyntheticSpec())
    c = sw.count(3, in_progress=True)
    assert c.waves == 3
    assert c.last_in_progress
    assert c.points[-1].confirmed_at is None
    assert sw.count(3).points[-1].confirmed_at is not None


def test_last_point_is_confirmed_by_the_end_of_the_bars() -> None:
    sw = generate(SyntheticSpec())
    last_bar = sw.bars["ts_open"][-1]
    assert sw.points[-1].confirmed_at == last_bar + timedelta(hours=4)


def test_allocate() -> None:
    assert allocate(10, [1, 1]) == [5, 5]
    out = allocate(400, [1, 0.618, 1, 1.618, 1])
    assert sum(out) == 400
    assert min(allocate(5, [100, 1, 1, 1, 1])) == 1
    with pytest.raises(ValueError, match="too few"):
        allocate(2, [1, 1, 1])


@pytest.mark.parametrize(
    "spec",
    [
        SyntheticSpec(bars=10),
        SyntheticSpec(start=datetime(2025, 1, 6, 1, tzinfo=UTC)),
        SyntheticSpec(depth=0),
        SyntheticSpec(child=lambda _p, _w: ZigzagShape(b=2.0, c=0.5)),
        SyntheticSpec(child=lambda _p, _w: ImpulseShape()),  # a five where a three is needed
        SyntheticSpec(start_price=1.0, size=5.0, direction=DOWN),  # the path goes below zero
    ],
    ids=["few-bars", "off-grid", "depth", "no-net-move", "wrong-structure", "below-zero"],
)
def test_bad_specs(spec: SyntheticSpec) -> None:
    with pytest.raises(ValueError, match=r"."):
        generate(spec)
