"""Whether waves ended inside the time windows their counts gave them (#104), from the files a
`turns replay` wrote. Reads nothing else and writes only the report asked for.

    python -m swellchart.backtest.windows turns104/B [--json FILE]

A window is worked out again from the points of each recorded count, by the code the live step
uses, so a replay made with time windows off serves. The rule, fixed before any result: of the
waves that ended during the replay (at least 30), at least half ended inside their window.

- A call is the first close at which a shown count (rank 5 or better) has a wave in progress with
  a window. A wave is one call: timeframe, pattern, direction and the points before it.
- A wave ended when a shown count of the same pattern and direction, with the same points before
  it, first names a next wave (or the finished pattern): its end is that count's point there, a
  confirmed pivot. Nothing is taken from the close that made the call onwards to make the window.
- No stored count names the end of a correction after a finished pattern, so it is read from the
  recorded bars, with the engine's own shares: once price took back 23.6% of the whole pattern
  (the shallowest correction target), the correction ended at its farthest point when 78.6% of
  it was recovered. A new extreme of the pattern before that: no correction, so not counted.
- A wave nobody named as ended within the data is left out, and the report says how many.

Beside the share inside the windows stands the share of the same waves that ended inside a window
of the same width that starts at the call's bar: a wide window must not look good by itself.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from swellchart.backtest.turns import check_range, load
from swellchart.domain import Direction, Pattern
from swellchart.waves.timing import TimeWindow, window_of

MIN_ENDED = 30
MIN_SHARE = 0.5
# Of the whole pattern: less against it is not yet its correction. Of the correction: recovering
# this much ends it.
CORRECTION_STARTED = 0.236
CORRECTION_RECOVERED = 0.786
CORRECTION = "correction"  # the report's row for windows after a finished pattern

_WEEK = timedelta(weeks=1)

Key = tuple[str, str, str, tuple[str, ...]]  # timeframe, pattern, direction, the points before


@dataclass(frozen=True, slots=True)
class Call:
    tf: str
    pattern: str  # or CORRECTION
    leader: bool  # made by the rank-1 count
    bar: datetime  # ts_open of the last bar at the call
    window: TimeWindow
    related: timedelta  # the duration the window is measured by
    ended: datetime | None  # ts_open of the bar the wave ended in; None: never named in the data


def _when(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _correction_end(bars: Sequence[Sequence[Any]], count: Mapping[str, Any]) -> datetime | None:
    """When the correction of a finished pattern ended, on the recorded bars (see the module)."""
    start_price = float(count["points"][0][1])
    end_ts, end_price = _when(count["points"][-1][0]), float(count["points"][-1][1])
    up = count["direction"] == Direction.UP.value
    sign = 1.0 if up else -1.0
    whole = sign * (end_price - start_price)
    stamps = [_when(b[0]) for b in bars]
    if not stamps or stamps[0] > end_ts or whole <= 0:
        return None  # the bars after the end are not all here
    far: float | None = None  # the correction's farthest price so far
    far_ts = end_ts
    for ts, bar in zip(stamps, bars, strict=True):
        if ts <= end_ts:
            continue
        _, _, high, low, _ = bar
        against, back = (low, high) if up else (high, low)
        if far is not None:
            depth = sign * (end_price - far)
            if (
                depth >= CORRECTION_STARTED * whole
                and sign * (back - far) >= CORRECTION_RECOVERED * depth
            ):
                return far_ts
        if sign * (back - end_price) > 0:
            return None  # a new extreme of the pattern: it was not over
        if far is None or sign * (far - against) > 0:
            far, far_ts = against, ts
    return None


def _made(count: Mapping[str, Any]) -> tuple[TimeWindow, timedelta, int, bool] | None:
    """The window of a recorded count, the duration it is measured by, how many of its points
    come before the wave, and whether that wave is a correction; None when it has none."""
    times = [_when(p[0]) for p in count["points"]]
    in_progress = bool(count["in_progress"])
    correction = count.get("correction")
    ab = None
    if correction is not None and correction["a"] is not None and correction["b"] is not None:
        ab = (_when(correction["a"][0]), _when(correction["b"][0]))
    window = window_of(
        Pattern(count["pattern"]),
        times,
        in_progress=in_progress,
        correcting=correction is not None,
        ab=ab,
    )
    if window is None:
        return None
    # The ratios' middle is 1, so the likely date is one related wave after the window's base.
    base = times[-2] if in_progress else ab[1] if ab is not None else times[-1]
    before = len(times) - 1 if in_progress else len(times)
    return window, window.likely - base, before, not in_progress


def calls_of(records: Sequence[Mapping[str, Any]]) -> list[Call]:
    """One call per wave, in time order, with when the wave ended."""
    closes = sorted(
        {(r["tf"], r["as_of"]): r for r in records}.values(), key=lambda r: _when(r["as_of"])
    )
    bars: dict[str, list[Sequence[Any]]] = {}
    for r in closes:
        mine = bars.setdefault(r["tf"], [])
        if not mine or mine[-1][0] != r["bar"][0]:
            mine.append(r["bar"])
    open_: dict[Key, tuple[Call, Mapping[str, Any]]] = {}
    done: dict[Key, Call] = {}
    for r in closes:
        tf = r["tf"]
        for count in r["counts"]:
            made = _made(count)
            if made is None:
                continue
            window, related, before, correcting = made
            times = tuple(p[0] for p in count["points"][:before])
            key = (tf, CORRECTION if correcting else count["pattern"], count["direction"], times)
            if key not in open_ and key not in done:
                call = Call(
                    tf,
                    key[1],
                    count["rank"] == 1,
                    _when(r["bar"][0]),
                    window,
                    related,
                    None,
                )
                open_[key] = (call, count)
        # What this close names as ended: every run of closed points of a shown count.
        for count in r["counts"]:
            points = count["points"][: -1 if count["in_progress"] else None]
            for n in range(2, len(points)):
                times = tuple(p[0] for p in points[:n])
                key = (tf, count["pattern"], count["direction"], times)
                found = open_.pop(key, None)
                if found is not None:
                    done[key] = _ended(found[0], _when(points[n][0]))
    for key, (call, count) in open_.items():
        ended = _correction_end(bars[call.tf], count) if call.pattern == CORRECTION else None
        done[key] = call if ended is None else _ended(call, ended)
    return sorted(done.values(), key=lambda c: (c.bar, c.tf, c.pattern, c.window.start))


def _ended(call: Call, ts: datetime) -> Call:
    return Call(call.tf, call.pattern, call.leader, call.bar, call.window, call.related, ts)


def figures(calls: Sequence[Call]) -> dict[str, Any]:
    ended = [c for c in calls if c.ended is not None]
    out: dict[str, Any] = {"windows": len(calls), "ended": len(ended)}
    if not ended:
        return out

    def share(inside: Callable[[Call, datetime], bool]) -> float:
        return sum(inside(c, c.ended) for c in ended if c.ended is not None) / len(ended)

    def width(c: Call) -> timedelta:
        return c.window.end - c.window.start

    return {
        **out,
        "inside": share(lambda c, at: c.window.start <= at <= c.window.end),
        "inside_from_call": share(lambda c, at: c.bar <= at <= c.bar + width(c)),
        "median_width_weeks": statistics.median(width(c) / _WEEK for c in ended),
        "median_width_of_related": statistics.median(width(c) / c.related for c in ended),
        # Ends the call could no longer foresee, and windows already over when first shown.
        "ended_before_call": share(lambda c, at: at < c.bar),
        "window_over_at_call": share(lambda c, _: c.window.end < c.bar),
    }


def build_report(folder: Path) -> dict[str, Any]:
    run = load(folder)
    for start, end in run.ranges:
        check_range(date.fromisoformat(start), date.fromisoformat(end))
    calls = calls_of(run.closes)
    total = figures(calls)
    enough = total["ended"] >= MIN_ENDED
    return {
        "engine_version": run.engine_version,
        "move_on_retrace": run.settings.get("waves", {}).get("move_on_retrace", 0.0),
        "total": total,
        "leader_only": figures([c for c in calls if c.leader]),
        "timeframes": {
            tf: figures([c for c in calls if c.tf == tf]) for tf in sorted({c.tf for c in calls})
        },
        "patterns": {
            p: figures([c for c in calls if c.pattern == p])
            for p in sorted({c.pattern for c in calls})
        },
        # None: too few waves ended to say.
        "passes": total["inside"] >= MIN_SHARE if enough else None,
    }


def report_text(report: Mapping[str, Any]) -> str:
    def row(name: str, f: Mapping[str, Any]) -> str:
        head = f"{name:<24} {f['ended']:>4} of {f['windows']:>4} ended"
        if not f["ended"]:
            return head
        return (
            f"{head}; inside {f['inside']:.0%}, from the call {f['inside_from_call']:.0%}; "
            f"width {f['median_width_weeks']:.1f} weeks, {f['median_width_of_related']:.0%} of "
            f"the related wave; ended before the call {f['ended_before_call']:.0%}, window over "
            f"at the call {f['window_over_at_call']:.0%}"
        )

    lines = [
        f"Time windows, engine {report['engine_version']}, "
        f"move_on_retrace {report['move_on_retrace']}.",
        row("total", report["total"]),
        row("rank-1 counts only", report["leader_only"]),
        *(row(k, v) for k, v in report["timeframes"].items()),
        *(row(k, v) for k, v in report["patterns"].items()),
    ]
    verdict = report["passes"]
    lines.append(
        f"No verdict: fewer than {MIN_ENDED} waves ended."
        if verdict is None
        else f"{'Passes' if verdict else 'Fails'}: at least {MIN_SHARE:.0%} must end inside."
    )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m swellchart.backtest.windows")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    try:
        report = build_report(args.folder)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.json is not None:
        args.json.write_text(json.dumps(report, indent=2))
    print(report_text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
