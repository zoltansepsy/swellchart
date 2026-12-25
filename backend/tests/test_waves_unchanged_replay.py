"""Off means unchanged, over several timeframes (#104): a replay of 4h, 1d and 1w with nesting and
FVGs, compared with a digest of everything the waves step gave at every close.

The golden file was made by running this file against main's code as it was before the first
setting that is off by default (`git worktree add <dir> origin/main`, copy this file there, run it
with SWELLCHART_WRITE_GOLDEN=1 and copy the file back). It is not to be regenerated to make a
change pass.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from swellchart.backtest.replay import replay_chunk
from swellchart.domain import Timeframe
from swellchart.waves.synthetic import SyntheticSpec, generate
from tests import test_backtest_replay as replays
from tests.backtest_fakes import bars_from_minutes, job, minutes_of_bars, shifted, sources
from tests.data_fakes import BINANCE, BYBIT, MemoryCandleStore

GOLDEN = Path(__file__).parent / "golden" / "engine" / "off_replay.json"
TIMEFRAMES = ("4h", "1d", "1w")
CUT = datetime(2025, 3, 3, 1, 0, tzinfo=UTC)  # a Monday: the daily and weekly bars just closed
DAYS = 700


def world() -> tuple[MemoryCandleStore, list[Any]]:
    wave = generate(
        SyntheticSpec(
            timeframe=Timeframe.D1,
            bars=DAYS,
            depth=2,
            start_price=20_000,
            size=3.0,
            seed=3,
            path_noise=1.0,
            start=datetime(2023, 4, 3, tzinfo=UTC),
        )
    )
    minutes = minutes_of_bars(wave.bars, Timeframe.D1)
    minutes = minutes.filter(pl.col("ts_open") < CUT + timedelta(days=1))
    candles = MemoryCandleStore()
    candles.upsert(BINANCE.id, Timeframe.M1, minutes)
    candles.upsert(BYBIT.id, Timeframe.M1, shifted(minutes, 10))
    gaps: list[Any] = []
    for i, name in enumerate(TIMEFRAMES):
        tf = Timeframe(name)
        bars = bars_from_minutes(minutes, tf)
        candles.upsert(BINANCE.id, tf, bars)
        if tf is not Timeframe.W1:
            gaps += replays.fvgs(bars, tf, first_id=i * 100_000)
    return candles, gaps


def plain(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        # The engine version is left out: bumping it is not a change of output.
        return {str(k): plain(v) for k, v in value.items() if k != "engine_version"}
    if isinstance(value, list | tuple):
        return [plain(v) for v in value]
    return value


def written() -> dict[str, Any]:
    candles, gaps = world()
    chunk = job(
        record_start=CUT - timedelta(days=28),
        record_end=CUT,
        warmup_days=28,
        timeframes=TIMEFRAMES,
        analysis={"data": {"analysis_lookback_bars": 200}, "waves": {"beam_width": 20}},
        min_reward_to_risk=0.5,
    )
    seen: list[tuple[Any, ...]] = []
    replay_chunk(chunk, sources(candles, gaps=gaps), steps_factory=replays.recording(seen))
    closes = [e for e in seen if e[2] != "swings"]
    content = [
        {
            "tf": tf.value,
            "as_of": plain(as_of),
            "ran": ran,
            "scenarios": [plain(s.to_row()) for s in scenarios],
            "events": [
                plain({"id": e.scenario_id, "type": e.type.value, "payload": e.payload})
                for e in events
            ],
        }
        for tf, as_of, ran, _reason, scenarios, events in closes
    ]
    rows = [s for entry in content for s in entry["scenarios"]]
    text = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return {
        "snapshots": dict(sorted(Counter(r["tf"] for r in rows).items())),
        "scales": sorted({r["labels"]["scale"] for r in rows}),
        "degrees": sorted({r["degree"] for r in rows}),
        "confluence": sum(bool(z["confluence"]) for r in rows for z in r["targets"]),
        "with_parent": sum(bool(r["parent_id"]) for r in rows),
        "events": sum(len(e["events"]) for e in content),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


def test_the_default_replay_is_unchanged() -> None:
    found = written()
    if os.environ.get("SWELLCHART_WRITE_GOLDEN"):
        GOLDEN.write_text(json.dumps(found, indent=2) + "\n")
    assert found == json.loads(GOLDEN.read_text())
