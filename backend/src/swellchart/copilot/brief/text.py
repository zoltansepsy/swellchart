"""The brief as one Telegram message (HTML with <b> only, everything dynamic escaped). Pure."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from swellchart.alerts.messages import Text, format_price, instrument_name, stamp
from swellchart.alerts.sources import PlanBrief
from swellchart.contract import NO_LEVEL, has_level
from swellchart.copilot.brief.facts import (
    ChangeFact,
    CountFact,
    CountFacts,
    CountRef,
    GapFills,
    Section,
    conflict_words,
    count_words,
)
from swellchart.data.frame import Instrument
from swellchart.domain import GapKind, Side
from swellchart.news.model import Marked
from swellchart.news.text import brief_line
from swellchart.releases.model import NAMES, BriefReleases

MAX_BRIEF_CHARS = 3_800  # Telegram allows 4,096; other alerts may join the message
PLANS_SHOWN = GAPS_SHOWN = 5


@dataclass(frozen=True, slots=True)
class BriefView:
    now: datetime
    due: datetime  # when this brief was due: the day in its title
    tz: ZoneInfo
    sections: tuple[Section, ...]
    unavailable: tuple[str, ...]  # names of markets whose section failed
    gaps: tuple[GapFills, ...]
    plans: tuple[tuple[Instrument, PlanBrief], ...]
    # Instrument id -> how late its data is ("about 8 h"), for the markets that are.
    late: Mapping[int, str] = field(default_factory=dict)
    releases: BriefReleases = field(default_factory=BriefReleases)  # the next 24 hours (#113)
    news: tuple[Marked, ...] = ()  # headlines since the last brief (#114)


def _day(at: datetime, tz: ZoneInfo) -> str:
    local = at.astimezone(tz)
    return f"{local.day} {local:%b}"


def _capital(c: CountRef) -> str:
    words = count_words(c)
    return words[:1].upper() + words[1:]


def _level(c: CountFact, tick: float) -> str:
    if not has_level(c.invalidation):
        return f"invalidation: {NO_LEVEL}"
    word = "superseded" if c.invalidation_outcome == "superseded" else "invalid"
    return f"{word} {c.invalidation_side} {format_price(c.invalidation, tick)}"


def _count_line(c: CountFact, tick: float) -> str:
    return f"{c.timeframe.value} · {_capital(c)} · {c.relative_confidence:.0%} · {_level(c, tick)}"


def _change_line(c: ChangeFact, now: CountFact | None) -> str:
    tf, before = c.timeframe.value, c.before
    if c.kind == "moved" and now is not None and before is not None:
        return f"{tf}: now {now.position}, was {before.position}"
    if c.kind == "new_top" and before is not None:
        fate = f"now #{c.before_rank}" if c.before_rank is not None else c.before_ended
        suffix = f" ({fate})" if fate else ""
        return f"{tf}: new top count. Before: {_capital(before)}{suffix}"
    if c.kind == "gone" and before is not None:
        return f"{tf}: no count now. Before: {_capital(before)}"
    return f"{tf}: first count, none a day earlier"


def _changes(f: CountFacts, tz: ZoneInfo, now: datetime) -> list[str]:
    if not f.compared:
        return ["No counts were stored a day earlier."]
    current = {c.timeframe: c for c in f.counts}
    lines = [_change_line(c, current.get(c.timeframe)) for c in f.changes if c.kind != "same"]
    same = [c.timeframe.value for c in f.changes if c.kind == "same"]
    if same:
        lines.append("No change: " + ", ".join(same))
    return [f"Since {stamp(f.compared_with, tz, now)}:", *lines] if lines else []


def _section(s: Section, v: BriefView, *, opening: bool, changes: bool) -> list[str]:
    f = s.facts
    head = f.name
    if f.price is not None:
        head = f"{head} · {format_price(f.price, f.tick_size)}"
    lines: list[str] = []
    if opening and s.lead.text:
        lines.append(f"In short: {s.lead.text}")
    if late := v.late.get(f.instrument_id):
        lines.append(f"The data arrives {late} late")
    if s.behind:
        lines.append("Not up to date yet: " + ", ".join(t.value for t in s.behind))
    if s.stale:
        lines.append("The data feed is stale")
    if f.counts:
        lines.append("Top counts, with relative likelihood:")
        lines += [_count_line(c, f.tick_size) for c in f.counts]
    if f.without_count:
        lines.append("No count: " + ", ".join(t.value for t in f.without_count))
    if changes:
        lines += _changes(f, v.tz, v.now)
    for c in f.conflicts:
        words = conflict_words(c)
        lines.append(f"{words[:1].upper()}{words[1:]}.")
    return [f"<b>{escape(head)}</b>", *(escape(line) for line in lines)]


def _capped(lines: Sequence[str], shown: int) -> list[str]:
    more = len(lines) - shown
    return [*lines[:shown], f"and {more} more"] if more > 0 else list(lines)


def _gaps(v: BriefView) -> list[str]:
    if not v.gaps:
        return []
    fills = sorted(
        ((g, market) for market in v.gaps for g in market.gaps),
        key=lambda x: (x[0].filled_at or v.now, x[0].id),
        reverse=True,
    )
    lines = []
    for g, market in fills:
        kind = "session gap" if g.kind is GapKind.CME_SESSION else "maintenance gap"
        direction = f" {g.direction.value}" if g.direction is not None else ""
        filled = stamp(g.filled_at, v.tz, v.now) if g.filled_at is not None else ""
        price = format_price(g.fill_target, market.instrument.tick_size)
        lines.append(
            f"{instrument_name(market.instrument)}: {kind}{direction} of "
            f"{_day(g.formed_at, v.tz)}, filled {filled} at {price}"
        )
    lines = _capped(lines, GAPS_SHOWN) if lines else ["None filled."]
    lines += [f"{instrument_name(m.instrument)}: the data feed is stale" for m in v.gaps if m.stale]
    lines += [
        f"{instrument_name(m.instrument)}: the data arrives {late} late, so later fills are not "
        "in yet"
        for m in v.gaps
        if (late := v.late.get(m.instrument.id))
    ]
    return ["<b>CME gaps filled</b>", *(escape(line) for line in lines)]


def _plans(v: BriefView) -> list[str]:
    lines = []
    for market, p in v.plans:
        tick = market.tick_size
        side = "Long" if p.side is Side.LONG else "Short"
        levels = f"entry {format_price(p.entry, tick)}, stop {format_price(p.stop, tick)}"
        if p.target is not None:
            levels += f", T1 {format_price(p.target, tick)}"
        lines.append(f"{instrument_name(market)} · {p.timeframe.value} · {side}: {levels}")
    lines = _capped(lines, PLANS_SHOWN) if lines else ["No armed plans."]
    return ["<b>Your armed plans</b>", *(escape(line) for line in lines)]


def _releases(v: BriefView) -> list[str]:
    lines = [f"{stamp(r.ts, v.tz, v.now)} · {NAMES[r.event]}" for r in v.releases.coming]
    lines += [
        f"No coming {NAMES[e]} date is stored: the calendar may be out of date."
        for e in v.releases.missing
    ]
    if not lines:
        return []
    return ["<b>US releases in the next 24 hours</b>", *(escape(line) for line in lines)]


def _news(v: BriefView) -> list[str]:
    if not v.news:
        return []
    return ["<b>In the news</b>", *(escape(brief_line(m, v.now, v.tz)) for m in v.news)]


def _body(
    v: BriefView, title: str, *, opening: bool, changes: bool, shown: int, news: bool = True
) -> str:
    blocks = [[f"<b>{escape(title)}</b>"]]
    blocks += [_section(s, v, opening=opening, changes=changes) for s in v.sections[:shown]]
    notes = [escape(f"{name}: not available right now") for name in v.unavailable]
    if dropped := v.sections[shown:]:
        notes.append(escape("More in the app: " + ", ".join(s.facts.name for s in dropped)))
    blocks += [notes, _releases(v), _news(v) if news else [], _gaps(v), _plans(v)]
    footer = []
    if any(s.facts.counts for s in v.sections[:shown]):
        footer.append("Relative likelihood only ranks the counts against each other.")
    if opening and any(s.lead.text for s in v.sections[:shown]):
        footer.append('"In short" is written by AI from the lines below it.')
    blocks.append([escape(" ".join(footer), quote=False)] if footer else [])
    return "\n\n".join("\n".join(block) for block in blocks if block)


def render_brief(v: BriefView) -> Text:
    """Too long: without openings, then without the changes, then without the news, then with fewer
    markets. Plans and gaps are capped, so they always fit, and HTML is never cut."""
    title = f"Daily brief · {_day(v.due, v.tz)}"
    body = _body(v, title, opening=True, changes=True, shown=len(v.sections))
    if len(body) > MAX_BRIEF_CHARS:
        body = _body(v, title, opening=False, changes=True, shown=len(v.sections))
    shown = len(v.sections)
    if len(body) > MAX_BRIEF_CHARS:
        body = _body(v, title, opening=False, changes=False, shown=shown)
    while len(body) > MAX_BRIEF_CHARS:
        body = _body(v, title, opening=False, changes=False, shown=shown, news=False)
        if shown == 0:
            break
        if len(body) > MAX_BRIEF_CHARS:
            shown -= 1
    return Text(title, body)
