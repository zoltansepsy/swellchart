"""The checks on a reading before it is stored, and what the readings add up to. All pure.

- A total outside 0.02 to 50 trillion USD, or shares that cannot be (not between 0 and 100 %,
  or more than 100 % together), are absurd and never stored.
- A total more than 10 % away from the last stored one is held. It is stored, with the held ones,
  when the next two readings agree with it (within 10 % of it). A reading back near the last
  stored one drops it. The same number read again is not a second opinion and confirms nothing.
- A pause changes nothing in this: after hours without samples a move of 10 % is normal, and if it
  is real the next two readings confirm it, ten minutes late and with nothing lost. So a wrong
  number right after a pause is held like any other. A held reading is forgotten after 30 minutes
  without another one.
- A total that has not changed for over an hour is not stored again: the source is not updating,
  and a flat line would claim otherwise.

The live readings are judged as above, one after the other: nothing is known of what comes next.
History (`without_spikes`) has both neighbours, so it needs no waiting: a sample more than 10 % away
from both, while they agree, is left out. A real move that stays is kept from its first sample.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from swellchart.market_cap.model import Memory, Sample, SourceState

# The total was about 0.1 trillion at the end of 2018.
MIN_TOTAL_USD = 0.02e12
MAX_TOTAL_USD = 50e12
JUMP = 0.10
# Readings that have to agree, the held one included.
AGREEING = 3
HELD_MAX_GAP = timedelta(minutes=30)
STUCK_AFTER = timedelta(hours=1)
# A source's newest sample may be ten minutes old; this is two readings more.
LATE_AFTER = timedelta(minutes=20)


def absurd(sample: Sample) -> str | None:
    """Why the numbers cannot be right, or None."""
    total, btc, eth = sample.total_usd, sample.btc_percent, sample.eth_percent
    if not all(map(math.isfinite, (total, btc, 0 if eth is None else eth))):
        return "not a number"
    if not MIN_TOTAL_USD <= total <= MAX_TOTAL_USD:
        return f"total of {total:.4g} USD"
    # Neither can be nothing: a zero is how a missing value tends to look.
    if not (0 < btc < 100 and (eth is None or (0 < eth < 100 and btc + eth <= 100))):
        return f"shares of {btc} % and {eth} %"
    return None


def jumped(total: float, since: float) -> bool:
    return abs(total - since) > JUMP * since


@dataclass(frozen=True, slots=True)
class Verdict:
    store: tuple[Sample, ...]  # oldest first
    memory: Memory


def judge(last: Sample | None, memory: Memory, new: Sample) -> Verdict:
    """What to do with a reading that is not absurd. `last` is the newest stored sample."""
    repeated = memory.seen_total == new.total_usd and memory.changed_at is not None
    changed_at = memory.changed_at if repeated and memory.changed_at else new.ts
    held = memory.held
    if held and new.ts - held[-1].ts > HELD_MAX_GAP:
        held = ()

    store: tuple[Sample, ...] = ()
    if last is None or not jumped(new.total_usd, last.total_usd):
        held = ()
        if new.ts - changed_at <= STUCK_AFTER:
            store = (new,)
    elif not held or jumped(new.total_usd, held[0].total_usd):
        held = (new,)
    elif not repeated:
        held = (*held, new)
        if len(held) >= AGREEING:
            store, held = held, ()
    return Verdict(store, Memory(held, new.total_usd, changed_at))


def judge_run(
    before: Sample | None,
    memory: Memory,
    samples: Sequence[Sample],
    stored: Mapping[datetime, Sample],
) -> Verdict:
    """`judge` over an answer with many samples, oldest first. `before` is the newest stored sample
    older than all of them, `stored` those already kept, `memory` what the last run left. A held
    jump is not taken over: the answer holds the samples again."""
    last = before
    current = Memory()
    if before is not None:
        known = memory.seen_total == before.total_usd and memory.changed_at is not None
        current = Memory((), before.total_usd, memory.changed_at if known else before.ts)
    store: list[Sample] = []
    for sample in samples:
        kept = stored.get(sample.ts)
        if kept is not None:
            last = kept
            same = current.seen_total == kept.total_usd
            current = Memory((), kept.total_usd, current.changed_at if same else kept.ts)
            continue
        verdict = judge(last, current, sample)
        store += verdict.store
        last = verdict.store[-1] if verdict.store else last
        current = verdict.memory
    return Verdict(tuple(store), current)


def without_spikes(samples: Sequence[Sample]) -> list[Sample]:
    """History, oldest first, without each sample that is more than 10 % away from both its
    neighbours while those agree. The first and the last have one neighbour and stay."""
    out = list(samples[:1])
    for i in range(1, len(samples)):
        now = samples[i].total_usd
        if i + 1 < len(samples):
            before, after = samples[i - 1].total_usd, samples[i + 1].total_usd
            if jumped(now, before) and jumped(now, after) and not jumped(after, before):
                continue
        out.append(samples[i])
    return out


State = Literal["ok", "waiting", "not_updating", "off", "unavailable"]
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
    changed_at = source.memory.changed_at
    if source.read_at and changed_at and source.read_at - changed_at > STUCK_AFTER:
        return Standing("not_updating", "unchanged", changed_at)
    if last_ts is None or now - last_ts > LATE_AFTER:
        if source.error is not None:
            return Standing("not_updating", source.error.value, last_ts)
        if source.memory.held:
            return Standing("not_updating", "held", last_ts)
        if last_ts is None:
            return Standing("waiting")
        return Standing("not_updating", "behind", last_ts)  # it answers, with nothing new
    return Standing("ok")
