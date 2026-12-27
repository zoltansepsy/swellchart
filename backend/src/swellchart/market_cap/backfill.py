"""Loads CoinMarketCap's past samples and says what is stored (#142). Run by hand with
`swellchart-data market-cap`, also while the worker runs: a stored sample is never replaced.

It goes week by week and skips a week that is all but complete, so that a stopped run goes on where
it was. It stops at the first refusal and does not try to get around it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from swellchart.domain import MarketCapError, MarketCapSource
from swellchart.market_cap.checks import absurd, without_spikes
from swellchart.market_cap.model import MAIN, STEP, Sample, SourceError
from swellchart.market_cap.source import Transport, fetch_coinmarketcap
from swellchart.market_cap.store import MarketCapStore

FIRST = datetime(2017, 8, 17, tzinfo=UTC)
WEEK = timedelta(days=7)  # 2016 samples, under the limit of one request
PAUSE = 3.0  # seconds between two requests
RETRY_PAUSE = 30.0
TRIES = 3  # for a source that cannot be reached; a refusal is final
# Samples before and after a week, so that its first and last have neighbours.
MARGIN = 2 * STEP
# A week lacking no more than one sample in 200 counts as loaded: the source has small holes.
TOLERANCE = 200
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
    asked = added = bad = spikes = empty = 0
    for number, (low, high) in enumerate(weeks, 1):
        expected = slots(low, high)
        if expected - store.count(MAIN, low, high) <= expected // TOLERANCE:
            continue
        if asked:
            sleep(PAUSE)
        asked += 1
        try:
            answer = _ask(transport, low - MARGIN, high + MARGIN, sleep, say)
        except SourceError as exc:
            _stopped(exc, low, say)
            return False
        usable = [s for s in answer if absurd(s) is None]
        kept = without_spikes(usable)

        def inside(found: list[Sample], low: datetime = low, high: datetime = high) -> list[Sample]:
            return [s for s in found if low <= s.ts < high]

        bad += len(inside(answer)) - len(inside(usable))
        spikes += len(inside(usable)) - len(inside(kept))
        new = store.add(MAIN, inside(kept))
        added += new
        say(f"week {number} of {len(weeks)}, from {low:%Y-%m-%d}: {new} new samples")
        empty = 0 if inside(answer) else empty + 1
        if empty == MAX_EMPTY:
            say(f"Stopped: {MAX_EMPTY} weeks in a row came back empty. Has the source changed?")
            return False
    say(
        f"Done: {added} new samples from {asked} requests. Left out: {bad} with numbers that "
        f"cannot be right, {spikes} single spikes."
    )
    return True


def _ask(
    transport: Transport,
    start: datetime,
    end: datetime,
    sleep: Callable[[float], None],
    say: Callable[[str], None],
) -> list[Sample]:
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
