"""Times `group_stats` on synthetic gaps. Not collected by pytest:
`uv run python -m tests.bench_gap_stats`."""

from __future__ import annotations

import random
import time

from swellchart.domain import Direction, GapKind, GapTier, Timeframe
from swellchart.gaps.stats import DAY, DEFAULT_GROUP_BY, StatsRow, group_stats
from swellchart.settings import AnalysisSettings

SIZES = (10_000, 85_000)
RUNS = 5


def rows(n: int) -> list[StatsRow]:
    """Two instruments, all FVG timeframes, 80 % filled, up to 200 days."""
    rnd = random.Random(1)  # noqa: S311 - not a secret
    return [
        StatsRow(
            instrument_id=rnd.choice((1, 2)),
            kind=GapKind.FVG,
            tier=rnd.choice(list(GapTier)),
            tf=rnd.choice((Timeframe.H1, Timeframe.H4, Timeframe.D1)),
            direction=rnd.choice(list(Direction)),
            size=rnd.random() * 0.06,
            tracked=True,
            filled=rnd.random() < 0.8,
            seconds=rnd.randrange(200 * DAY),
        )
        for _ in range(n)
    ]


def main() -> None:
    bounds = AnalysisSettings().gaps.size_buckets_pct
    for n in SIZES:
        data = rows(n)
        times = []
        for _ in range(RUNS):
            started = time.perf_counter()
            group_stats(data, DEFAULT_GROUP_BY, bounds)
            times.append(time.perf_counter() - started)
        print(f"{n:>6,} gaps: {min(times) * 1000:.0f} ms (best of {RUNS})")


if __name__ == "__main__":
    main()
