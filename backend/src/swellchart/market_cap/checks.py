"""The checks on samples before they are stored, and what they add up to. All pure.

A total outside 0.02 to 50 trillion USD, or shares that cannot be (a share not between 0 and
100 %, or more than 100 % together), are absurd and never stored.

**The main source** gives each sample with its time, many at once, so a sample is judged by what is
on both sides of it (`clean`, the same for the live job and the history loader):

- A single sample more than 10 % away from the last kept one and from the next one, while those two
  are within 10 % of each other, is left out.
- A run of up to six samples that are all more than 50 % away from both sides, while the sides are
  within 10 % of each other, is left out.
- At the newest end nothing comes after yet, so what could still turn out to be one of the two
  waits: the newest sample if it moved more than 10 %, and up to six that moved more than 50 %.
- With no kept sample before them, samples count from the first one that the next two agree with.

So a move that stays, or a fall of 15 % that is back ten minutes later, is kept. A real move that
lasts one sample only is lost, and a wrong value that lasts longer than the rules say is kept.

**The spare source** gives one number, stamped when read, so nothing is known of what comes next
(`judge`). A reading more than 10 % away from the last stored one, or a first reading with nothing
stored, is held. It is stored, with the held ones, once three readings in a row are each within
10 % of the one before. The same number read again confirms nothing, a reading back near the last
stored one drops what is held, and a held reading is forgotten after 30 minutes without another.

A source that stops changing is stored as it says; `standing` reports it.

**When read** (`faulty`), some stored samples are still left out of the line: the source has faults
that last longer than the rules above allow for. A sample is faulty when its total is more than 5 %
off the median of the samples within 1 h before and after it while Bitcoin's own part (total times
its share) and ether's are both within 2 % of their medians: the total moved and the two largest
coins stood still. Coins mostly fall together, the smaller ones harder, so in a real crash Bitcoin
or ether moves and the sample stays. Without ether's share a sample is never left out. Nothing is
deleted.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median
from typing import Literal

from swellchart.market_cap.model import Memory, Sample, SourceState

# The total was about 0.1 trillion at the end of 2018.
MIN_TOTAL_USD = 0.02e12
MAX_TOTAL_USD = 50e12
JUMP = 0.10
# A run of samples this far from both sides is left out, up to this many of them.
WILD = 0.50
SHORT_RUN = 6
# Readings that have to agree, the held one included.
AGREEING = 3
HELD_MAX_GAP = timedelta(minutes=30)
# When read: how far a total may be off the middle of its neighbours while Bitcoin and ether stand
# still (that far off their own middle at most), and how far around a sample the neighbours are.
FAULT = 0.05
STILL = 0.02
NEAR = timedelta(hours=1)
STUCK_AFTER = timedelta(hours=1)
# A source's newest sample may be ten minutes old; this is two readings more.
LATE_AFTER = timedelta(minutes=20)


def absurd(sample: Sample) -> str | None:
    """Why the numbers cannot be right, or None."""
    total = sample.total_usd
    shares = [s for s in (sample.btc_percent, sample.eth_percent) if s is not None]
    if not all(map(math.isfinite, (total, *shares))):
        return "not a number"
    if not MIN_TOTAL_USD <= total <= MAX_TOTAL_USD:
        return f"total of {total:.4g} USD"
    # Neither can be nothing: a zero is how a missing value tends to look.
    if not (all(0 < s < 100 for s in shares) and sum(shares) <= 100):
        return f"shares of {sample.btc_percent} % and {sample.eth_percent} %"
    return None


def far(sample: Sample, other: Sample, limit: float = JUMP) -> bool:
    return abs(sample.total_usd - other.total_usd) > limit * other.total_usd


@dataclass(frozen=True, slots=True)
class Cleaned:
    kept: list[Sample]
    left_out: list[Sample]
    waiting: list[Sample]  # the newest ones, not to be judged yet


def clean(samples: Sequence[Sample], before: Sample | None) -> Cleaned:
    """The main source's samples, oldest first and none absurd. `before` is the newest kept sample
    older than all of them."""
    kept: list[Sample] = []
    left_out: list[Sample] = []
    i, last = 0, before
    if last is None:
        anchor = next(
            (
                a
                for a in range(len(samples) - AGREEING + 1)
                if not any(far(s, samples[a]) for s in samples[a + 1 : a + AGREEING])
            ),
            None,
        )
        if anchor is None:
            return Cleaned([], [], list(samples))
        left_out, last = list(samples[:anchor]), samples[anchor]
        kept, i = [last], anchor + 1
    while i < len(samples):
        end = _leftover(samples, i, last)
        if end > i:
            left_out += samples[i:end]
            i = end
            continue
        rest = samples[i:]
        if (len(rest) == 1 and far(rest[0], last)) or (
            len(rest) <= SHORT_RUN and all(far(s, last, WILD) for s in rest)
        ):
            return Cleaned(kept, left_out, list(rest))
        last = samples[i]
        kept.append(last)
        i += 1
    return Cleaned(kept, left_out, [])


def _leftover(samples: Sequence[Sample], i: int, last: Sample) -> int:
    """The index after a run from `i` that is to be left out; `i` when there is none."""
    for j in range(i + 1, min(i + SHORT_RUN + 1, len(samples))):
        after = samples[j]
        if far(after, last):
            continue
        limit = JUMP if j - i == 1 else WILD
        if all(far(s, last, limit) and far(s, after, limit) for s in samples[i:j]):
            return j
    return i


def faulty(samples: Sequence[Sample]) -> list[datetime]:
    """The times of the samples to leave out of the line. `samples`: oldest first. A sample is
    judged by those within `NEAR` of it, so at the newest end by what is before it."""
    times = [s.ts for s in samples]
    totals = [s.total_usd for s in samples]
    out: list[datetime] = []
    for sample in samples:
        if sample.btc_percent is None or sample.eth_percent is None:
            continue
        low = bisect_left(times, sample.ts - NEAR)
        high = bisect_right(times, sample.ts + NEAR)
        if abs(sample.total_usd / median(totals[low:high]) - 1) <= FAULT:
            continue
        window = samples[low:high]
        bitcoin = [s.total_usd * s.btc_percent for s in window if s.btc_percent is not None]
        ether = [s.total_usd * s.eth_percent for s in window if s.eth_percent is not None]
        if (
            abs(sample.total_usd * sample.btc_percent / median(bitcoin) - 1) <= STILL
            and abs(sample.total_usd * sample.eth_percent / median(ether) - 1) <= STILL
        ):
            out.append(sample.ts)
    return out


@dataclass(frozen=True, slots=True)
class Verdict:
    store: tuple[Sample, ...]  # oldest first
    memory: Memory


def judge(last: Sample | None, memory: Memory, new: Sample) -> Verdict:
    """What to do with a reading of the spare source that is not absurd. `last` is the newest
    stored sample."""
    repeated = memory.seen_total == new.total_usd and memory.changed_at is not None
    changed_at = memory.changed_at if repeated and memory.changed_at else new.ts
    held = memory.held
    if held and new.ts - held[-1].ts > HELD_MAX_GAP:
        held = ()

    store: tuple[Sample, ...] = ()
    if last is not None and not far(new, last):
        held, store = (), (new,)
    elif not held or far(new, held[-1]):
        held = (new,)
    elif not repeated:
        held = (*held, new)
        if len(held) >= AGREEING:
            store, held = held, ()
    return Verdict(store, Memory(held, new.total_usd, changed_at))


def follow(samples: Sequence[Sample], memory: Memory) -> tuple[float | None, datetime | None]:
    """The newest total of the main source and since when it has been that number, given what was
    known before these samples (oldest first)."""
    seen, since = memory.seen_total, memory.changed_at
    for sample in samples:
        if sample.total_usd != seen or since is None:
            seen, since = sample.total_usd, sample.ts
        else:
            since = min(since, sample.ts)
    return seen, since


State = Literal["ok", "newest_left_out", "waiting", "not_updating", "off", "unavailable"]
Reason = Literal[
    "refused", "unreachable", "changed", "absurd", "unchanged", "held", "behind", "silent"
]


@dataclass(frozen=True, slots=True)
class Standing:
    state: State
    reason: Reason | None = None
    since: datetime | None = None  # no value of the source newer than this is shown


def standing(source: SourceState | None, last_ts: datetime | None, now: datetime) -> Standing:
    """Whether the line is up to date. One failed try is not yet a source that stopped."""
    if source is None:
        return Standing("waiting")
    if now - source.tried_at > LATE_AFTER:  # the worker is not asking
        return Standing("not_updating", "silent", last_ts)
    # By the samples' own times: a source that gives nothing new is behind, not unchanged.
    changed_at = source.memory.changed_at
    if last_ts and changed_at and last_ts - changed_at > STUCK_AFTER:
        return Standing("not_updating", "unchanged", changed_at)
    if last_ts is not None and now - last_ts <= LATE_AFTER:
        return Standing("ok")
    if source.error is not None:
        return Standing("not_updating", source.error.value, last_ts)
    if last_ts is None:
        return Standing("waiting")
    # It answers: with a move that waits, or with nothing new.
    return Standing("not_updating", "held" if source.memory.held else "behind", last_ts)
