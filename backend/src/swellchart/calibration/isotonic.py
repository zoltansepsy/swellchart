"""Isotonic calibration as a step function (spec: isotonic regression per timeframe where at least
100 samples exist, otherwise pooled).

Each step is one block's hits over its size, never an interpolation, so the sample size shown
beside a figure is exact. Outside the fitted range there is no figure. Pure.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence

import numpy as np
import numpy.typing as npt

from swellchart.calibration.model import Curve, CurveBlock, Observation
from swellchart.data.timeframes import ORDER
from swellchart.domain import CalibrationBasis, Timeframe

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]

MIN_SAMPLES = 100  # a timeframe's own curve needs this many (spec)
MIN_BLOCK = 30  # a shown figure rests on at least this many
CLIP = (0.01, 0.99)  # no figure says never or always
_Z = 1.959963984540054  # 95%


def wilson(hits: int, n: int) -> tuple[float, float]:
    """The 95% Wilson score interval of `hits` out of `n`."""
    if n <= 0:
        return 0.0, 1.0
    p, z2 = hits / n, _Z * _Z
    middle = p + z2 / (2 * n)
    spread = _Z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    scale = 1 + z2 / n
    return max(0.0, (middle - spread) / scale), min(1.0, (middle + spread) / scale)


def clip(rate: float) -> float:
    return min(CLIP[1], max(CLIP[0], rate))


def fit_blocks(
    confidence: FloatArray, hit: BoolArray, min_block: int = MIN_BLOCK
) -> tuple[CurveBlock, ...]:
    """Pool adjacent violators over the distinct confidences, then merge each block under
    `min_block` into the neighbour with the nearer rate. Rates strictly increase."""
    if len(confidence) == 0:
        return ()
    values, group = np.unique(confidence, return_inverse=True)
    counts = np.bincount(group, minlength=len(values))
    hits = np.bincount(group, weights=hit.astype(np.float64), minlength=len(values))
    blocks: list[tuple[float, float, int, int]] = []  # low, high, n, hits
    for value, n, h in zip(values.tolist(), counts.tolist(), hits.tolist(), strict=True):
        low, high, size, won = value, value, int(n), int(h)
        # Integers, so that equal rates merge exactly.
        while blocks and blocks[-1][3] * size >= won * blocks[-1][2]:
            before = blocks.pop()
            low, size, won = before[0], size + before[2], won + before[3]
        blocks.append((low, high, size, won))
    while len(blocks) > 1 and min(b[2] for b in blocks) < min_block:
        i = min(range(len(blocks)), key=lambda k: blocks[k][2])
        rate = blocks[i][3] / blocks[i][2]

        def distance(k: int, rate: float = rate) -> float:
            return abs(blocks[k][3] / blocks[k][2] - rate)

        neighbours = [k for k in (i - 1, i + 1) if 0 <= k < len(blocks)]
        other = min(neighbours, key=distance)  # the left one on a tie: it comes first
        a, b = blocks[min(i, other)], blocks[max(i, other)]
        blocks[min(i, other) : max(i, other) + 1] = [(a[0], b[1], a[2] + b[2], a[3] + b[3])]
    out = []
    for low, high, n, won in blocks:
        ci_low, ci_high = wilson(won, n)
        out.append(
            CurveBlock(
                low=low, high=high, n=n, hits=won, rate=won / n, ci_low=ci_low, ci_high=ci_high
            )
        )
    return tuple(out)


def _boundaries(blocks: Sequence[CurveBlock]) -> list[float]:
    """Between two blocks: the midpoint of the gap. A value on it belongs to the upper one."""
    return [(a.high + b.low) / 2 for a, b in itertools.pairwise(blocks)]


def lookup(blocks: Sequence[CurveBlock], confidence: float) -> CurveBlock | None:
    """The block a figure is served from. None outside the fitted range: no extrapolation."""
    if not blocks or not blocks[0].low <= confidence <= blocks[-1].high:
        return None
    return blocks[int(np.searchsorted(_boundaries(blocks), confidence, side="right"))]


def predict(blocks: Sequence[CurveBlock], confidence: FloatArray) -> FloatArray:
    """The clipped rate of each confidence, for losses: beyond the range, the end block's."""
    if not blocks:
        raise ValueError("a curve needs a block")
    rates = np.clip(np.array([b.rate for b in blocks], dtype=np.float64), *CLIP)
    found = np.searchsorted(np.array(_boundaries(blocks)), confidence, side="right")
    out: FloatArray = rates[found]
    return out


def _curve(
    basis: CalibrationBasis,
    observations: Sequence[Observation],
    timeframes: Sequence[Timeframe],
    covers: Sequence[Timeframe],
    *,
    pooled: bool,
) -> Curve:
    confidence = np.array([o.confidence for o in observations], dtype=np.float64)
    hit = np.array([o.hit for o in observations], dtype=np.bool_)
    samples = {tf: sum(1 for o in observations if o.timeframe is tf) for tf in timeframes}
    return Curve(
        basis=basis,
        pooled=pooled,
        timeframes=[tf for tf in timeframes if samples[tf]],  # the ones that gave it data
        covers=list(covers),
        samples={tf: n for tf, n in samples.items() if n},
        n=len(observations),
        hits=int(hit.sum()),
        blocks=list(fit_blocks(confidence, hit)),
    )


def fit_curves(
    observations: Sequence[Observation],
    basis: CalibrationBasis,
    replayed: Sequence[Timeframe],
) -> list[Curve]:
    """The pooling rule: a replayed timeframe with `MIN_SAMPLES` has its own curve; the others
    share one fitted on every replayed timeframe together, if those are enough."""
    tfs = sorted(set(replayed), key=ORDER.index)
    mine = {tf: [o for o in observations if o.timeframe is tf] for tf in tfs}
    curves = [
        _curve(basis, mine[tf], [tf], [tf], pooled=False)
        for tf in tfs
        if len(mine[tf]) >= MIN_SAMPLES
    ]
    short = [tf for tf in tfs if len(mine[tf]) < MIN_SAMPLES]
    everything = [o for o in observations if o.timeframe in mine]
    if short and len(everything) >= MIN_SAMPLES:
        curves.append(_curve(basis, everything, tfs, short, pooled=True))
    return curves


def curve_for(curves: Sequence[Curve], basis: CalibrationBasis, tf: Timeframe) -> Curve | None:
    return next((c for c in curves if c.basis is basis and tf in c.covers), None)
