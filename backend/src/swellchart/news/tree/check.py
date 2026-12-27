"""`swellchart-data news tree-check`: listens for a while and says what arrives: field names,
counts, delays and how pings are answered. It prints no text of any item and writes nothing to
the database."""

from __future__ import annotations

import json
import re
import statistics
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from swellchart.news.tree.stream import Socket, TreeError

_NAME = re.compile(r"[^A-Za-z0-9_.-]")
_STATUS = re.compile(r"^/([A-Za-z0-9_]{1,50})/status/(\d{1,20})$")
_X_HOSTS = frozenset({"twitter.com", "x.com", "www.twitter.com", "www.x.com"})
_X_EPOCH_MS = 1288834974657
_SAMPLE = 300  # messages kept at most in a sample file


def _safe(value: Any, limit: int = 40) -> str:
    """A name from the other side, safe to print."""
    return _NAME.sub("?", str(value))[:limit]


def _shape(message: dict[str, Any]) -> str:
    parts = []
    for key, value in sorted(message.items()):
        name = f"{_safe(key)}:{type(value).__name__}"
        if isinstance(value, dict):
            name += "{" + ",".join(_safe(k) for k in sorted(value)) + "}"
        parts.append(name)
    return " ".join(parts[:30])


def _spread(values: Sequence[float], unit: str = "s") -> str:
    if not values:
        return "none"
    ordered = sorted(values)
    return (
        f"min {ordered[0]:.1f}{unit}, median {statistics.median(ordered):.1f}{unit}, "
        f"90% {ordered[int(0.9 * (len(ordered) - 1))]:.1f}{unit}, max {ordered[-1]:.1f}{unit} "
        f"(of {len(ordered)})"
    )


@dataclass
class Seen:
    messages: int = 0
    other: int = 0  # not a JSON object
    shapes: Counter[str] = field(default_factory=Counter)
    groups: Counter[str] = field(default_factory=Counter)  # source | type | link host
    flags: Counter[str] = field(default_factory=Counter)
    handles: Counter[str] = field(default_factory=Counter)
    ids: Counter[str] = field(default_factory=Counter)
    delays: list[float] = field(default_factory=list)  # arrival minus Tree's time
    post_delays: list[float] = field(default_factory=list)  # arrival minus the post's own
    lengths: dict[str, list[float]] = field(default_factory=dict)

    def take(self, raw: str | bytes, now: float) -> None:
        self.messages += 1
        try:
            message = json.loads(raw)
        except (ValueError, RecursionError):
            message = None
        if not isinstance(message, dict):
            self.other += 1
            return
        self.shapes[_shape(message)] += 1
        link = message.get("link") or message.get("url")
        host = "-"
        if isinstance(link, str):
            try:
                parts = urlsplit(link)
                host = parts.hostname or "-"
                if host in _X_HOSTS and (found := _STATUS.match(parts.path)):
                    self.handles[found[1].lower()] += 1
                    posted = (int(found[2]) >> 22) + _X_EPOCH_MS
                    self.post_delays.append(now - posted / 1000)
                    host = "x.com"
            except ValueError:
                host = "unreadable"
        self.groups[
            f"source={_safe(message.get('source', '-'))} type={_safe(message.get('type', '-'))} "
            f"link={_safe(host)}"
        ] += 1
        info = message.get("info")
        if isinstance(info, dict):
            self.flags.update(f"{_safe(k)}" for k, v in info.items() if v is True)
        for name in ("title", "body", "en"):
            if isinstance(value := message.get(name), str):
                self.lengths.setdefault(name, []).append(len(value))
        if isinstance(sent := message.get("time"), int | float):
            self.delays.append(now - sent / 1000)
        if isinstance(ident := message.get("_id") or message.get("id"), str):
            self.ids[ident] += 1


def _report(seen: Seen, socket: Socket, out: Callable[[str], None]) -> None:
    out(f"messages: {seen.messages}, not a JSON object: {seen.other}")
    out(f"same id more than once: {sum(n - 1 for n in seen.ids.values() if n > 1)}")
    for title, counter, limit in (
        ("shapes (field:type)", seen.shapes, 12),
        ("by source, type and link host", seen.groups, 60),
        ("flags that are true in `info`", seen.flags, 10),
        ("accounts of X links", seen.handles, 150),
    ):
        out(f"{title}: {len(counter)}")
        for name, count in counter.most_common(limit):
            out(f"  {count:5d}  {name}")
    for name, values in seen.lengths.items():
        out(f"length of {name}: {_spread(values, '')}")
    out(f"delay after Tree's time: {_spread(seen.delays)}")
    out(f"delay after the post's own time: {_spread(seen.post_delays)}")
    out(f"ping round trip: {_spread([1000 * r for r in socket.round_trips], 'ms')}")


def run_check(
    minutes: float,
    *,
    key: str | None,
    sample: Path | None,
    socket: Socket | None = None,
    out: Callable[[str], None] = print,
    clock: Callable[[], float] = time.monotonic,
    wall: Callable[[], float] = time.time,
) -> int:
    """0: items arrived. 1: the connection failed, or nothing came."""
    socket = socket or Socket()
    socket.measure = True
    seen = Seen()
    kept: list[str] = []
    failed: TreeError | None = None
    out(f"listening for {minutes:g} min from {datetime.fromtimestamp(wall(), UTC):%H:%M:%S}Z, "
        f"{'with' if key else 'without'} a key")  # fmt: skip
    start = clock()
    try:
        socket.open(key)
        out(f"connected in {clock() - start:.2f}s")
        end = clock() + 60 * minutes
        first = True
        while clock() < end:
            raw = socket.receive(1.0)
            if raw is None:
                continue
            if first:
                out(f"first message after {clock() - start:.0f}s")
                first = False
            seen.take(raw, wall())
            text = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
            # An answer to the login could hold the key.
            if sample is not None and len(kept) < _SAMPLE and not (key and key in text):
                kept.append(json.dumps({"at": wall(), "raw": text}))
    except TreeError as error:
        failed = error
    finally:
        socket.close()
    if failed is not None:
        out(f"connection ended after {clock() - start:.0f}s: {failed}")
    _report(seen, socket, out)
    if sample is not None:
        sample.write_text("".join(f"{line}\n" for line in kept), encoding="utf-8")
        out(f"{len(kept)} raw messages written to {sample}")
    return 0 if seen.messages > seen.other and failed is None else 1
