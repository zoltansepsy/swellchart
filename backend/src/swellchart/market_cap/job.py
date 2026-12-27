"""The live reads of the total crypto market cap (#142), every five minutes, one request each. A
source that fails is never replaced by another within a series: its line stands still and says why.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from psycopg import Error as DatabaseError

from swellchart.domain import MarketCapError, MarketCapSource
from swellchart.market_cap.checks import SHORT_RUN, Verdict, absurd, clean, follow, judge
from swellchart.market_cap.model import MAIN, SPARE, Memory, SourceError, SourceState
from swellchart.market_cap.source import Transport, fetch_coinlore, fetch_coinmarketcap
from swellchart.market_cap.store import MarketCapStore
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)

# Asked each time, so that a short break heals by itself.
WINDOW = timedelta(hours=1)
# The longest break one read closes; older ones are left to the backfill.
CATCH_UP = timedelta(days=7)


class _Job:
    source: MarketCapSource

    def __init__(
        self,
        store: MarketCapStore,
        *,
        settings: Callable[[], AnalysisSettings],
        clock: Callable[[], datetime],
        transport: Transport = None,
    ) -> None:
        self._store = store
        self._settings = settings
        self._clock = clock
        self._transport = transport

    def run(self) -> None:
        if not self._settings().context.market_cap_enabled:
            return
        # Read before the source is asked: without the tables nothing is requested.
        state = self._store.state(self.source)
        try:
            verdict = self._read(state)
        except SourceError as exc:
            self._failed(exc, state)
            return
        except DatabaseError:  # not the source's fault
            raise
        except Exception as exc:  # an answer that trips the reader
            self._failed(SourceError(MarketCapError.CHANGED, type(exc).__name__), state)
            return
        if verdict.memory.held and not (state and state.memory.held):
            log.warning(
                "market cap: %s moved more than 10 %%, held until the next samples agree",
                self.source.value,
            )
        self._store.save(self.source, self._clock(), verdict.store, verdict.memory)

    def _read(self, state: SourceState | None) -> Verdict:
        raise NotImplementedError

    def _failed(self, error: SourceError, state: SourceState | None) -> None:
        # Once for each new kind of failure, not every five minutes.
        log.log(
            logging.WARNING if state is None or state.error is not error.kind else logging.DEBUG,
            "market cap: %s could not be read (%s: %s); the stored samples stay",
            self.source.value,
            error.kind.value,
            error.detail,
        )
        self._store.save_failure(self.source, self._clock(), error.kind)


class MainJob(_Job):
    """CoinMarketCap: asks for the last hour, or since the newest stored sample. Keeps what is
    missing, and takes over what the source has changed within the last hour, nothing older."""

    source = MAIN

    def _read(self, state: SourceState | None) -> Verdict:
        now = self._clock()
        start = now - WINDOW
        last = self._store.last(self.source)
        if last is not None and last.ts < start:
            start = max(last.ts, now - CATCH_UP)
        answer = fetch_coinmarketcap(self._transport, start, now)
        if answer.unreadable:
            log.info("market cap: %d rows could not be read", answer.unreadable)
        samples = [s for s in answer.samples if absurd(s) is None]
        if not samples:
            if answer.samples:
                raise SourceError(MarketCapError.ABSURD, str(absurd(answer.samples[-1])))
            if last is None:
                raise SourceError(MarketCapError.CHANGED, "no samples in the answer")
        stored = {s.ts: s for s in self._store.samples(self.source, start, now)}
        cleaned = clean(samples, self._store.before(self.source, start))
        store = tuple(
            s
            for s in cleaned.kept
            if s.ts not in stored or (s.ts >= now - WINDOW and stored[s.ts] != s)
        )
        memory = Memory() if state is None else state.memory
        waiting = tuple(cleaned.waiting[-SHORT_RUN:])
        return Verdict(store, Memory(waiting, *follow(samples, memory)))


class SpareJob(_Job):
    """CoinLore: the total of now."""

    source = SPARE

    def _read(self, state: SourceState | None) -> Verdict:
        sample = fetch_coinlore(self._transport, self._clock)
        why = absurd(sample)
        if why is not None:
            raise SourceError(MarketCapError.ABSURD, why)
        memory = Memory() if state is None else state.memory
        return judge(self._store.last(self.source), memory, sample)
