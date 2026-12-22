"""What a brief says about one instrument as of one bar close: the stored facts, the model's
opening, and the words about them that the model is given."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from swellchart.data.frame import Instrument
from swellchart.domain import BriefLeadStatus, Direction, Pattern, Timeframe
from swellchart.gaps.read_store import GapRow


class _Fact(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CountRef(_Fact):
    scenario_id: str
    pattern: Pattern
    direction: Direction
    position: str  # in the count's degree notation


class CountFact(CountRef):
    """A timeframe's top count."""

    timeframe: Timeframe
    next_move: Direction
    relative_confidence: float  # a fraction
    invalidation: float
    invalidation_side: Literal["below", "above"]
    invalidation_outcome: Literal["invalidated", "superseded"]


ChangeKind = Literal["same", "moved", "new_top", "first", "gone"]


class ChangeFact(_Fact):
    """A timeframe's top count against the one a day earlier."""

    timeframe: Timeframe
    kind: ChangeKind
    before: CountRef | None = None
    before_rank: int | None = None  # its rank now, when it is still listed
    before_ended: Literal["invalidated", "superseded", "completed"] | None = None


class ConflictFact(_Fact):
    higher: Timeframe
    lower: Timeframe
    higher_move: Direction
    lower_move: Direction


class CountFacts(_Fact):
    instrument_id: int
    instrument: str  # key
    name: str
    tick_size: float
    bar_close: datetime
    compared_with: datetime
    price: float | None
    counts: tuple[CountFact, ...]  # highest timeframe first
    without_count: tuple[Timeframe, ...]
    compared: bool  # False: nothing was stored a day earlier
    changes: tuple[ChangeFact, ...]
    conflicts: tuple[ConflictFact, ...]


@dataclass(frozen=True, slots=True)
class Lead:
    status: BriefLeadStatus
    text: str | None = None
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0


class LeadWriter(Protocol):
    def write(self, facts: CountFacts, now: datetime) -> Lead: ...


@dataclass(frozen=True, slots=True)
class Section:
    facts: CountFacts
    lead: Lead
    behind: tuple[Timeframe, ...] = ()  # timeframes not analysed up to the bar close yet
    stale: bool = False

    @property
    def complete(self) -> bool:
        return not self.behind and not self.stale


@dataclass(frozen=True, slots=True)
class GapFills:
    """One CME market's gaps filled lately."""

    instrument: Instrument
    gaps: tuple[GapRow, ...]  # newest fill first
    stale: bool


def count_words(c: CountRef) -> str:
    """ "impulse up, wave (3) in progress"."""
    return f"{c.pattern.value.replace('_', ' ')} {c.direction.value}, {c.position}"


def _change_line(c: ChangeFact, now: CountFact | None) -> str:
    tf, before = c.timeframe.value, c.before
    if c.kind == "moved" and now is not None and before is not None:
        return f"- {tf}: same count, now {now.position}, was {before.position}"
    if c.kind == "new_top" and before is not None:
        line = f"- {tf}: new top count; the one before was {count_words(before)}"
        if c.before_rank is not None:
            return f"{line}, now ranked lower"
        return f"{line}, since {c.before_ended}" if c.before_ended else line
    if c.kind == "gone" and before is not None:
        return f"- {tf}: no count now; a day ago it was {count_words(before)}"
    return f"- {tf}: first count, none a day ago"


def facts_text(facts: CountFacts) -> str:
    """The facts in words only: no price, percentage or ratio, so none can be quoted."""
    lines = [f"Instrument: {facts.name}", "Top count per timeframe, highest first:"]
    for c in facts.counts:
        lines.append(
            f"- {c.timeframe.value}: {count_words(c).replace(', ', '; ')}; "
            f"next move {c.next_move.value}"
        )
    if facts.without_count:
        lines.append("No count: " + ", ".join(t.value for t in facts.without_count))
    lines.append("Since a day ago:")
    if not facts.compared:
        lines.append("- nothing was stored a day ago")
    else:
        current = {c.timeframe: c for c in facts.counts}
        lines += [_change_line(c, current.get(c.timeframe)) for c in facts.changes
                  if c.kind != "same"]  # fmt: skip
        same = [c.timeframe.value for c in facts.changes if c.kind == "same"]
        if same:
            lines.append("- no change: " + ", ".join(same))
    if facts.conflicts:
        lines.append("Timeframes that disagree:")
        lines += [
            f"- {c.higher.value} implies {c.higher_move.value}, "
            f"{c.lower.value} implies {c.lower_move.value}"
            for c in facts.conflicts
        ]
    return "\n".join(lines)
