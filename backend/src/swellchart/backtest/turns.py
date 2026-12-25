"""How soon the leading count names a new wave after a major turn, with and without a setting
(#104). Reads the database, never writes to it.

    python -m swellchart.backtest.turns replay --start 2019-01-01 --end 2020-01-01 \\
        --variant B --set waves.move_on_retrace=0.382 --out turns104/B
    python -m swellchart.backtest.turns report turns104/A turns104/B turns104/C [--json FILE]

`replay` runs the live pipeline's own steps over one calendar year of 2018 to 2024, without the
planner, and records what the shown counts said at every close. `report` compares such folders;
the first is the baseline, and the rule that judges the others was fixed before any result.
Needs DATABASE_URL, SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY for `replay`.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import statistics
import sys
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from datetime import time as day_time
from pathlib import Path
from typing import Any, assert_never
from uuid import UUID

from swellchart import ENGINE_VERSION
from swellchart.backtest.model import ChunkJob, ChunkSpec
from swellchart.backtest.replay import ReplayContext, replay_chunk, replay_steps
from swellchart.backtest.sources import ReplaySources
from swellchart.data.step import BarData
from swellchart.data.timeframes import DURATION
from swellchart.db import get_analysis_settings_store
from swellchart.domain import PivotKind, Timeframe
from swellchart.env import get_env
from swellchart.pipeline import BarClose, Step
from swellchart.planner.step import plan_instrument_for
from swellchart.settings import AnalysisSettings, UserSettings, merge_overrides
from swellchart.waves.snapshot import Snapshot, correction_to_json, level_to_json
from swellchart.waves.step import WaveResult

# The data this may be judged on: no number is chosen on 2025 or later (#104).
FIRST_DAY, LAST_DAY = date(2018, 1, 1), date(2024, 12, 1)
WARMUP_DAYS = 30
RECORDED_RANKS = 5
# The major turns, by month: the day and the price are the extreme daily bar of that month.
TURNS: tuple[tuple[int, int, PivotKind], ...] = (
    (2017, 12, PivotKind.HIGH),
    (2018, 12, PivotKind.LOW),
    (2019, 6, PivotKind.HIGH),
    (2020, 3, PivotKind.LOW),
    (2021, 11, PivotKind.HIGH),
    (2022, 11, PivotKind.LOW),
)
REPORT_TIMEFRAMES = (Timeframe.D1, Timeframe.W1)
# A call is false when price goes beyond its pivot this soon.
CALL_WINDOW = timedelta(weeks=13)

# The decision rule.
NAMED_FACTOR = 0.5  # the median of the cells, against the baseline's
LATER_WEEKS = 4.0  # no cell later than the baseline's by more
SHARE_MARGIN = 0.10  # false calls no more, first targets reached no less, than this apart
TIE = 0.02  # two passing variants this close in false calls: the first named wins
EPS = 1e-9  # float rounding must not decide a limit: 0.4 - 0.3 is above 0.1

_WEEK = timedelta(weeks=1)
_NOBODY = UUID(int=0)


@dataclass
class TurnsDeps:
    sources: Callable[[], ReplaySources]
    overrides: Callable[[], dict[str, Any]]  # the shared analysis settings
    max_rss_mb: Callable[[], int]


def default_deps() -> TurnsDeps:
    return TurnsDeps(
        sources=ReplaySources.from_env,
        overrides=lambda: get_analysis_settings_store().load_overrides(),
        max_rss_mb=lambda: get_env().backtest_chunk_max_rss_mb,
    )


# Replay -----------------------------------------------------------------------------------------


class _Timed:
    """The waves step, with the CPU seconds of its last call."""

    def __init__(self, step: Step) -> None:
        self.name = step.name
        self._step = step
        self.seconds = 0.0

    def __call__(self, bar: BarClose) -> Any:
        started = time.process_time()
        out = self._step(bar)
        self.seconds = time.process_time() - started
        return out


def _count(s: Snapshot) -> dict[str, Any]:
    return {
        "id": s.id,
        "rank": s.rank,
        "pattern": s.pattern.value,
        "direction": s.direction.value,
        "in_progress": s.in_progress,
        "position": s.position,
        "points": [[p.ts.isoformat(), p.price, p.kind.value] for p in s.points],
        "score": s.score,
        "targets": [{"low": z.low, "high": z.high, "basis": list(z.basis)} for z in s.targets],
        "targets_hit": s.targets_hit,
        "invalidation": level_to_json(s.invalidation),
        "correction": None if s.correction is None else correction_to_json(s.correction),
    }


class _Observe:
    """The last step: what the close left behind."""

    name = "observe"

    def __init__(self, waves: _Timed, since: datetime, until: datetime) -> None:
        self._waves = waves
        self._since, self._until = since, until
        self.closes: list[dict[str, Any]] = []

    def __call__(self, bar: BarClose) -> None:
        if not self._since < bar.as_of <= self._until:
            return
        data, waves = bar.results.get("data"), bar.results.get("waves")
        if (
            not isinstance(data, BarData)
            or not isinstance(waves, WaveResult)
            or data.bars.is_empty()
        ):
            return
        ts, o, h, low, c = data.bars.select("ts_open", "o", "h", "l", "c").row(-1)
        shown = [s for s in waves.scenarios if s.rank is not None and s.rank <= RECORDED_RANKS]
        self.closes.append(
            {
                "tf": bar.timeframe.value,
                "as_of": bar.as_of.isoformat(),
                "bar": [ts.isoformat(), o, h, low, c],
                "ran": waves.ran,
                "seconds": round(self._waves.seconds, 4),
                "events": dict(sorted(Counter(e.type.value for e in waves.events).items())),
                "counts": [_count(s) for s in sorted(shown, key=lambda s: s.rank or 0)],
            }
        )


def _assignments(pairs: Sequence[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for pair in pairs:
        key, sep, text = pair.partition("=")
        if not sep or not key:
            raise ValueError(f"--set takes key=value, not {pair!r}")
        try:
            value: Any = json.loads(text)
        except json.JSONDecodeError:
            value = text
        for part in reversed(key.split(".")):
            value = {part: value}
        out = merge_overrides(out, value)
    return out


def check_range(start: date, end: date) -> None:
    if not FIRST_DAY <= start < end <= LAST_DAY:
        raise ValueError(f"--start and --end must lie within {FIRST_DAY} to {LAST_DAY}, in order")
    if (end - timedelta(days=1)).year != start.year:
        raise ValueError("--start and --end must lie in one calendar year")


def replay(args: argparse.Namespace, deps: TurnsDeps) -> Path:
    check_range(args.start, args.end)
    # Before the first connection: nothing this process does can write.
    os.environ["PGOPTIONS"] = "-c default_transaction_read_only=on"
    base = AnalysisSettings.from_overrides(deps.overrides()).model_dump(mode="json")
    changes = merge_overrides(
        _assignments(args.set),
        {
            "data": {"timeframes": args.timeframes.split(",")},
            "backtest": {"warmup_days": WARMUP_DAYS, "runout_days": 0},
        },
    )
    settings = AnalysisSettings.model_validate(merge_overrides(base, changes))
    instrument = settings.data.wave_series_btc
    perp = plan_instrument_for(instrument, settings)
    if perp is None:
        raise ValueError(f"{instrument} has no plan instrument")
    start = datetime.combine(args.start, day_time(), UTC)
    end = datetime.combine(args.end, day_time(), UTC)
    warmup = start - timedelta(days=WARMUP_DAYS)
    job = ChunkJob(
        0,
        _NOBODY,
        1,
        ChunkSpec(start.year, start, end, warmup),
        instrument,
        perp,
        settings.model_dump(mode="json"),
        UserSettings().model_dump(mode="json"),
        deps.max_rss_mb(),
    )
    observers: list[_Observe] = []

    def steps(ctx: ReplayContext) -> list[Step]:
        kept = [s for s in replay_steps(ctx) if s.name != "plans"]
        timed = next(_Timed(s) for s in kept if s.name == "waves")
        # The first year also records its warm-up, so the high of December 2017 is covered.
        observers.append(_Observe(timed, warmup if args.start == FIRST_DAY else start, end))
        return [*(timed if s.name == "waves" else s for s in kept), observers[-1]]

    replay_chunk(job, deps.sources(), steps_factory=steps)
    args.out.mkdir(parents=True, exist_ok=True)
    path: Path = args.out / f"{args.start}_{args.end}.json"
    partial = path.with_suffix(".tmp")
    partial.write_text(
        json.dumps(
            {
                "start": args.start.isoformat(),
                "end": args.end.isoformat(),
                "variant": args.variant,
                "engine_version": ENGINE_VERSION,
                "settings": settings.model_dump(mode="json"),
                "closes": observers[-1].closes,
            },
            separators=(",", ":"),
        )
    )
    partial.replace(path)
    return path


# Report -----------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Turn:
    name: str  # "2017-12 high"
    kind: PivotKind
    ts: datetime  # ts_open of the bar of this timeframe that holds it
    price: float
    ends: datetime  # the next turn's bar, or the end of the data judged


@dataclass(frozen=True, slots=True)
class Cell:
    turn: str
    tf: str
    weeks: float  # until the leader named it; the whole horizon when it never did
    named: bool
    kept: float | None  # share of the later closes that still name it
    zone_miss_pct: float | None  # next turn's price to the nearest zone when first named


@dataclass(frozen=True, slots=True)
class Call:
    tf: str
    as_of: datetime
    pivot: datetime
    false: bool
    open_target: bool
    reached: bool  # its first zone, before price went beyond the pivot


def _when(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _is_high(kind: PivotKind) -> bool:
    """Exhaustive: mypy rejects a case that is not one of the two, and neither is ever read as
    the other."""
    match kind:
        case PivotKind.HIGH:
            return True
        case PivotKind.LOW:
            return False
        case _:
            assert_never(kind)


def _closes(records: Sequence[Mapping[str, Any]], tf: Timeframe) -> list[Mapping[str, Any]]:
    mine = {r["as_of"]: r for r in records if r["tf"] == tf.value}
    return sorted(mine.values(), key=lambda r: _when(r["as_of"]))


def turns_of(records: Sequence[Mapping[str, Any]], tf: Timeframe) -> list[Turn]:
    """The major turns the records hold, on `tf`'s bars."""
    daily = [r["bar"] for r in _closes(records, Timeframe.D1)]
    found: list[tuple[str, PivotKind, datetime, float]] = []
    for year, month, kind in TURNS:
        bars = [b for b in daily if (_when(b[0]).year, _when(b[0]).month) == (year, month)]
        if not bars:
            continue
        column, pick, word = (2, max, "high") if _is_high(kind) else (3, min, "low")
        best = pick(bars, key=lambda b: b[column])
        found.append((f"{year}-{month:02d} {word}", kind, _when(best[0]), float(best[column])))
    frame = [_when(r["bar"][0]) for r in _closes(records, tf)]
    at: list[tuple[str, PivotKind, datetime, float]] = []
    for name, kind, day, price in found:
        holding = [t for t in frame if t <= day < t + DURATION[tf]]
        if holding:
            at.append((name, kind, holding[-1], price))
    last = datetime.combine(LAST_DAY, day_time(), UTC)
    return [
        Turn(name, kind, ts, price, at[i + 1][2] if i + 1 < len(at) else last)
        for i, (name, kind, ts, price) in enumerate(at)
    ]


def _leader(close: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return next((c for c in close["counts"] if c["rank"] == 1), None)


def _closed_points(count: Mapping[str, Any]) -> list[tuple[str, float, PivotKind]]:
    """The points of the waves that have ended. An unknown kind raises ValueError."""
    points = [(ts, float(price), PivotKind(kind)) for ts, price, kind in count["points"]]
    return points[:-1] if count["in_progress"] else points


def _names(count: Mapping[str, Any] | None, turn: Turn, tf: Timeframe) -> bool:
    return count is not None and any(
        kind is turn.kind and abs(_when(ts) - turn.ts) <= DURATION[tf]
        for ts, _, kind in _closed_points(count)
    )


def _zone_miss(count: Mapping[str, Any], price: float) -> float | None:
    gaps = [max(z["low"] - price, price - z["high"], 0.0) for z in count["targets"]]
    return 100 * min(gaps) / price if gaps else None


def cells_of(records: Sequence[Mapping[str, Any]]) -> list[Cell]:
    out: list[Cell] = []
    for tf in REPORT_TIMEFRAMES:
        closes = _closes(records, tf)
        turns = turns_of(records, tf)
        for i, turn in enumerate(turns):
            later = [c for c in closes if turn.ts < _when(c["as_of"]) <= turn.ends]
            named = [_names(_leader(c), turn, tf) for c in later]
            first = named.index(True) if True in named else None
            miss = kept = None
            until = turn.ends
            if first is not None:
                until = _when(later[first]["as_of"])
                after = named[first + 1 :]
                kept = sum(after) / len(after) if after else None
                leader = _leader(later[first])
                if leader is not None and i + 1 < len(turns):
                    miss = _zone_miss(leader, turns[i + 1].price)
            weeks = (until - turn.ts) / _WEEK
            out.append(Cell(turn.name, tf.value, weeks, first is not None, kept, miss))
    return out


def calls_of(records: Sequence[Mapping[str, Any]]) -> list[Call]:
    """The first close at which each timeframe's leader took a pivot as its last closed point;
    those without 13 weeks of data after them are left out."""
    out: list[Call] = []
    for tf in REPORT_TIMEFRAMES:
        closes = _closes(records, tf)
        if not closes:
            continue
        data_end = _when(closes[-1]["as_of"])
        seen: set[tuple[str, PivotKind]] = set()
        for close in closes:
            leader = _leader(close)
            if leader is None:
                continue
            points = _closed_points(leader)
            if not points:
                continue
            ts, price, kind = points[-1]
            if (ts, kind) in seen:
                continue
            seen.add((ts, kind))
            made, pivot = _when(close["as_of"]), _when(ts)
            if made + CALL_WINDOW > data_end:
                continue
            high = _is_high(kind)
            zones = leader["targets"]
            open_target = bool(zones) and leader["targets_hit"] == 0
            false = reached = over = False
            for other in closes:
                bar_ts, _, h, low, _ = other["bar"]
                if _when(bar_ts) <= pivot:
                    continue
                beyond = h > price if high else low < price
                as_of = _when(other["as_of"])
                if beyond and as_of <= made + CALL_WINDOW:
                    false = True
                over = over or beyond
                if open_target and as_of > made and not over and not reached:
                    reached = low <= zones[0]["high"] if high else h >= zones[0]["low"]
            out.append(Call(tf.value, made, pivot, false, open_target, reached))
    return out


def _share(flags: Sequence[bool]) -> float | None:
    return sum(flags) / len(flags) if flags else None


def _percentile(values: Sequence[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def costs_of(records: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for tf in sorted({r["tf"] for r in records}):
        seconds = [r["seconds"] for r in records if r["tf"] == tf and r["ran"] == "searched"]
        if seconds:
            out[tf] = {
                "searches": len(seconds),
                "p50": _percentile(seconds, 0.5),
                "p95": _percentile(seconds, 0.95),
                "max": max(seconds),
            }
    return out


def summary_of(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    cells, calls = cells_of(records), calls_of(records)
    return {
        "cells": [asdict(c) for c in cells],
        "median_weeks": statistics.median(c.weeks for c in cells) if cells else None,
        "calls": len(calls),
        "false_calls": _share([c.false for c in calls]),
        "open_targets": sum(c.open_target for c in calls),
        "targets_reached": _share([c.reached for c in calls if c.open_target]),
        "search_seconds": costs_of(records),
    }


def judge(baseline: Mapping[str, Any], variant: Mapping[str, Any]) -> dict[str, bool]:
    """The four conditions a variant has to meet against the baseline."""
    base = {(c["turn"], c["tf"]): c["weeks"] for c in baseline["cells"]}
    mine = {(c["turn"], c["tf"]): c["weeks"] for c in variant["cells"]}
    comparable = bool(base) and base.keys() == mine.keys()
    false, base_false = variant["false_calls"], baseline["false_calls"]
    reached, base_reached = variant["targets_reached"], baseline["targets_reached"]
    return {
        "median_weeks_halved": comparable
        and variant["median_weeks"] <= NAMED_FACTOR * baseline["median_weeks"] + EPS,
        "no_cell_much_later": comparable
        and all(mine[k] - base[k] <= LATER_WEEKS + EPS for k in base),
        "false_calls_close": false is None
        or base_false is None
        or false - base_false <= SHARE_MARGIN + EPS,
        "targets_reached_close": base_reached is None
        or (reached is not None and base_reached - reached <= SHARE_MARGIN + EPS),
    }


def choose(passing: Sequence[tuple[str, float | None]]) -> str | None:
    """Of the variants that pass, in the order named: the one with the fewest false calls, the
    first of those within 2 points of it."""
    if not passing:
        return None
    least = min(f if f is not None else 0.0 for _, f in passing)
    return next(n for n, f in passing if (f if f is not None else 0.0) - least <= TIE + EPS)


def load(folder: Path) -> tuple[set[tuple[str, str]], list[dict[str, Any]]]:
    """The ranges a folder's runs cover, and their closes."""
    files = sorted(folder.glob("*.json"))
    if not files:
        raise ValueError(f"no replay in {folder}")
    ranges: set[tuple[str, str]] = set()
    closes: list[dict[str, Any]] = []
    for path in files:
        raw = json.loads(path.read_text())
        ranges.add((raw["start"], raw["end"]))
        closes += raw["closes"]
    return ranges, closes


def build_report(folders: Sequence[Path]) -> dict[str, Any]:
    ranges, baseline_closes = load(folders[0])
    baseline = summary_of(baseline_closes)
    variants = {folders[0].name: baseline}
    verdicts: dict[str, dict[str, bool]] = {}
    for folder in folders[1:]:
        theirs, closes = load(folder)
        if theirs != ranges:
            raise ValueError(f"{folder} does not cover the same ranges as {folders[0]}")
        variants[folder.name] = summary_of(closes)
        verdicts[folder.name] = judge(baseline, variants[folder.name])
    passing = [
        (name, variants[name]["false_calls"])
        for name, verdict in verdicts.items()
        if all(verdict.values())
    ]
    return {
        "baseline": folders[0].name,
        "variants": variants,
        "verdicts": verdicts,
        "chosen": choose(passing),
    }


def _percent(value: float | None) -> str:
    return "-" if value is None else f"{100 * value:.0f}%"


def report_text(report: Mapping[str, Any]) -> str:
    names = list(report["variants"])
    cells = [{(c["turn"], c["tf"]): c for c in report["variants"][n]["cells"]} for n in names]
    lines = [
        f"Weeks until the rank-1 count names the turn (* never); baseline: {report['baseline']}.",
        "Twelve cells are few: read every one.",
        "",
        " ".join(f"{h:<22}" for h in ["turn", *names]),
    ]
    for key in cells[0]:
        row = [f"{key[0]} {key[1]}"]
        for mine in cells:
            c = mine.get(key)
            if c is None:
                row.append("-")
                continue
            miss = c["zone_miss_pct"]
            off = "" if miss is None else f" (zone {miss:.0f}% off)"
            row.append(f"{c['weeks']:.0f}{'' if c['named'] else '*'}{off}")
        lines.append(" ".join(f"{v:<22}" for v in row))
    lines.append("")
    for name in names:
        s = report["variants"][name]
        lines.append(
            f"{name}: median {s['median_weeks']} weeks; {s['calls']} calls, "
            f"{_percent(s['false_calls'])} false; {s['open_targets']} with an open first target, "
            f"{_percent(s['targets_reached'])} reached"
        )
        for tf, c in s["search_seconds"].items():
            lines.append(
                f"  {tf} search seconds: p50 {c['p50']:.2f}, p95 {c['p95']:.2f}, "
                f"max {c['max']:.2f} over {c['searches']:.0f}"
            )
    for name, verdict in report["verdicts"].items():
        failed = [k for k, ok in verdict.items() if not ok]
        lines.append(f"{name}: {'passes' if not failed else 'fails ' + ', '.join(failed)}")
    lines.append(f"Chosen: {report['chosen'] or 'none'}")
    return "\n".join(lines)


# Command line ------------------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m swellchart.backtest.turns")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("replay")
    run.add_argument("--start", type=date.fromisoformat, required=True)
    run.add_argument("--end", type=date.fromisoformat, required=True)
    run.add_argument("--variant", required=True)
    run.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    run.add_argument("--timeframes", default="1d,1w")
    run.add_argument("--out", type=Path, required=True)
    rep = sub.add_parser("report")
    rep.add_argument("folders", type=Path, nargs="+")
    rep.add_argument("--json", type=Path)
    return parser


def main(argv: Sequence[str] | None = None, deps: TurnsDeps | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.command == "replay":
            print(replay(args, deps or default_deps()))
            return 0
        report = build_report(args.folders)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.json is not None:
        args.json.write_text(json.dumps(report, indent=2, default=str))
    print(report_text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
