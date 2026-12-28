"""One run of the search for sudden moves: judge the newest minute, and put headlines that have
come since beside the moves of the last hour. Run by `worker/move_jobs.py`."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta

from swellchart.data.frame import Instrument
from swellchart.data.store import MarketReader
from swellchart.domain import NewsSource, Timeframe
from swellchart.moves import headlines, rule
from swellchart.moves.store import MoveStore
from swellchart.moves.usual import DAYS, READ_LIMIT, usual_sizes
from swellchart.news.store import NewsStore
from swellchart.news.tree.state import TreeState, connected_since, tree_state

log = logging.getLogger("swellchart.worker")

# The markets watched for moves: the one judged and the one that has to confirm it. Bitcoin only,
# by name: another market that gets candles is not watched by that.
MARKETS: tuple[tuple[str, str], ...] = (("BTCUSDT@bybit-perp", "BTCUSDT@binance-spot"),)
FRESH = timedelta(minutes=3)  # an older newest minute is history: nothing is reported of it
LOOK_BACK = timedelta(hours=6)  # candles read to see whether the price has calmed since a move
_LOOK_BACK_BARS = int(LOOK_BACK / rule.MINUTE)


class MoveJob:
    def __init__(
        self,
        reader: MarketReader,
        store: MoveStore,
        news: NewsStore,
        clock: Callable[[], datetime],
        markets: Sequence[tuple[str, str]] = MARKETS,
    ) -> None:
        self._reader = reader
        self._store = store
        self._news = news
        self._clock = clock
        self._markets = tuple(markets)
        self._judged: dict[int, datetime] = {}  # the end of the newest minute judged
        self._usual: dict[int, tuple[datetime, dict[int, float] | None]] = {}  # per hour

    def run(self) -> None:
        now = self._clock()
        by_key = {i.key: i for i in self._reader.instruments()}
        for main, second in self._markets:
            if main in by_key and second in by_key:
                self._judge(by_key[main], by_key[second], now)
        self._grow(now)

    def _end(self, instrument: Instrument) -> datetime | None:
        newest = self._reader.latest_bar(instrument.id, Timeframe.M1)
        return None if newest is None else newest.ts_open + rule.MINUTE

    def _judge(self, main: Instrument, second: Instrument, now: datetime) -> None:
        ends = (self._end(main), self._end(second))
        if ends[0] is None or ends[1] is None:
            return
        end = min(ends[0], ends[1])  # the newest minute both have
        if not timedelta(0) <= now - end < FRESH or self._judged.get(main.id) == end:
            return
        usual = self._usual_at(main, end)
        if usual is not None:
            series = [
                rule.bars(
                    self._reader.read_candles(
                        i.id, Timeframe.M1, start=end - LOOK_BACK, end=end, limit=_LOOK_BACK_BARS
                    )
                )
                for i in (main, second)
            ]
            move = rule.find(series[0], series[1], end, usual)
            if move is not None:
                self._keep(main, move, series[0], now, usual)
        self._judged[main.id] = end

    def _usual_at(self, instrument: Instrument, end: datetime) -> dict[int, float] | None:
        hour = (end - rule.MINUTE).replace(minute=0, second=0, microsecond=0)
        held = self._usual.get(instrument.id)
        if held is None or held[0] != hour:
            candles = self._reader.read_candles(
                instrument.id,
                Timeframe.M1,
                start=hour - timedelta(days=DAYS),
                end=hour,
                limit=READ_LIMIT,
            )
            held = self._usual[instrument.id] = (hour, usual_sizes(candles, hour))
        return held[1]

    def _keep(
        self,
        instrument: Instrument,
        move: rule.Move,
        main: Sequence[rule.Bar],
        now: datetime,
        usual: dict[int, float],
    ) -> None:
        last = self._store.last(instrument.id)
        earlier = None
        if last is not None:
            earlier = rule.Earlier(
                last.move.direction, last.detected_at, last.move.to_price, last.move.threshold
            )
        if not rule.may_follow(move, earlier, main, now, usual):
            return
        number = self._store.add(
            instrument.id,
            move,
            detected_at=now,
            tree_connected=self._tree_connected(now, headlines.window(move.started_at, now)[0]),
            headline_ids=self._beside(move.started_at, now),
        )
        if number is not None:
            log.info(
                "%s: sudden move %s %.1f%% within %d min",
                instrument.key,
                move.direction,
                100 * move.size,
                move.window_minutes,
            )

    def _tree_connected(self, now: datetime, needed_since: datetime) -> bool | None:
        """Connected now, without a break since `needed_since`. None: not in use, or never
        connected."""
        state = self._news.states().get(NewsSource.TREE)
        if state is None or state.switched_off:
            return None
        newest = self._news.newest([NewsSource.TREE]).get(NewsSource.TREE)
        if tree_state(state, newest, now)[0] not in (TreeState.CONNECTED, TreeState.SILENT):
            return False
        since = connected_since(state)
        return since is not None and since <= needed_since

    def _beside(self, started_at: datetime, detected_at: datetime) -> list[int]:
        found = self._news.beside(
            headlines.UNMATCHED_FROM,
            between=headlines.window(started_at, detected_at),
            read_until=headlines.read_until(detected_at),
        )
        return headlines.ids(found)

    def _grow(self, now: datetime) -> None:
        for stored in self._store.detected_since(now - headlines.LOOK_FOR):
            self._store.link(stored.id, self._beside(stored.move.started_at, stored.detected_at))
