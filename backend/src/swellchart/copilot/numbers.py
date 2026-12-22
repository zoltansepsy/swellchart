"""The copilot's number check (spec: AI copilot): every price, ratio and percentage in an answer
must match a value of this turn's tool results, allowing for rounding.

Dates, times, timeframes (4h), durations, cited ids, index names (S&P 500) and wave labels are not
numbers to check: they are masked or skipped. Everything else that could be a figure is checked,
so an ambiguous form ("1:10", "2050", "x2") counts as one. Pure functions, no I/O.

Numbers written out in words are not read.
"""

from __future__ import annotations

import math
import re
import unicodedata
from bisect import bisect_left, bisect_right, insort
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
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
# Not the start of a longer number: "December 95,000" is not the 95th of December.
_DAY = r"\d{1,2}(?:st|nd|rd|th)?(?!\d|[,.]\d| \d{3})"
_YEAR = r"(?:19|20)\d{2}(?!\d|[,.]\d)"
_TZ = r"(?:\s?(?:UTC|GMT|Z\b))"
_I = re.IGNORECASE
# Applied in this order; each match becomes spaces, so later offsets stay valid. Every repetition
# is bounded, so no input makes a pattern take quadratic time.
_MASKS: tuple[re.Pattern[str], ...] = (
    re.compile(r"https?://\S+", _I),
    # The id of a citation, when the brackets hold nothing but ids.
    re.compile(
        r"\[(?:gap|plan|fvg)s? ?#?\d{1,9}(?:(?:, ?| and )(?:(?:gap|plan|fvg) )?#?\d{1,9}){0,20}\]",
        _I,
    ),
    # Scenario ids.
    re.compile(r"\b[a-z0-9]{1,20}(?:-[a-z0-9]{1,20}){0,5}-(?:1m|15m|1h|4h|1d|1w)-\d{6}\b", _I),
    # Instrument keys. The venue starts with a letter: "long@97,250" is a price.
    re.compile(r"\b[A-Za-z0-9._]{1,32}@[a-z][a-z0-9-]{0,32}\b", _I),
    # Index names that hold a number.
    re.compile(r"\b(?:S&P|SPX?|Nasdaq)[ -]?(?:500|100|400|600)(?!\d|[,.]\d)", _I),
    re.compile(
        r"\b(?:US500|US100|US30|NAS100|Dow(?: Jones)? 30|Russell 2000|FTSE 100|DAX 40|"
        r"Nikkei 225|(?:Euro )?Stoxx 50)(?!\d|[,.]\d)",
        _I,
    ),
    # ISO dates and date-times, then slashed and dotted dates.
    re.compile(
        r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?"
        r"(?:Z|[+-]\d{2}:?\d{2})?)?(?!\d)",
        _I,
    ),
    re.compile(r"(?<![\d.,])\d{1,4}[/.]\d{1,2}[/.]\d{2,4}(?!\d|,\d)"),
    # Month-name dates: case-sensitive, so "may 5" in a sentence is not one.
    re.compile(rf"\b{_MONTH} {{1,3}}{_DAY}(?:,? {{1,3}}{_YEAR})?"),
    re.compile(
        rf"(?<![\d.,$€£])\b\d{{1,2}}(?:st|nd|rd|th)? {{1,3}}{_MONTH}(?![A-Za-z])"
        rf"(?:,? {{1,3}}{_YEAR})?"
    ),
    re.compile(rf"\b{_MONTH} {{1,3}}{_YEAR}"),
    re.compile(rf"\bQ[1-4] {{1,3}}{_YEAR}"),
    # Times. "1:10" is a time only with a zone or am/pm: otherwise it is a ratio.
    re.compile(
        rf"(?<![\d.,:])(?:(?!1:)\d{{1,2}}:[0-5]\d(?::[0-5]\d)?|"
        rf"1:[0-5]\d(?::[0-5]\d)?(?=\s?(?:UTC|GMT|Z\b|[ap]\.?m)))"
        rf"(?!\d|\.\d)(?:\s?[ap]\.?m\.?)?{_TZ}?",
        _I,
    ),
    re.compile(r"(?<![\d.,])\b\d{1,2}\s?[ap]\.?m\.?(?![a-z])", _I),
    re.compile(r"\bUTC\s?[+-]\s?\d{1,2}(?!\d|[,.]\d)", _I),
    # Durations and timeframes: at most three digits, and never money.
    re.compile(
        r"(?<![\w.,$€£])(?<![$€£] )\d{1,3}(?:\.\d{1,2})?[\s-]?"
        r"(?:min(?:ute)?s?|h(?:ou)?rs?|hours?|h|d(?:ays?)?|w(?:ee)?ks?|weeks?|w|mo(?:nth)?s?|"
        r"y(?:ea)?rs?|years?|y|bars?|candles?|sec(?:ond)?s?|s|sessions?)(?![A-Za-z])",
        _I,
    ),
    # Lowercase m is minutes only for a timeframe's number; "7m" and "$5m" are millions.
    re.compile(r"(?<![\w.,$€£])(?<![$€£] )(?:1|3|5|10|15|30|45|60|90|120|240)[\s-]?m(?![A-Za-z])"),
    # Ordinals and versions.
    re.compile(r"(?<![\d.,])\b\d{1,4}(?:st|nd|rd|th)\b", _I),
    re.compile(r"\bv\d{1,3}(?:\.\d{1,4}){1,3}\b", _I),
    re.compile(r"\b(?:version|engine) \d{1,3}(?:\.\d{1,4}){0,3}(?!\d|[,.]\d)", _I),
    # Markdown list markers.
    re.compile(r"(?m)^[ \t]{0,8}\d{1,2}[.)](?=\s)"),
)

_PLAIN = r"\d{1,3}(?:\.\d+)?"  # a side of a ratio: a longer number is a price
# Each pattern's group 1 is the value of a ratio: "2.5:1", "1:2.5", "R:R of 4".
_RATIOS: tuple[re.Pattern[str], ...] = (
    re.compile(rf"(?<![\w.:])(?<!\d,)({_PLAIN})\s?:\s?1(?!\d|[.,]\d|:)"),
    re.compile(rf"(?<![\w.:])(?<!\d,)1\s?:\s?({_PLAIN})(?!\d|:|[.,]\d| \d{{3}})"),
    re.compile(
        r"(?:\bR ?: ?R|\bR/R|\bRR|\brisk[ /:-]{1,3}(?:to[ -])?reward|"
        r"\breward[ /:-]{1,3}(?:to[ -])?risk)(?![A-Za-z])"
        r"(?: {1,3}(?:ratio|of|is|at|about|around)){0,3} {0,3}[:=]? {0,3}"
        r"(\d{1,4}(?:\.\d{1,4})?)(?![\d:]|[.,]\d)",
        _I,
    ),
)
_NUMBER = re.compile(
    r"(?<!\d)(?<!\d[.,])"
    r"(?:(?P<cur>(?:US)?\$|[€£¥₿]|(?<![A-Za-z])(?:USDT|USDC|USD|EUR|GBP)) ?"
    r"|(?P<times>(?<![A-Za-z0-9])[x×](?=\.?\d)))?"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?!\d)(?:\.\d+)?|\d{2,3}(?: \d{3})+(?![\d%])(?:\.\d+)?|"
    r"\d+,\d+|\d+(?:\.\d+)?|(?<![A-Za-z])\.\d+)"
    r"(?P<scale>(?: ?(?:k|K|M|bn)|m|B|mn|mm|mil|tn)(?![A-Za-z])|"
    r" ?(?:thousand|million|billion|trillion|grand)\b)?"
    r"(?P<unit> ?(?:%|percentage[ -]?points?\b|per[ -]?cent(?:age)?\b|pct\b|pp\b|bps\b|bp\b|"
    r"basis[ -]points?\b|×|x(?![A-Za-z])|X(?![A-Za-z])|R(?![A-Za-z])|-fold\b))?"
    r"(?P<money> ?(?i:USDT|USDC|USD|EUR|GBP|JPY|BTC|ETH|dollars?|bucks|euros?|points?|pts?)"
    r"(?![A-Za-z])| ?[$€£](?! ?\d))?"
)
_SCALES = {
    "k": 1e3,
    "thousand": 1e3,
    "grand": 1e3,
    "m": 1e6,
    "mn": 1e6,
    "mm": 1e6,
    "mil": 1e6,
    "million": 1e6,
    "b": 1e9,
    "bn": 1e9,
    "billion": 1e9,
    "tn": 1e12,
    "trillion": 1e12,
}
# A four-digit number from 1990 to 2100 is a year only where the words around it say so.
_YEAR_BEFORE = re.compile(r"\b(?:in|since|during|early|late|mid|year)[ -]$", _I)
_YEAR_AFTER = re.compile(r"[ -](?:cycle|halving)\b", _I)
# What joins the two ends of a range, which share a unit: "$93-95k", "61.8 to 78.6%".
_RANGE = re.compile(r" {0,3}(?:-{1,2}|to|through) {0,3}", _I)
_AND = re.compile(r" {1,3}and {1,3}", _I)
_BETWEEN = re.compile(r"\bbetween [$€£]?$", _I)
_GROUPING = "    '’_"  # thousands separators when digits surround them


@dataclass(frozen=True)
class NumberToken:
    text: str  # the full matched text, e.g. "$95,432.5", "62 %", "2.5R", "1:2.5"
    start: int
    end: int
    kind: Kind
    value: float  # absolute value in display units (62 for "62%")
    quantum: float  # one unit of the last shown digit, scaled


def _normalize(text: str) -> tuple[str, list[int]]:
    """`text` in the plain forms the patterns know (ASCII digits, spaces and dashes, no invisible
    characters), and for each of its characters the index in `text` it came from."""
    out: list[str] = []
    origin: list[int] = []
    for i, c in enumerate(text):
        if c.isascii():
            plain = c
            if c in "'_" and _grouping_at(text, i):
                plain = ","
        else:
            category = unicodedata.category(c)
            if category == "Cf":  # zero-width and soft hyphens
                continue
            if c in _GROUPING and _grouping_at(text, i):
                plain = ","
            elif category == "Zs":
                plain = " "
            elif category == "Pd" or c == "−":
                plain = "-"
            elif category == "No":  # a superscript is not a digit of the number before it
                plain = c
            else:
                plain = unicodedata.normalize("NFKC", c)
        for char in plain:
            out.append(char)
            origin.append(i)
    return "".join(out), origin


def _grouping_at(text: str, i: int) -> bool:
    after = text[i + 1 : i + 5]
    return (
        i > 0
        and text[i - 1].isdigit()
        and len(after) >= 3
        and after[:3].isdigit()
        and not after[3:4].isdigit()
    )


def mask(text: str) -> str:
    """`text` with everything that is not a price, ratio or percentage blanked, same length."""
    for pattern in _MASKS:
        text = pattern.sub(lambda m: " " * len(m.group()), text)
    return text


def _decimals(num: str) -> int:
    return len(num.partition(".")[2])


@dataclass(frozen=True)
class _Found:
    start: int
    end: int
    num: str  # digits and the decimal point only
    scale: float
    unit: str
    money: bool  # written with a currency

    @property
    def plain_count(self) -> bool:
        """A bare small integer: a count, rank, list position or wave label."""
        return (
            not (self.money or self.unit or self.scale != 1 or "." in self.num)
            and float(self.num) < 100
        )


_THOUSANDS = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?")


def _digits(num: str) -> str:
    """The number as `float` reads it. A comma that does not group thousands is a decimal comma
    ("62,5%")."""
    if "," in num and not _THOUSANDS.fullmatch(num):
        return num.replace(",", ".")
    return num.replace(",", "").replace(" ", "")


def _found(m: re.Match[str]) -> _Found:
    scale_name = (m["scale"] or "").strip()
    unit = (m["unit"] or "").strip()
    if m["times"]:
        unit = "x"
    return _Found(
        m.start(),
        m.end(),
        _digits(m["num"]),
        _SCALES[scale_name.lower()] if scale_name else 1.0,
        unit,
        bool(m["cur"] or m["money"]),
    )


def _share_units(masked: str, found: list[_Found]) -> None:
    """Gives the first end of a range the scale and unit written only after the second."""
    for i in range(len(found) - 2, -1, -1):
        first, second = found[i], found[i + 1]
        between = masked[first.end : second.start]
        joined = _RANGE.fullmatch(between) or (
            _AND.fullmatch(between)
            and _BETWEEN.search(masked[max(first.start - 10, 0) : first.start])
        )
        if not joined:
            continue
        low, high = float(first.num), float(second.num)
        if not (low < 1000 and high and 0.1 <= low / high <= 10):
            continue
        if first.scale == 1 and second.scale != 1:
            found[i] = first = replace(first, scale=second.scale)
        if not first.unit and second.unit:
            found[i] = first = replace(first, unit=second.unit)
        if not first.money and second.money:
            found[i] = replace(first, money=True)


def _is_year(masked: str, f: _Found) -> bool:
    if f.unit or f.scale != 1 or len(f.num) != 4 or "." in f.num:
        return False
    written = masked[f.start : f.end].removesuffix(" BTC").removesuffix(" ETH")  # "in 2025 BTC"
    if not 1990 <= int(f.num) <= 2100 or written != f.num:
        return False
    before = masked[max(f.start - 10, 0) : f.start]
    return bool(_YEAR_BEFORE.search(before) or _YEAR_AFTER.match(masked, f.end))


def _kind(f: _Found) -> tuple[Kind, float, float]:
    value = float(f.num) * f.scale
    quantum = 10.0 ** -_decimals(f.num) * f.scale
    unit = f.unit.lower()
    if unit in ("bp", "bps") or unit.startswith("basis"):
        return "percent", value / 100, quantum / 100
    if unit == "%" or unit.startswith(("per", "pct", "pp")):
        return "percent", value, quantum
    if unit:
        return "ratio", value, quantum
    return ("price" if f.money else "number"), value, quantum


def extract(text: str, *, counts: bool = False) -> list[NumberToken]:
    """The prices, ratios, percentages and other figures of a text, in order. With `counts`, the
    bare small integers too."""
    normal, origin = _normalize(text)
    masked = mask(normal)

    def token(start: int, end: int, kind: Kind, value: float, quantum: float) -> NumberToken:
        a, b = origin[start], origin[end - 1] + 1
        return NumberToken(text[a:b], a, b, kind, value, quantum)

    out: list[NumberToken] = []
    taken = bytearray(len(masked))
    for index, pattern in enumerate(_RATIOS):
        for m in pattern.finditer(masked):
            # "R:R of 4" is only the 4; "1:4" is all of it.
            start, end = m.span(1) if index == 2 else m.span()
            if any(taken[start:end]):
                continue
            taken[start:end] = b"\x01" * (end - start)
            num = m.group(1)
            out.append(token(start, end, "ratio", float(num), 10.0 ** -_decimals(num)))

    found = [_found(m) for m in _NUMBER.finditer(masked)]
    found = [f for f in found if not any(taken[f.start : f.end])]
    _share_units(masked, found)
    for f in found:
        if not counts and (f.plain_count or _is_year(masked, f)):
            continue
        out.append(token(f.start, f.end, *_kind(f)))
    out.sort(key=lambda t: t.start)
    return out


class NumberPool:
    """The values an answer may quote, by what they can support: any figure, a ratio, or a
    percentage. A whole number from a tool result (a rank, a count, an id) is not a ratio or a
    fraction."""

    def __init__(self) -> None:
        self._values: list[float] = []
        self._ratios: list[float] = []
        self._percents: list[float] = []  # in percent units: 62 for 62 %

    def add(self, value: float) -> None:
        if not math.isfinite(value):
            return
        size = abs(float(value))
        insort(self._values, size)
        if isinstance(value, float):
            insort(self._ratios, size)
            insort(self._percents, size * 100)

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

    def add_text(self, text: str, *, counts: bool = False) -> None:
        for token in extract(text, counts=counts):
            if token.kind == "percent":
                insort(self._percents, token.value)
                insort(self._values, token.value / 100)
                continue
            insort(self._values, token.value)
            insort(self._ratios, token.value)
            if token.quantum < 1:  # a decimal can be a fraction
                insort(self._percents, token.value * 100)

    def copy(self) -> NumberPool:
        pool = NumberPool()
        pool._values = list(self._values)
        pool._ratios = list(self._ratios)
        pool._percents = list(self._percents)
        return pool

    def has_between(
        self, lo: float, hi: float, *, kind: Kind = "number", hi_open: bool = False
    ) -> bool:
        values = {"ratio": self._ratios, "percent": self._percents}.get(kind, self._values)
        at = bisect_left(values, lo)
        end = (bisect_left if hi_open else bisect_right)(values, hi)
        return at < end

    def supports(self, value: float) -> bool:
        """Whether a tool argument of this value came from the pool: exactly for a small one, to
        rounding for one of 100 or more."""
        size = abs(value)
        slack = size * (_RELATIVE if size >= _RELATIVE_FROM else _EPS)
        return self.has_between(size - slack, size + slack)


def matches(token: NumberToken, pool: NumberPool) -> bool:
    """A pool value of the token's kind that rounds or truncates to it at its precision."""
    x, q = token.value, token.quantum
    lo, hi = x - q / 2 * (1 + _EPS), x + q * (1 - _EPS)
    if pool.has_between(lo, hi, kind=token.kind, hi_open=True):
        return True
    if token.kind in ("price", "number") and x >= _RELATIVE_FROM:
        return pool.has_between(x / (1 + _RELATIVE), x / (1 - _RELATIVE))
    return False


def check(text: str, pool: NumberPool) -> list[NumberToken]:
    """The tokens of `text` that no pool value supports, in order."""
    return [t for t in extract(text) if not matches(t, pool)]


def strip(text: str, failures: Sequence[NumberToken]) -> str:
    for token in sorted(failures, key=lambda t: t.start, reverse=True):
        text = text[: token.start] + REMOVED + text[token.end :]
    return text
