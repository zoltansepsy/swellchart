"""From the connection to the store (#140), in two threads of the worker. The `Receiver` owns the
websocket and never touches the database; the `Writer` stores what waits, a group at most once a
second, and no database connection is held while either of them waits. Between them the `Inbox`,
of at most 500 items. The log gets counts, reasons, field names and host names, never a text, and
nothing of an error but its kind."""

from __future__ import annotations

import asyncio
import logging
import random
import re
import statistics
import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
from psycopg import DataError, IntegrityError
from psycopg import Error as DatabaseError

from swellchart import db
from swellchart.data.backfill import utcnow
from swellchart.domain import ContextSourceError, NewsKind, NewsSource
from swellchart.news.model import PushedItem
from swellchart.news.store import NewsStore
from swellchart.news.tree import parse, rules, stream
from swellchart.news.tree.state import LOST_AFTER, SILENT_AFTER, connected_since
from swellchart.news.tree.stream import Socket, TreeError

log = logging.getLogger("swellchart.worker")

QUEUE = 500
GROUP = 200
WRITE_EVERY_S = 1.0
ALIVE_EVERY = timedelta(minutes=1)
FIRST_WAIT_S, MAX_WAIT_S = 1.0, 300.0
FIRST_REFUSED_WAIT_S = 60.0  # once may be a deployment: the old worker still connected
REFUSED_WAIT_S, MAX_REFUSED_WAIT_S = 3600.0, 86400.0
REFUSAL_WITHIN_S = 30.0  # of the login: later, the same answer is an ordinary disconnect
STEADY_S = 300.0  # a connection this long sets the waits back to the first
QUIET_RECONNECT_S = 3600.0
# Received live: the connection was heard this shortly before, and Tree's time is this near.
PROOF_S = 30.0
AHEAD, BEHIND = timedelta(seconds=5), timedelta(minutes=2)
CLOCK_OFF_S = 30.0
STOP_WITHIN_S = 5.0  # for the connection to close before the last save
NOTE_EVERY_S = 3600.0
BREAK = timedelta(seconds=60)

# The request for the last items after a break: for what the break missed, never older history.
CATCH_UP_PERMITTED = True
CATCH_UP_URL = "https://news.treeofalpha.com/api/news?limit=300"
CATCH_UP_AFTER = timedelta(minutes=3)  # that list is delayed
CATCH_UP_APART = timedelta(minutes=5)
CATCH_UP_BYTES = 5 * 2**20
CATCH_UP_WITHIN_S = 30.0  # for the whole request
CATCH_UP_MOST = timedelta(days=1)  # of a longer break, the last day
CATCH_UP_BEFORE = timedelta(minutes=2)  # a break may have begun before it was noticed
CATCH_UP_ITEMS = 500

_REFUSAL = re.compile(r"(?i)invalid|unauthori[sz]ed|forbidden|denied")


@dataclass(frozen=True, slots=True)
class Failure:
    error: ContextSourceError
    note: str
    at: datetime
    next_try_at: datetime


class Inbox:
    """What the two threads pass each other."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: deque[PushedItem] = deque()
        self.dropped = 0
        self.heard: datetime | None = None  # None while not connected
        self.failure: Failure | None = None
        self.broken: tuple[datetime, datetime] | None = None  # a break not yet caught up

    def mark_break(self, start: datetime, end: datetime) -> None:
        with self._lock:
            self._mark(start, end)

    def _mark(self, start: datetime, end: datetime) -> None:
        if self.broken is not None:  # one stretch over both
            start, end = min(start, self.broken[0]), max(end, self.broken[1])
        self.broken = (start, end)

    def take_break(self) -> tuple[datetime, datetime] | None:
        with self._lock:
            found, self.broken = self.broken, None
        return found

    def put(self, item: PushedItem) -> None:
        with self._lock:
            self._items.append(item)
            self._trim(item.received_at)

    def put_back(self, items: Sequence[PushedItem]) -> None:
        """What could not be saved, ahead of what came since."""
        with self._lock:
            self._items.extendleft(reversed(items))
            if items:
                self._trim(items[-1].received_at)

    def _trim(self, now: datetime) -> None:
        while len(self._items) > QUEUE:  # the oldest go, and that is a break
            lost = self._items.popleft()
            self.dropped += 1
            self._mark(lost.received_at, now)

    def take(self, limit: int = GROUP) -> list[PushedItem]:
        with self._lock:
            return [self._items.popleft() for _ in range(min(limit, len(self._items)))]

    def __len__(self) -> int:
        return len(self._items)


def pushed(
    item: parse.Parsed, *, received_at: datetime, seen_after: datetime | None, live: bool
) -> PushedItem:
    held, labels = rules.judge(item)
    return PushedItem(
        key=item.key,
        kind=item.kind,
        author=item.author,
        title=item.title,
        link=item.link,
        published_at=item.published_at,
        relayed_at=item.relayed_at,
        received_at=received_at,
        seen_after=seen_after,
        live=live,
        held_back=held,
        labels=labels,
        note=item.note,
        repeats=item.repeats,
    )


class Receiver:
    def __init__(
        self,
        inbox: Inbox,
        *,
        key: str | None,
        socket: Callable[[], Socket] = Socket,
        clock: Callable[[], datetime] = utcnow,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._inbox = inbox
        self._key = key
        self._socket = socket
        self._clock = clock
        self._mono = monotonic
        self._last_item = monotonic()
        self._quiet_retried = False
        self._silence_told = False
        self._last_heard: datetime | None = None
        self._connected_at: float | None = None
        self._accepted = False  # this connection: an item, or an answer to the login
        self.failures = self.refusals = 0
        self._delays: deque[float] = deque(maxlen=100)
        self._skipped: Counter[tuple[str, ...]] = Counter()
        self._no_text = 0
        self._outlets: Counter[str] = Counter()
        self._noted = self._clock_noted = monotonic()

    def run(self, stop: threading.Event) -> None:
        """Connects again and again until `stop`. An error ends the attempt, never the thread."""
        while not stop.is_set():
            wait = self.attempt(stop)
            if not stop.is_set():
                stop.wait(wait)

    def attempt(self, stop: threading.Event) -> float:
        """One connection from start to end; the seconds to wait before the next."""
        self._connected_at = None
        self._accepted = False
        failed: TreeError | None = None
        try:
            self._listen(stop)
        except TreeError as error:
            failed = error
        except Exception as error:  # a bug: its kind only, the message may quote the item
            log.error("tree: unexpected error: %s", type(error).__name__)
            failed = TreeError("closed")
        finally:
            self._inbox.heard = None
        lived = None if self._connected_at is None else self._mono() - self._connected_at
        if lived is not None and lived >= STEADY_S:
            self.failures = self.refusals = 0
        if self._accepted:  # the key works
            self.refusals = 0
        if failed is None:  # stopped, or reconnecting after silence
            return FIRST_WAIT_S
        # Refused at the handshake, or shortly after the login and before any item. A close code
        # that comes later is an ordinary disconnect, whatever its number.
        refused = failed.kind == "refused" and (
            lived is None or (lived <= REFUSAL_WITHIN_S and not self._accepted)
        )
        if failed.kind == "refused" and not refused:
            failed = TreeError("closed", failed.code)
        error_kind = ContextSourceError.UNREACHABLE
        if refused:
            if self.refusals:
                error_kind = ContextSourceError.REFUSED
                wait = min(REFUSED_WAIT_S * 2 ** min(self.refusals - 1, 10), MAX_REFUSED_WAIT_S)
            else:
                wait = FIRST_REFUSED_WAIT_S
            self.refusals += 1
            loud = self.refusals <= 2
        else:
            wait = FIRST_WAIT_S * 2 ** min(self.failures, 16) * random.uniform(0.8, 1.2)  # noqa: S311
            wait = min(wait, MAX_WAIT_S)
            self.failures += 1
            loud = self.failures == 1
        now = self._clock()
        self._inbox.failure = Failure(error_kind, str(failed), now, now + timedelta(seconds=wait))
        log.log(logging.WARNING if loud else logging.INFO, "%s; next try in %.0f s", failed, wait)
        return wait

    def _listen(self, stop: threading.Event) -> None:
        socket = self._socket()
        try:
            socket.open(self._key)
            self._connected(self._clock())
            while not stop.is_set():
                before = socket.alive_at
                raw = socket.receive(1.0)
                now, mono = self._clock(), self._mono()
                heard = now - timedelta(seconds=max(0.0, mono - socket.alive_at))
                self._inbox.heard = self._last_heard = heard
                if raw is not None:
                    age = max(0.0, mono - before)
                    self._take(raw, now, now - timedelta(seconds=age), proven=age <= PROOF_S)
                self._note()
                if self._quiet_too_long():
                    log.info("tree: nothing for %.0f min: connecting again", QUIET_RECONNECT_S / 60)
                    return
        finally:
            socket.close()

    def _connected(self, now: datetime) -> None:
        self._connected_at = self._mono()
        if self._last_heard is not None and now - self._last_heard > BREAK:
            self._inbox.mark_break(self._last_heard, now)
        self._inbox.heard = self._last_heard = now
        self._inbox.failure = None
        # An accepted login is answered with the user's account: see `_take`.
        log.info("tree: connected; login sent" if self._key else "tree: connected without a key")

    def _quiet_too_long(self) -> bool:
        """Once per silence: the line may be dead without saying so."""
        assert self._connected_at is not None  # noqa: S101 - only while connected
        mono = self._mono()
        if not self._silence_told and mono - self._last_item >= SILENT_AFTER.total_seconds():
            self._silence_told = True
            log.warning("tree: silent: nothing for %s", SILENT_AFTER)
        if (
            self._quiet_retried
            or mono - max(self._last_item, self._connected_at) < QUIET_RECONNECT_S
        ):
            return False
        self._quiet_retried = True
        return True

    def _take(
        self, raw: str | bytes, received_at: datetime, seen_after: datetime, *, proven: bool
    ) -> None:
        if parse.is_login(raw):  # nothing of it is read or logged, and no word searched in it
            self._accepted = True
            log.info("tree: login accepted")
            return
        item = parse.read_raw(raw)
        if isinstance(item, parse.Skipped):
            if item.no_text:
                self._accepted = True
                self._no_text += 1
            else:
                self._refusal(raw)
                self._skipped[item.fields] += 1
            return
        self._accepted = True
        self._last_item = self._mono()
        self._quiet_retried = self._silence_told = False
        live = False
        if item.relayed_at is not None:
            delay = received_at - item.relayed_at
            self._delays.append(delay.total_seconds())
            live = proven and -AHEAD <= delay <= BEHIND
        if item.kind is NewsKind.POST:  # an old post relayed now is not live
            posted = item.published_at
            live = live and posted is not None and -AHEAD <= received_at - posted <= BEHIND
        if item.kind is NewsKind.UNKNOWN and item.host:
            self._outlets[re.sub(r"[^a-z0-9.\-]", "?", item.host)[:60]] += 1
        self._inbox.put(pushed(item, received_at=received_at, seen_after=seen_after, live=live))

    def _refusal(self, raw: str | bytes) -> None:
        """A server that does not accept the key may say so in words, right after the login."""
        assert self._connected_at is not None  # noqa: S101
        if self._key and self._mono() - self._connected_at < 30:
            text = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
            if len(text) < 300 and _REFUSAL.search(text):
                raise TreeError("refused")

    def _note(self) -> None:
        """What is worth a line in the log, at most once an hour."""
        mono = self._mono()
        if len(self._delays) >= 20 and mono - self._clock_noted >= 0:
            median = statistics.median(self._delays)
            if abs(median) > CLOCK_OFF_S:
                log.warning(
                    "tree: items arrive %.0f s after their time (median): a clock may be wrong",
                    median,
                )
                self._clock_noted = mono + NOTE_EVERY_S
        if mono - self._noted < NOTE_EVERY_S:
            return
        self._noted = mono
        if self._skipped:
            fields, _ = self._skipped.most_common(1)[0]
            log.warning(
                "tree: %d messages not understood; fields of one kind: %s",
                sum(self._skipped.values()),
                ", ".join(fields) or "no object",
            )
        if self._no_text or self._inbox.dropped:
            log.info(
                "tree: %d without text, %d dropped from a full queue",
                self._no_text,
                self._inbox.dropped,
            )
        if self._outlets:
            named = ", ".join(f"{h} {n}" for h, n in self._outlets.most_common(10))
            log.info("tree: links of unknown kind by host: %s", named)
        self._skipped.clear()
        self._outlets.clear()
        self._no_text = self._inbox.dropped = 0


async def _fetch(transport: httpx.AsyncBaseTransport | None) -> bytes:
    body = bytearray()
    async with (
        httpx.AsyncClient(
            transport=transport, timeout=10, follow_redirects=False, trust_env=False
        ) as web,
        web.stream("GET", CATCH_UP_URL) as answer,
    ):
        answer.raise_for_status()
        async for part in answer.aiter_bytes():
            body += part
            if len(body) > CATCH_UP_BYTES:
                raise ValueError("too large")
    return bytes(body)


def recent_items(
    received_at: datetime, *, transport: httpx.AsyncBaseTransport | None = None
) -> list[PushedItem]:
    """Tree's list of recent items, asked once: none of them counts as received live."""
    # One limit for all of it, headers too: a server that sends a byte a second meets every
    # limit per read.
    body = asyncio.run(asyncio.wait_for(_fetch(transport), CATCH_UP_WITHIN_S))
    listed = httpx.Response(200, content=body).json()
    if not isinstance(listed, list):
        raise ValueError("not a list")
    return [
        pushed(item, received_at=received_at, seen_after=None, live=False)
        for message in listed[:CATCH_UP_ITEMS]
        if isinstance(item := parse.read(message), parse.Parsed)
    ]


def _missed(item: PushedItem, start: datetime, end: datetime) -> bool:
    """Every time the item carries lies in the break. One without a time could be of any age."""
    times = [t for t in (item.published_at, item.relayed_at) if t is not None]
    return bool(times) and all(start <= t <= end + AHEAD for t in times)


class Writer:
    def __init__(
        self,
        inbox: Inbox,
        store: NewsStore,
        *,
        clock: Callable[[], datetime] = utcnow,
        catch_up: Callable[[datetime], list[PushedItem]] | None = None,
    ) -> None:
        self._inbox = inbox
        self._store = store
        self._clock = clock
        if catch_up is None and CATCH_UP_PERMITTED:
            catch_up = recent_items
        self._catch_up = catch_up
        self._asked: datetime | None = None
        self._written: datetime | None = None  # when "heard" was last written
        self._since: datetime | None = None  # when the connection now up began
        self._heard: datetime | None = None
        self._complained: datetime | None = None

    def run(self, stop: threading.Event, receiver: threading.Thread | None = None) -> None:
        while not stop.wait(WRITE_EVERY_S):
            self.tick()
        # The last save, once nothing more arrives: the queue's groups, and no retry loop.
        if receiver is not None:
            receiver.join(STOP_WITHIN_S)
        for _ in range(QUEUE // GROUP + 1):
            self.tick(catch_up=False)
            if not len(self._inbox):
                break

    def tick(self, *, catch_up: bool = True) -> None:
        steps = [self._save, self._state]
        if catch_up:  # not while stopping: it may take long
            steps.append(self._caught_up)
        for step in steps:
            try:
                step()
            except DatabaseError as exc:  # before a migration, or the database is away
                now = self._clock()
                if self._complained is None or now - self._complained >= ALIVE_EVERY:
                    self._complained = now
                    log.error("tree: not stored: %s", db.why(exc))
            except Exception as error:
                log.error("tree: writer: %s", type(error).__name__)

    def _save(self) -> None:
        if group := self._inbox.take():
            self._store_group(group, queued=True)

    def _store_group(self, group: Sequence[PushedItem], *, queued: bool) -> None:
        """`queued`: from the queue, so what the database cannot take now goes back to it."""
        try:
            self._store.save_pushed(group)
        except (IntegrityError, DataError):
            self._one_by_one(group, queued=queued)
        except DatabaseError:  # the database is away: all of it can wait
            if queued:
                self._inbox.put_back(group)
            raise
        except Exception:
            self._one_by_one(group, queued=queued)

    def _one_by_one(self, group: Sequence[PushedItem], *, queued: bool) -> None:
        """An item that cannot be stored must not lose the others, or hold them back for good."""
        dropped, why, first = 0, "", self._clock()
        for at, item in enumerate(group):
            try:
                self._store.save_pushed([item])
            except (IntegrityError, DataError) as exc:
                dropped, why, first = dropped + 1, db.why(exc), min(first, item.received_at)
            except DatabaseError:
                if queued:
                    self._inbox.put_back(group[at:])
                raise
            except Exception as error:
                dropped, why = dropped + 1, type(error).__name__
                first = min(first, item.received_at)
        if dropped:
            # Of the list of recent items no new break: it would be asked for again for ever.
            if queued:
                self._inbox.mark_break(first, self._clock())
            log.error("tree: %d items could not be stored and are dropped: %s", dropped, why)

    def _state(self) -> None:
        failure, heard, now = self._inbox.failure, self._inbox.heard, self._clock()
        if failure is not None:
            self._store.save_failure(
                NewsSource.TREE,
                failure.error,
                failure.note,
                at=failure.at,
                next_try_at=failure.next_try_at,
            )
            if self._inbox.failure is failure:
                self._inbox.failure = None
            self._written = None
            return
        if heard is None:
            return
        since = self._connected_since(heard)
        if self._written is None or now - self._written >= ALIVE_EVERY or since != self._since:
            # No items: this writes "heard", and the start of the connection as the ETag.
            self._store.save_read(
                NewsSource.TREE,
                [],
                received_at=heard,
                etag=since.isoformat(),
                last_modified=None,
                next_try_at=heard + ALIVE_EVERY,
            )
            self._written, self._since = now, since
        self._heard = heard

    def _connected_since(self, heard: datetime) -> datetime:
        """Kept over a short gap, also over a restart of the worker; a break starts it anew."""
        if self._heard is not None:
            assert self._since is not None  # noqa: S101 - set with the first write
            return heard if heard - self._heard > BREAK else self._since
        stored = self._store.states().get(NewsSource.TREE)
        if stored is None or stored.read_at is None:  # never heard: nothing was missed
            return heard
        if heard - stored.read_at > BREAK:  # the worker was down, or without a connection
            self._inbox.mark_break(stored.read_at, heard)
        if heard - stored.read_at > LOST_AFTER:
            return heard
        return connected_since(stored) or heard

    def _caught_up(self) -> None:
        broken, now = self._inbox.broken, self._clock()
        if broken is None:
            return
        if self._catch_up is None:
            self._inbox.take_break()
            return
        if now - broken[1] < CATCH_UP_AFTER:
            return
        if self._asked is not None and now - self._asked < CATCH_UP_APART:
            return
        broken = self._inbox.take_break()
        assert broken is not None  # noqa: S101 - only this thread takes it
        self._asked = now
        start, end = max(broken[0] - CATCH_UP_BEFORE, now - CATCH_UP_MOST), broken[1]
        try:
            items = self._catch_up(now)
        except (httpx.HTTPError, ValueError, TimeoutError) as error:
            log.warning("tree: the list of recent items was not read: %s", type(error).__name__)
            return
        items = sorted(
            (i for i in items if _missed(i, start, end)),
            key=lambda i: i.relayed_at or i.received_at,  # an original before its repeats
        )
        log.info("tree: %d items of a break read from the list of recent items", len(items))
        # Straight to the store: the queue is for what arrives now.
        try:
            for at in range(0, len(items), GROUP):
                self._store_group(items[at : at + GROUP], queued=False)
        except Exception:
            self._inbox.mark_break(*broken)  # asked again, after the usual pause
            raise


def start(
    store: NewsStore, *, key: str | None, url: str = stream.URL
) -> tuple[threading.Event, list[threading.Thread]]:
    """The two daemon threads, and the event that stops them."""
    inbox, stop = Inbox(), threading.Event()
    receiver = Receiver(inbox, key=key, socket=lambda: Socket(url=url))
    receiving = threading.Thread(
        target=receiver.run, args=(stop,), name="tree-receiver", daemon=True
    )
    writing = threading.Thread(
        target=Writer(inbox, store).run, args=(stop, receiving), name="tree-writer", daemon=True
    )
    threads = [receiving, writing]
    for thread in threads:
        thread.start()
    return stop, threads
