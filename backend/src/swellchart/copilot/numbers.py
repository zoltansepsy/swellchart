"""The copilot's number check (spec: AI copilot): every price, ratio and percentage in an answer
must match a value of this turn's tool results, allowing for rounding.

Dates, times, timeframes (4h), durations, ids and wave labels are not numbers to check: they are
masked first. Pure functions, no I/O.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

Kind = Literal["percent", "ratio", "price", "number"]

REMOVED = "[removed]"

_EPS = 1e-9
_RELATIVE = 0.0005  # prices and plain numbers of 100 or more may be 0.05 % off
_RELATIVE_FROM = 100.0

_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
    r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
)
_I = re.IGNORECASE
# Applied in this order; each match becomes spaces, so later offsets stay valid.
_MASKS: tuple[re.Pattern[str], ...] = (
    re.compile(r"https?://\S+", _I),
    # Bracketed citations.
    re.compile(r"\[(?:scenario|gap|plan|fvg)s?\b[^\]\n]{0,160}\]", _I),
    # Scenario ids.
    re.compile(r"\b[a-z0-9]+(?:-[a-z0-9]+)*-(?:1m|15m|1h|4h|1d|1w)-\d{6}\b", _I),
    # Instrument keys.
    re.compile(r"\b[A-Za-z0-9._]+@[a-z0-9-]+\b", _I),
    # ISO dates and date-times, then slashed and dotted dates.
    re.compile(
        r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?\b",
        _I,
    ),
    re.compile(r"\b\d{1,4}[/.]\d{1,2}[/.]\d{2,4}\b"),
    # Month-name dates: case-sensitive, so "may 5" in a sentence is not one.
    re.compile(rf"\b{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?\b"),
    re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}(?:,?\s+\d{{4}})?\b"),
    re.compile(rf"\b{_MONTH}\s+\d{{4}}\b"),
    re.compile(r"\bQ[1-4]\s+\d{4}\b"),
    # Times.
    re.compile(
        r"\b\d{1,2}:[0-5]\d(?::[0-5]\d)?(?!\.\d)(?:\s?[ap]\.?m\.?)?(?:\s?(?:UTC|GMT|Z))?", _I
    ),
    re.compile(r"\b\d{1,2}\s?[ap]\.?m\.?(?![a-z])", _I),
    re.compile(r"\bUTC\s?[+-]\s?\d{1,2}\b", _I),
    # Durations and timeframes. Lowercase m is minutes, uppercase M millions.
    re.compile(
        r"(?<![\w.])\d+(?:\.\d+)?[\s-]?(?:min(?:ute)?s?|h(?:ou)?rs?|hours?|h|d(?:ays?)?|"
        r"w(?:ee)?ks?|weeks?|w|mo(?:nth)?s?|y(?:ea)?rs?|years?|y|bars?|candles?|sec(?:ond)?s?|"
        r"s|sessions?)(?![A-Za-z])",
        _I,
    ),
    re.compile(r"(?<![\w.])\d+(?:\.\d+)?[\s-]?m(?![A-Za-z])"),
    # Ordinals and versions.
    re.compile(r"\b\d+(?:st|nd|rd|th)\b", _I),
    re.compile(r"\bv\d+(?:\.\d+)+\b", _I),
    re.compile(r"\b(?:version|engine)\s+\d+(?:\.\d+)*\b", _I),
    # Id references: "#12", "gap 4512", "gaps 4512 and 4513". Not "gap 4512, 95,000 wide".
    re.compile(r"#\d+"),
    re.compile(
        r"\b(?:gap|plan|scenario|id|no\.)s?\s*#?\s*\d+(?!\d|[,.]\d)"
        r"(?:\s*(?:,|and|&|or)\s*#?\d+(?!\d|[,.]\d))*",
        _I,
    ),
    # Markdown list markers.
    re.compile(r"(?m)^\s*\d+[.)](?=\s)"),
)

# "2.5:1" and "1:2.5". A two-digit second part ("1:25") was already masked as a time.
_RATIOS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?<![\w.:])(\d+(?:\.\d+)?)\s?:\s?1(?!\d|\.\d|:)"),
    re.compile(r"(?<![\w.:])1\s?:\s?(\d+(?:\.\d+)?)(?![\d:])"),
)
_NUMBER = re.compile(
    r"(?<![\w.,])"
    r"(?:(?P<cur>[$€£])\s?)?"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
    r"(?P<scale>\s?(?:k|K|M|bn)(?![A-Za-z])|\s(?:thousand|million|billion)\b)?"
    r"(?P<unit>\s?(?:%|percent\b|pct\b|bps\b|bp\b|×|x(?![A-Za-z])|X(?![A-Za-z])|R(?![A-Za-z])))?"
)
_SCALES = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "bn": 1e9, "billion": 1e9}


@dataclass(frozen=True)
class NumberToken:
    text: str  # the full matched text, e.g. "$95,432.5", "62 %", "2.5R", "1:2.5"
    start: int
    end: int
    kind: Kind
    value: float  # absolute value in display units (62 for "62%")
    quantum: float  # one unit of the last shown digit, scaled


def mask(text: str) -> str:
    """`text` with everything that is not a price, ratio or percentage blanked, same length."""
    for pattern in _MASKS:
        text = pattern.sub(lambda m: " " * len(m.group()), text)
    return text


def _decimals(num: str) -> int:
    return len(num.partition(".")[2])


def _number_token(text: str, m: re.Match[str]) -> NumberToken | None:
    """The token of a number match, or None when it is not a figure to check."""
    after = text[m.end() : m.end() + 1]
    if after and (after.isalnum() or after in "_@"):
        return None
    num = m["num"].replace(",", "")
    decimals = _decimals(num)
    scale_name = (m["scale"] or "").strip()
    scale = _SCALES[scale_name.lower()] if scale_name else 1.0
    unit = (m["unit"] or "").strip()
    value = float(num) * scale
    quantum = 10.0**-decimals * scale
    kind: Kind
    if unit in ("%", "percent", "pct"):
        kind = "percent"
    elif unit in ("bp", "bps"):
        kind, value, quantum = "percent", value / 100, quantum / 100
    elif unit:
        kind = "ratio"
    elif m["cur"]:
        kind = "price"
    else:
        kind = "number"
        if not decimals and not scale_name:
            # Counts, ranks, list positions and wave labels; and years.
            if value < 100:
                return None
            if len(m["num"]) == 4 and "," not in m["num"] and 1990 <= value <= 2100:
                return None
    return NumberToken(m.group(), m.start(), m.end(), kind, value, quantum)


def extract(text: str) -> list[NumberToken]:
    """The prices, ratios, percentages and other figures of a text, in order."""
    masked = mask(text)
    found: list[NumberToken] = []
    for pattern in _RATIOS:
        for m in pattern.finditer(masked):
            num = m.group(1)
            found.append(
                NumberToken(
                    text[m.start() : m.end()],
                    m.start(),
                    m.end(),
                    "ratio",
                    float(num),
                    10.0 ** -_decimals(num),
                )
            )
    taken = [(t.start, t.end) for t in found]
    for m in _NUMBER.finditer(masked):
        if any(m.start() < end and start < m.end() for start, end in taken):
            continue
        token = _number_token(masked, m)
        if token is not None:
            found.append(token)
    found.sort(key=lambda t: t.start)
    return found


class NumberPool:
    """The values an answer may quote, sorted on demand."""

    def __init__(self) -> None:
        self._values: list[float] = []
        self._sorted = True

    def add(self, value: float) -> None:
        if not math.isfinite(value):
            return
        self._values.append(abs(float(value)))
        self._sorted = False

    def add_json(self, data: object) -> None:
        if isinstance(data, bool):
            return
        if isinstance(data, int | float):
            self.add(data)
        elif isinstance(data, str):
            self.add_text(data)
        elif isinstance(data, Mapping):
            for value in data.values():
                self.add_json(value)
        elif isinstance(data, list | tuple):
            for value in data:
                self.add_json(value)

    def add_text(self, text: str) -> None:
        for token in extract(text):
            self.add(token.value)
            if token.kind == "percent":
                self.add(token.value / 100)

    def has_between(self, lo: float, hi: float, *, hi_open: bool = False) -> bool:
        if not self._sorted:
            self._values.sort()
            self._sorted = True
        at = bisect_left(self._values, lo)
        end = (bisect_left if hi_open else bisect_right)(self._values, hi)
        return at < end


def _within(pool: NumberPool, x: float, quantum: float) -> bool:
    """A pool value that rounds or truncates to `x` at `quantum`."""
    return pool.has_between(
        x - quantum / 2 * (1 + _EPS), x + quantum * (1 - _EPS), hi_open=True
    )


def matches(token: NumberToken, pool: NumberPool) -> bool:
    x, q = token.value, token.quantum
    if _within(pool, x, q):
        return True
    if token.kind == "percent":
        return _within(pool, x / 100, q / 100)  # the tool gave a fraction
    if token.kind != "ratio" and x >= _RELATIVE_FROM:
        return pool.has_between(x / (1 + _RELATIVE), x / (1 - _RELATIVE))
    return False


def check(text: str, pool: NumberPool) -> list[NumberToken]:
    """The tokens of `text` that no pool value supports, in order."""
    return [t for t in extract(text) if not matches(t, pool)]


def strip(text: str, failures: Sequence[NumberToken]) -> str:
    for token in sorted(failures, key=lambda t: t.start, reverse=True):
        text = text[: token.start] + REMOVED + text[token.end :]
    return text
