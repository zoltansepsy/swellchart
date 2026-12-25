"""Whether waves ended inside the time windows their counts gave them (#104), from the files a
`turns replay` wrote. Reads nothing else and writes only the report asked for.

    python -m swellchart.backtest.windows turns104/B [--json FILE]

A window is worked out again from the points of each recorded count, by the code the live step
uses, so a replay made with time windows off serves. The rule, fixed before any result: of the
waves that ended during the replay (at least 30), at least half ended inside their window.

- A call is the first close at which a shown count (rank 5 or better) has a wave in progress with
  a window; the window is the one shown then. A correction's window can change later, as its
  waves A and B are read again: only the first is judged.
- A wave votes once: timeframe and the start of the wave in progress (for a correction, the
  pattern's end). The window, and so the comparison, is that of the first count that called it,
  the best rank on a tie; counts that differ only in earlier points are the same wave. So the wave
  has ended once any of its counts (same direction) is told so, and is still in progress as long
  as any of them shows it. The figures by count are printed beside.
- A wave ended when a shown count of the same pattern and direction, with the same points before
  it, first names a next wave (or the finished pattern): its end is that count's point there, a
  confirmed pivot. Nothing is taken from the close that made the call onwards to make the window.
  The report says how many ends a later close named differently.
- No stored count names the end of a correction after a finished pattern, so it is read from the
  recorded bars, with the engine's own shares: once price took back 23.6% of the whole pattern
  (the shallowest correction target), the correction ended at its farthest point when 78.6% of
  it was recovered. A new extreme of the pattern before that: no correction, so not counted. The
  shares are measured on the log scale where both degrees of the timeframe use it (1w by
  default), else on plain prices: the files do not say which degree a count was.
- A wave nobody named as ended is left out of the rule. Those still shown in progress after their
  window had ended are counted as certain misses, and the share with them is printed too.

Beside the share inside the windows stands the share of the same waves that ended inside a window
of the same width that starts at the call's bar: a wide window must not look good by itself. Both
are given for all ended waves, for the fair calls (the window not yet over, the wave ending after
the call's bar) and for the calls made before the window opened.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from swellchart.backtest.turns import check_range, load
from swellchart.domain import Direction, Pattern, Timeframe
from swellchart.settings import PriceScale, WaveSettings
from swellchart.swings.levels import TIMEFRAME_DEGREES
from swellchart.waves.measure import to_scale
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


@dataclass(slots=True)
class Call:
    """One count's first window for a wave, and what became of the wave."""

    tf: str
    pattern: str  # or CORRECTION
    direction: str
    rank: int
    start: datetime  # of the wave in progress: what makes it one wave
    bar: datetime  # ts_open of the last bar at the call
    window: TimeWindow
    related: timedelta  # the duration the window is measured by
    ended: datetime | None = None  # ts_open of the bar it ended in; None: never named
    named_at: datetime | None = None  # the close that first named that end
    renamed_at: datetime | None = None  # the latest close that named an end
    last_ended: datetime | None = None  # the end as the latest close naming one has it
    shown_until: datetime | None = None  # the last bar the count still showed it in progress
    far: datetime | None = None  # the wave's farthest point as of then

    @property
    def missed(self) -> bool:
        """Never named as ended, yet still in progress after its window."""
        return (
            self.ended is None
            and self.shown_until is not None
            and self.shown_until > self.window.end
        )


def _when(text: str) -> datetime:
    return datetime.fromisoformat(text)


def scale_of(tf: str, price_scale: Mapping[str, PriceScale]) -> PriceScale:
    """The scale of a timeframe's counts: log when both of its degrees use it, else linear."""
    degrees = TIMEFRAME_DEGREES[Timeframe(tf)]
    return "log" if all(price_scale[d.value] == "log" for d in degrees) else "linear"


def _correction_end(
    bars: Sequence[Sequence[Any]], count: Mapping[str, Any], scale: PriceScale
) -> datetime | None:
    """When the correction of a finished pattern ended, on the recorded bars (see the module)."""
    start_price = to_scale(float(count["points"][0][1]), scale)
    end_ts = _when(count["points"][-1][0])
    end_price = to_scale(float(count["points"][-1][1]), scale)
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
        high, low = to_scale(high, scale), to_scale(low, scale)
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


def calls_of(
    records: Sequence[Mapping[str, Any]], price_scale: Mapping[str, PriceScale] | None = None
) -> list[Call]:
    """Every count's first window for a wave, in time and rank order, with what became of it."""
    scales = {**_default_scales(), **(price_scale or {})}
    closes = sorted(
        {(r["tf"], r["as_of"]): r for r in records}.values(), key=lambda r: _when(r["as_of"])
    )
    bars: dict[str, list[Sequence[Any]]] = {}
    for r in closes:
        mine = bars.setdefault(r["tf"], [])
        if not mine or mine[-1][0] != r["bar"][0]:
            mine.append(r["bar"])
    calls: dict[Key, Call] = {}
    shown: dict[Key, Mapping[str, Any]] = {}  # the count as at its call
    for r in closes:
        tf, bar = r["tf"], _when(r["bar"][0])
        counts = sorted(r["counts"], key=lambda c: c["rank"])
        for count in counts:
            made = _made(count)
            if made is None:
                continue
            window, related, before, correcting = made
            times = tuple(p[0] for p in count["points"][:before])
            key = (tf, CORRECTION if correcting else count["pattern"], count["direction"], times)
            if key not in calls:
                start = _when(times[-1])
                calls[key] = Call(tf, key[1], key[2], count["rank"], start, bar, window, related)
                shown[key] = count
            far = count["correction"]["extreme"] if correcting else count["points"][-1]
            calls[key].shown_until, calls[key].far = bar, _when(far[0])
        # What this close names as ended: every run of closed points of a shown count.
        named: dict[Key, datetime] = {}
        for count in counts:
            points = count["points"][: -1 if count["in_progress"] else None]
            for n in range(2, len(points)):
                times = tuple(p[0] for p in points[:n])
                key = (tf, count["pattern"], count["direction"], times)
                named.setdefault(key, _when(points[n][0]))  # the best-ranked naming
        for key, end in named.items():
            if (call := calls.get(key)) is not None:
                as_of = _when(r["as_of"])
                call.ended = call.ended or end
                call.named_at = call.named_at or as_of
                call.last_ended, call.renamed_at = end, as_of
    for key, call in calls.items():
        if call.pattern == CORRECTION:
            scale = scale_of(call.tf, scales)
            call.ended = call.last_ended = _correction_end(bars[call.tf], shown[key], scale)
    return sorted(calls.values(), key=lambda c: (c.bar, c.tf, c.rank))


def _default_scales() -> dict[str, PriceScale]:
    return {d.value: s for d, s in WaveSettings().price_scale.items()}


def waves_of(calls: Sequence[Call]) -> list[Call]:
    """One per wave (timeframe, start of the wave in progress): the first call, the best rank on a
    tie, with what became of the wave according to every count that called it. A correction's end
    is the one read from the first call's own points."""
    grouped: dict[tuple[str, datetime], list[Call]] = {}
    for call in sorted(calls, key=lambda c: (c.bar, c.rank)):
        grouped.setdefault((call.tf, call.start), []).append(call)
    out: list[Call] = []
    for first, *rest in grouped.values():
        correcting = first.pattern == CORRECTION
        same = [first] + [
            c
            for c in rest
            if c.direction == first.direction and (c.pattern == CORRECTION) is correcting
        ]
        wave = replace(first)
        latest = max(same, key=lambda c: c.shown_until or c.bar)
        wave.shown_until, wave.far = latest.shown_until, latest.far
        named = [c for c in same if c.named_at is not None]
        if named and not correcting:
            wave.ended = min(named, key=lambda c: c.named_at or c.bar).ended
            wave.last_ended = max(named, key=lambda c: c.renamed_at or c.bar).last_ended
        out.append(wave)
    return out


def _share(flags: Sequence[bool]) -> float | None:
    return sum(flags) / len(flags) if flags else None


def _width(c: Call) -> timedelta:
    return c.window.end - c.window.start


def _inside(c: Call, at: datetime) -> bool:
    return c.window.start <= at <= c.window.end


def _group(ended: Sequence[tuple[Call, datetime]]) -> dict[str, Any]:
    """The window and the window of the same width from the call, on the same waves."""
    return {
        "n": len(ended),
        "inside": _share([_inside(c, at) for c, at in ended]),
        "inside_from_call": _share([c.bar <= at <= c.bar + _width(c) for c, at in ended]),
    }


def figures(calls: Sequence[Call], waves: Sequence[Call] | None = None) -> dict[str, Any]:
    """The figures of `waves` (by default those of `calls`), with the counts of `calls` beside."""
    votes = waves_of(calls) if waves is None else waves
    ended = [(c, c.ended) for c in votes if c.ended is not None]
    missed = [c for c in votes if c.missed]
    hits = sum(_inside(c, at) for c, at in ended)
    return {
        "windows": len(votes),
        "ended": len(ended),
        "count_windows": len(calls),
        "count_ended": sum(c.ended is not None for c in calls),
        "groups": {
            "all": _group(ended),
            "fair": _group([(c, at) for c, at in ended if c.window.end >= c.bar and at > c.bar]),
            "before_open": _group([(c, at) for c, at in ended if c.bar < c.window.start]),
        },
        "certain_misses": len(missed),
        # Of those, the ones whose farthest point was already past the window: no later naming
        # can put their end inside it.
        "misses_far_past": sum(c.far is not None and c.far > c.window.end for c in missed),
        "inside_with_misses": hits / (len(ended) + len(missed)) if ended or missed else None,
        "revised_ends": sum(c.last_ended != c.ended for c, _ in ended),
        "inside_by_last_end": _share(
            [_inside(c, c.last_ended) for c, _ in ended if c.last_ended is not None]
        ),
        "median_width_weeks": (
            statistics.median(_width(c) / _WEEK for c, _ in ended) if ended else None
        ),
        "median_width_of_related": (
            statistics.median(_width(c) / c.related for c, _ in ended) if ended else None
        ),
        # Ends the call could no longer foresee, and windows already over when first shown.
        "ended_before_call": _share([at < c.bar for c, at in ended]),
        "window_over_at_call": _share([c.window.end < c.bar for c, _ in ended]),
    }


def _check_years(ranges: set[tuple[str, str]]) -> None:
    years = {date.fromisoformat(start).year for start, _ in ranges}
    missing = sorted(set(range(min(years), max(years) + 1)) - years)
    if missing:
        raise ValueError(f"no replay of {', '.join(map(str, missing))} between the others")


def build_report(folder: Path) -> dict[str, Any]:
    run = load(folder)
    for start, end in run.ranges:
        check_range(date.fromisoformat(start), date.fromisoformat(end))
    _check_years(run.ranges)
    settings = run.settings.get("waves", {})
    calls = calls_of(run.closes, settings.get("price_scale"))
    waves = waves_of(calls)

    def row(keep: Callable[[Call], bool]) -> dict[str, Any]:
        """A wave belongs to the row of its first call, so the rows add up to the total."""
        return figures([c for c in calls if keep(c)], [w for w in waves if keep(w)])

    def rows(of: Callable[[Call], str]) -> dict[str, Any]:
        by_name: dict[str, Any] = {}
        for name in sorted({of(c) for c in calls}):
            mine = [c for c in calls if of(c) == name]
            by_name[name] = figures(mine, [w for w in waves if of(w) == name])
        return by_name

    total = figures(calls)
    enough = total["ended"] >= MIN_ENDED
    return {
        "engine_version": run.engine_version,
        "move_on_retrace": settings.get("move_on_retrace", 0.0),
        "total": total,
        "leader_only": row(lambda c: c.rank == 1),
        "timeframes": rows(lambda c: c.tf),
        "patterns": rows(lambda c: c.pattern),
        # None: too few waves ended to say.
        "passes": total["groups"]["all"]["inside"] >= MIN_SHARE if enough else None,
    }


def _percent(value: float | None) -> str:
    return "-" if value is None else f"{value:.0%}"


def _rows(name: str, f: Mapping[str, Any]) -> list[str]:
    lines = [
        f"{name}: {f['ended']} of {f['windows']} waves ended "
        f"(by count: {f['count_ended']} of {f['count_windows']})"
    ]
    for label, key in (
        ("all", "all"),
        ("fair calls", "fair"),
        ("before the window opened", "before_open"),
    ):
        g = f["groups"][key]
        lines.append(
            f"  {label:<25} n {g['n']:>4}: inside {_percent(g['inside'])}, "
            f"same width from the call {_percent(g['inside_from_call'])}"
        )
    lines.append(
        f"  certain misses {f['certain_misses']} ({f['misses_far_past']} with the far point "
        f"past the window): {_percent(f['inside_with_misses'])} inside with them counted"
    )
    lines.append(
        f"  ends revised later {f['revised_ends']}: {_percent(f['inside_by_last_end'])} inside "
        "by the last named end"
    )
    if f["ended"]:
        lines.append(
            f"  width {f['median_width_weeks']:.1f} weeks, "
            f"{_percent(f['median_width_of_related'])} of the related wave; ended before the call "
            f"{_percent(f['ended_before_call'])}, window over at the call "
            f"{_percent(f['window_over_at_call'])}"
        )
    return lines


def report_text(report: Mapping[str, Any]) -> str:
    lines = [
        f"Time windows, engine {report['engine_version']}, "
        f"move_on_retrace {report['move_on_retrace']}.",
        *_rows("total", report["total"]),
        *_rows("first called by rank 1", report["leader_only"]),
    ]
    for group in (report["timeframes"], report["patterns"]):
        for name, f in group.items():
            lines += _rows(name, f)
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
