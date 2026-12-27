"""One read of the total crypto market cap (#142), every five minutes. A source that fails is
never replaced by another: the line stands still and says why."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from swellchart.domain import MarketCapError
from swellchart.market_cap.checks import absurd, judge
from swellchart.market_cap.model import SOURCE, Memory, SourceError
from swellchart.market_cap.source import Transport, fetch_sample
from swellchart.market_cap.store import MarketCapStore
from swellchart.settings import AnalysisSettings

log = logging.getLogger(__name__)


class MarketCapJob:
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
        state = self._store.state(SOURCE)
        memory = Memory() if state is None else state.memory
        try:
            sample = fetch_sample(self._transport, self._clock)
            why = absurd(sample)
            if why is not None:
                raise SourceError(MarketCapError.ABSURD, why)
        except SourceError as exc:
            self._failed(exc, state is None or state.error is not exc.kind)
            return
        except Exception as exc:  # an answer that trips the reader
            error = SourceError(MarketCapError.CHANGED, type(exc).__name__)
            self._failed(error, state is None or state.error is not error.kind)
            return
        verdict = judge(self._store.last(SOURCE), memory, sample)
        if verdict.memory.held and not memory.held:
            log.warning(
                "market cap: a move of more than 10 %% to %.4g USD is held until the next "
                "readings agree",
                sample.total_usd,
            )
        self._store.save(SOURCE, sample.ts, verdict.store, verdict.memory)

    def _failed(self, error: SourceError, is_new: bool) -> None:
        # Once for each new kind of failure, not every five minutes.
        log.log(
            logging.WARNING if is_new else logging.DEBUG,
            "market cap: %s could not be read (%s: %s); the stored samples stay",
            SOURCE.value,
            error.kind.value,
            error.detail,
        )
        self._store.save_failure(SOURCE, self._clock(), error.kind)
