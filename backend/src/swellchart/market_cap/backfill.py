"""Loads CoinMarketCap's past samples and says what is stored (#142). Run by hand with
`swellchart-data market-cap`, also while the worker runs: a stored sample is never replaced.

It goes week by week, from Monday, and skips a week that lacks no more than a few samples, so that
a stopped run goes on where it was. A range given by hand that is shorter than a week is asked for
whatever it lacks. It stops at the first refusal and does not try to get around it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from itertools import pairwise

from swellchart.domain import MarketCapError, MarketCapSource
from swellchart.market_cap.checks import absurd, clean, far
from swellchart.market_cap.model import MAIN, STEP, Sample, SourceError
from swellchart.market_cap.source import Answer, Transport, fetch_coinmarketcap
from swellchart.market_cap.store import MarketCapStore

FIRST = datetime(2017, 8, 17, tzinfo=UTC)
WEEK = timedelta(days=7)  # 2016 samples, under the limit of one request
PAUSE = 3.0  # seconds between two requests
RETRY_PAUSE = 30.0
TRIES = 3  # for a source that cannot be reached; a refusal is final
# Asked for before and after a range, so that its first and last samples have neighbours.
MARGIN = 12 * STEP
FEW = 3  # a full week lacking no more counts as loaded
MAX_EMPTY = 3  # weeks in a row without any sample
_MONDAY = datetime(2001, 1, 1, tzinfo=UTC)  # weeks are counted from one
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def slots(start: datetime, end: datetime) -> int:
    """The five-minute moments with start <= moment < end."""
    first = -((_EPOCH - start) // STEP)
    after = -((_EPOCH - end) // STEP)
    return max(0, after - first)


def _weeks(start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    out = []
    at = _MONDAY + ((start - _MONDAY) // WEEK) * WEEK
    while at < end:
        out.append((max(at, start), min(at + WEEK, end)))
        at += WEEK
    return out


def backfill(
    store: MarketCapStore,
    *,
    start: datetime,
    end: datetime,
    transport: Transport,
    sleep: Callable[[float], None],
    say: Callable[[str], None],
) -> bool:
    """False when it stopped before the end."""
    weeks = _weeks(start, end)
    asked = added = bad = spikes = unreadable = jumps = empty = 0
    for number, (low, high) in enumerate(weeks, 1):
        expected = slots(low, high)
        if expected - store.count(MAIN, low, high) <= (FEW if high - low == WEEK else 0):
            continue
        if asked:
            sleep(PAUSE)
        asked += 1
        try:
            answer = _ask(transport, low - MARGIN, high + MARGIN, sleep, say)
        except SourceError as exc:
            _stopped(exc, low, say)
            return False
        usable = [s for s in answer.samples if absurd(s) is None]
        cleaned = clean(usable, None)

        def inside(found: list[Sample], low: datetime = low, high: datetime = high) -> list[Sample]:
            return [s for s in found if low <= s.ts < high]

        bad += len(inside(answer.samples)) - len(inside(usable))
        spikes += len(inside(cleaned.left_out))
        unreadable += answer.unreadable
        new = store.add(MAIN, inside(cleaned.kept))
        added += new
        missing = expected - store.count(MAIN, low, high)
        nothing = "" if new or not missing else f"; the source has no more, {missing} stay missing"
        say(f"week {number} of {len(weeks)}, from {low:%Y-%m-%d}: {new} new samples{nothing}")
        for before, after in pairwise(cleaned.kept):
            if low <= after.ts < high and far(after, before):
                jumps += 1
                say(
                    f"  jump at {after.ts:%Y-%m-%d %H:%M}: {before.total_usd:,.0f} to "
                    f"{after.total_usd:,.0f} USD"
                )
        empty = 0 if inside(answer.samples) else empty + 1
        if empty == MAX_EMPTY:
            say(f"Stopped: {MAX_EMPTY} weeks in a row came back empty. Has the source changed?")
            return False
    say(
        f"Done: {added} new samples from {asked} requests. Left out: {bad} with numbers that "
        f"cannot be right, {spikes} spikes. Rows that could not be read: {unreadable}. "
        f"Jumps of more than 10 % kept: {jumps}."
    )
    return True


def _ask(
    transport: Transport,
    start: datetime,
    end: datetime,
    sleep: Callable[[float], None],
    say: Callable[[str], None],
) -> Answer:
    for attempt in range(1, TRIES):
        try:
            return fetch_coinmarketcap(transport, start, end)
        except SourceError as exc:
            if exc.kind is not MarketCapError.UNREACHABLE:
                raise
            say(f"not reached ({exc.detail}); try {attempt + 1} of {TRIES} shortly")
            sleep(RETRY_PAUSE)
    return fetch_coinmarketcap(transport, start, end)


def _stopped(error: SourceError, low: datetime, say: Callable[[str], None]) -> None:
    why = {
        MarketCapError.REFUSED: "the source refused this client",
        MarketCapError.UNREACHABLE: "the source cannot be reached",
    }.get(error.kind, "the answer cannot be read any more")
    say(
        f"Stopped at the week from {low:%Y-%m-%d}: {why} ({error.detail}). What is stored stays; "
        "run the same command later to go on."
    )


def status(store: MarketCapStore, source: MarketCapSource, say: Callable[[str], None]) -> None:
    first, last = store.first_ts(source), store.last(source)
    if first is None or last is None:
        say(f"{source.value}: nothing stored")
        return
    years = store.per_year(source)
    say(
        f"{source.value}: {sum(n for _, n in years)} samples, first {first:%Y-%m-%d %H:%M}, "
        f"last {last.ts:%Y-%m-%d %H:%M} UTC"
    )
    for year, count in years:
        low = max(first, datetime(year, 1, 1, tzinfo=UTC))
        high = min(last.ts + STEP, datetime(year + 1, 1, 1, tzinfo=UTC))
        # CoinLore's times are those of reading, so for it this is about right, not exact.
        missing = max(0, round((high - low) / STEP) - count)
        say(f"  {year}: {count} samples, about {missing} five-minute samples missing")
