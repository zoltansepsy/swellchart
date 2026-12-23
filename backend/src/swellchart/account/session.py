"""One account's loop (M9·1): checks the key, reads, watches, listens. One thread per account.

All timing goes through `step(now)` and `listen`, so tests drive it with a fake clock and no
threads. No database connection is held here: every store method is its own short transaction, and
it has returned before anything is asked of Bybit.

Nothing is logged with an error's own text unless this code wrote it: a database error can quote a
row, amounts and all.
"""

from __future__ import annotations

import logging
import random
import threading
import traceback
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Final, Protocol

from swellchart.account import fills as walking
from swellchart.account.changes import STALE_AFTER, apply_flags, watch
from swellchart.account.checks import refusal, unified, verdict
from swellchart.account.errors import BybitError, ErrorKind
from swellchart.account.exits import protect
from swellchart.account.model import (
    AccountInfo,
    AccountRef,
    FeeRates,
    Fill,
    KeyFacts,
    OrderRead,
    PositionFlag,
    PositionRead,
    StoredPosition,
    Wallet,
)
from swellchart.account.stream import Stream, StreamError
from swellchart.account.sync_store import AccountSyncStore
from swellchart.domain import AccountReason, AccountStatus, MarginMode

log = logging.getLogger(__name__)

FIRST_ROUND_WITHIN_S: Final = 5.0
ROUND_EVERY: Final = timedelta(minutes=5)
ROUND_SECONDS: Final = (30.0, 55.0)  # of a minute: the live market polls run in its first 25
RETRY_S: Final = (60.0, 120.0, 300.0)
CHECKING_RETRY_S: Final = 20.0  # until the first complete read, and only a few times
CHECKING_RETRIES: Final = 3
BANNED_RETRY_S: Final = 600.0
CHECKS_GOOD_FOR: Final = timedelta(minutes=6)
NUDGE_DELAY: Final = timedelta(seconds=3)
LIGHT_BURST: Final = 6.0
LIGHT_EVERY_S: Final = 30.0
FEES_EVERY: Final = timedelta(hours=1)
FEES_RETRY: Final = timedelta(minutes=15)
NO_STOP_FRESH: Final = timedelta(seconds=60)  # "no stop" is said only from a read this new
WATCH_EVERY: Final = timedelta(minutes=1)
MARK_FRESH: Final = timedelta(minutes=3)
STREAM_RETRY_S: Final = (5.0, 15.0, 60.0, 300.0)
STREAM_STABLE: Final = timedelta(minutes=5)
JITTER: Final = 0.2
LISTEN_SLICE_S: Final = 1.0


class Reader(Protocol):
    pages_read: int

    def key_facts(self) -> KeyFacts: ...

    def account_info(self) -> AccountInfo: ...

    def wallet(self) -> Wallet: ...

    def positions(self) -> list[PositionRead]: ...

    def orders(self) -> list[OrderRead]: ...

    def fills(self, start: datetime, end: datetime, max_pages: int) -> list[Fill] | None: ...

    def fee_rates(self) -> FeeRates: ...

    def close(self) -> None: ...


# instrument id, not older than this -> its mark price
Marks = Callable[[int, datetime], Decimal | None]


class _Ended(Exception):  # noqa: N818
    """The key is no longer the stored one, or it was refused."""


def next_round(now: datetime, rng: random.Random) -> datetime:
    """About five minutes on, in the second half of a minute."""
    minute = (now + ROUND_EVERY).replace(second=0, microsecond=0)
    return minute + timedelta(seconds=rng.uniform(*ROUND_SECONDS))


def where_it_failed(error: BaseException) -> str:
    """The error's type and the lines it passed through, without its text."""
    frames = traceback.extract_tb(error.__traceback__)
    lines = " <- ".join(f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno}" for f in reversed(frames))
    return f"{type(error).__name__} ({lines})"


class AccountSession:
    def __init__(
        self,
        ref: AccountRef,
        *,
        store: AccountSyncStore,
        reader: Reader,
        stream: Stream,
        marks: Marks,
        clock: Callable[[], datetime],
        rng: random.Random | None = None,
    ) -> None:
        self.ref = ref
        self.ended = False
        self._store = store
        self._reader = reader
        self._stream = stream
        self._marks = marks
        self._clock = clock
        self._rng = rng or random.Random()  # noqa: S311
        now = clock()
        self._next_full = now + timedelta(seconds=self._rng.uniform(0, FIRST_ROUND_WITHIN_S))
        self._checked_at: datetime | None = None  # the last good check of key and account
        self._last_complete: datetime | None = None
        self._round_ok = False
        self._checks_passed = False  # in the round that is running
        self._positions_read = now  # when the stored positions were read
        self._failed_kind: ErrorKind | None = None
        self._same_failures = 0
        self._failures = 0
        self._nudged_at: datetime | None = None
        self._tokens = LIGHT_BURST
        self._tokens_at = now
        self._fees_due = now
        self._fills = walking.FillCursor()
        self._watched_at = now
        self._margin_mode: MarginMode | None = None
        self._positions: list[StoredPosition] = []
        self._listening = False
        self._connected_at: datetime | None = None
        self._connect_after = now
        self._stream_failures = 0

    # The loop -------------------------------------------------------------------------------------

    def run(self, stop: threading.Event) -> None:
        try:
            while not stop.is_set() and not self.ended:
                try:
                    delay = self.step(self._clock())
                    if not stop.is_set() and not self.ended:
                        self._pause(stop, delay)
                except Exception as error:  # the loop never ends by accident
                    log.error("account %s: %s", self.ref.account_id, where_it_failed(error))
                    stop.wait(30)
        finally:
            self.close()

    def close(self) -> None:
        """Drops the connections and, with them, the references to the key."""
        self._listening = False
        self._stream.close()
        self._reader.close()

    def _pause(self, stop: threading.Event, seconds: float) -> None:
        """Listens to the stream, or just waits, until `seconds` passed or something changed."""
        until = self._clock() + timedelta(seconds=seconds)
        while not stop.is_set():
            left = (until - self._clock()).total_seconds()
            if left <= 0:
                return
            if not self._listening:
                stop.wait(min(left, LISTEN_SLICE_S))
            elif self.listen(min(left, LISTEN_SLICE_S)):
                return

    def listen(self, timeout: float) -> bool:
        """True when the step's delay should be worked out again."""
        if not self._listening:
            return False
        try:
            if not self._stream.wait(timeout):
                return False
        except StreamError as error:
            self._lost(error, self._clock())
            return True
        if self._nudged_at is not None:
            return False
        self._nudged_at = self._clock()
        return True

    def step(self, now: datetime) -> float:
        """Does what is due and answers the seconds until the next thing."""
        try:
            if now >= self._next_full:
                self._full_round(now)
            elif self._light_due(now):
                self._tokens -= 1
                self._round(self._light_round)
            if not self.ended and now - self._watched_at >= WATCH_EVERY:
                self._watched_at = now
                self._watch(self._clock())
            if not self.ended:
                self._keep_listening(self._clock())
        except _Ended:
            self.ended = True
        if self.ended:
            self.close()
            return 0.0
        return self._until_next(self._clock())

    def _until_next(self, now: datetime) -> float:
        due = [self._next_full, self._watched_at + WATCH_EVERY]
        if self._nudged_at is not None and self._may_read(now):
            self._refill(now)
            wait = max(0.0, 1 - self._tokens) * LIGHT_EVERY_S
            due.append(max(self._nudged_at + NUDGE_DELAY, now + timedelta(seconds=wait)))
        if not self._listening and self._checked_at is not None:
            due.append(self._connect_after)
        return max(0.5, (min(due) - now).total_seconds())

    # Rounds ---------------------------------------------------------------------------------------

    def _may_read(self, now: datetime) -> bool:
        """Data is read only with a key checked in the last six minutes."""
        return (
            self._round_ok
            and self._checked_at is not None
            and now - self._checked_at < CHECKS_GOOD_FOR
        )

    def _refill(self, now: datetime) -> None:
        passed = max(0.0, (now - self._tokens_at).total_seconds())
        self._tokens = min(LIGHT_BURST, self._tokens + passed / LIGHT_EVERY_S)
        self._tokens_at = now

    def _light_due(self, now: datetime) -> bool:
        if self._nudged_at is None or now - self._nudged_at < NUDGE_DELAY:
            return False
        if not self._may_read(now):
            return False
        self._refill(now)
        return self._tokens >= 1

    def _full_round(self, now: datetime) -> None:
        self._next_full = next_round(now, self._rng)
        self._round(self._check_and_read)

    def _round(self, work: Callable[[], None]) -> None:
        """Runs a round and counts its failure."""
        kind: ErrorKind
        self._checks_passed = False
        try:
            work()
            return
        except _Ended:
            raise
        except BybitError as error:
            kind = error.kind
            log.warning("account %s: %s", self.ref.account_id, error)
        except Exception as error:
            kind = "unavailable"
            log.error("account %s: %s", self.ref.account_id, where_it_failed(error))
        self._failed(kind, self._clock())

    def _check_and_read(self) -> None:
        facts = self._reader.key_facts()
        reason = refusal(facts)
        if reason is not None:
            self._checked_at = None
            outcome = (AccountStatus.STOPPED, reason)
            self._store.save_checks(self.ref, facts, None, outcome, self._clock())
            log.warning("account %s: key refused: %s", self.ref.account_id, reason.value)
            raise _Ended
        info = self._reader.account_info()
        self._margin_mode = info.margin_mode
        if not unified(info):
            self._checked_at, self._round_ok = None, False
            outcome = (AccountStatus.BLOCKED, AccountReason.NOT_UNIFIED)
            self._stored(self._store.save_checks(self.ref, facts, info, outcome, self._clock()))
            self._stop_listening()
            return
        self._stored(self._store.save_checks(self.ref, facts, info, None, self._clock()))
        self._checked_at = self._clock()
        self._checks_passed = True
        self._nudged_at = None  # this round reads what it was about
        self._light_round()
        if self._clock() >= self._fees_due:
            self._read_fees()

    def _read_fees(self) -> None:
        """The fee rate fails on its own: the round has read everything else, and stands. `bybit
        status` shows how old the stored rate is."""
        try:
            fees = self._reader.fee_rates()
            self._stored(self._store.save_fees(self.ref, fees, self._clock()))
        except _Ended:
            raise
        except Exception as error:
            why = str(error) if isinstance(error, BybitError) else where_it_failed(error)
            log.warning("account %s: fee rate not read: %s", self.ref.account_id, why)
            self._fees_due = self._clock() + FEES_RETRY
            return
        self._fees_due = self._clock() + FEES_EVERY

    def _light_round(self) -> None:
        self._nudged_at = None
        read_at = self._clock()
        wallet = self._reader.wallet()
        positions = self._reader.positions()
        orders = self._reader.orders()
        protected = [protect(p, orders) for p in positions]
        saved = self._store.save_state(self.ref, wallet, protected, read_at, self._clock())
        if saved is None:
            raise _Ended
        self._positions = list(saved.positions)
        self._positions_read = read_at
        # Now, while the read is new: the fills of a busy account can take longer than "no stop"
        # may be old.
        self._flag_new_read()
        self._read_fills(saved.fills_through)
        self._stored(self._store.finish_round(self.ref, self._clock()))
        self._last_complete = self._clock()
        self._round_ok = True
        self._failed_kind, self._same_failures, self._failures = None, 0, 0

    def _read_fills(self, fills_through: datetime | None) -> None:
        now = self._clock()
        began, count = self._reader.pages_read, 0
        start = self._fills.start(fills_through, now)
        reached = start
        for found, through in walking.walk(
            self._reader.fills, start, now, pages=lambda: self._reader.pages_read
        ):
            complete = self._fills.complete(through)
            self._stored(self._store.save_fills(self.ref, found, complete, self._clock()))
            self._fills.reached(through, now)
            reached, count = through, count + len(found)
        if reached < now:
            log.info(
                "account %s: %d fills from %d pages, more to read in the next round",
                self.ref.account_id,
                count,
                self._reader.pages_read - began,
            )

    def _stored(self, written: bool) -> None:
        if not written:
            raise _Ended

    def _failed(self, kind: ErrorKind, now: datetime) -> None:
        self._round_ok = False
        self._failures += 1
        self._same_failures = self._same_failures + 1 if kind == self._failed_kind else 1
        self._failed_kind = kind
        status, reason, needed = verdict(kind)

        delay = RETRY_S[min(self._failures, len(RETRY_S)) - 1]
        new_key = self._last_complete is None and self._failures <= CHECKING_RETRIES
        if new_key and status is not AccountStatus.BLOCKED:
            delay = CHECKING_RETRY_S
        delay *= self._rng.uniform(1 - JITTER, 1 + JITTER)
        if kind == "banned":
            delay = max(delay, BANNED_RETRY_S)
        retry = now + timedelta(seconds=delay)

        if self._same_failures >= needed:
            if status is not AccountStatus.FAILING:
                self._checked_at = None
                self._stop_listening()
            # A failure after good checks is not the thing the member was blocked for.
            checked = self._checks_passed
            self._stored(self._store.problem(self.ref, status, reason, now, checked=checked))
            if status is AccountStatus.STOPPED:
                raise _Ended
            if status is AccountStatus.BLOCKED:  # the member has to act: no need to hurry
                retry = next_round(now, self._rng)
        self._next_full = retry

    # Between the reads ----------------------------------------------------------------------------

    def _watch(self, now: datetime) -> None:
        if self._last_complete is None or now - self._last_complete > STALE_AFTER:
            return
        try:
            flags = self._due_flags(now, self._last_complete)
            old = now - self._positions_read > NO_STOP_FRESH
            if old and any(f.flag == "no_stop" for f in flags):
                # The stop may have been set since: look again, and flag what is still true.
                if self._may_read(now):
                    self._round(self._light_round)
                now = self._clock()
                flags = self._due_flags(now, self._last_complete)
                if now - self._positions_read > NO_STOP_FRESH:
                    flags = [f for f in flags if f.flag != "no_stop"]
            self._flag(flags, now)
        except _Ended:
            raise
        except Exception as error:
            log.error("account %s: watch: %s", self.ref.account_id, where_it_failed(error))

    def _flag_new_read(self) -> None:
        try:
            now = self._clock()
            self._flag(self._due_flags(now, self._positions_read), now)
        except _Ended:
            raise
        except Exception as error:
            log.error("account %s: watch: %s", self.ref.account_id, where_it_failed(error))

    def _flag(self, flags: list[PositionFlag], now: datetime) -> None:
        if flags:
            self._stored(self._store.flag_positions(self.ref, flags, now))
            self._positions = apply_flags(self._positions, flags, now)

    def _due_flags(self, now: datetime, last_read: datetime | None) -> list[PositionFlag]:
        marks = {}
        if self._margin_mode is MarginMode.ISOLATED:
            for p in self._positions:
                if p.instrument_id is None or p.liq_price is None:
                    continue
                mark = self._marks(p.instrument_id, now - MARK_FRESH)
                if mark is not None:
                    marks[(p.symbol, p.position_idx)] = mark
        return watch(self._positions, marks, self._margin_mode, last_read, now)

    # The stream -----------------------------------------------------------------------------------

    def _keep_listening(self, now: datetime) -> None:
        """Opens the stream after a good check, and again after it dropped. A stream that is down
        is not a failing sync: the rounds go on."""
        if self._listening:
            if self._connected_at is not None and now - self._connected_at >= STREAM_STABLE:
                self._stream_failures = 0
            return
        if self._checked_at is None or now < self._connect_after:
            return
        try:
            self._stream.connect()
        except StreamError as error:
            self._lost(error, self._clock())
            return
        self._listening = True
        self._connected_at = self._clock()
        self._nudged_at = self._connected_at  # whatever changed meanwhile was missed

    def _lost(self, error: StreamError, now: datetime) -> None:
        log.warning("account %s: %s", self.ref.account_id, error)
        self._stop_listening()
        delay = STREAM_RETRY_S[min(self._stream_failures, len(STREAM_RETRY_S) - 1)]
        self._stream_failures += 1
        self._connect_after = now + timedelta(
            seconds=delay * self._rng.uniform(1 - JITTER, 1 + JITTER)
        )
        if error.kind == "auth":  # ask REST what is wrong with the key
            self._next_full = now

    def _stop_listening(self) -> None:
        self._listening = False
        self._connected_at = None
        self._stream.close()
