"""The copilot's number check (spec: AI copilot): every price, ratio and percentage in an answer
must match a value of this turn's tool results, allowing for rounding.

A figure is found by its digits, then read with what stands on either side of it: a scale, unit,
currency or ratio word, past markup and brackets. Dates, times, durations and cited ids are masked
only where nothing of that sort stands next to their digits; scenario ids, index names (S&P 500),
wave labels and years are not figures. An ambiguous form ("1:10", "x2", "2050") counts as one.
Pure functions, no I/O.

A safety net for ordinary wording, not a proof: numbers written as words are not read.
"""

from __future__ import annotations

import math
import re
import unicodedata
from bisect import bisect_left, bisect_right, insort
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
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
# A masked match becomes spaces, so later offsets stay valid. Every repetition is bounded, so no
# input makes a pattern take quadratic time.
# What is never a figure, whatever stands next to it.
_SCENARIO_ID = re.compile(
    r"\b[a-z0-9]{1,20}(?:-[a-z0-9]{1,20}){0,5}-(?:1m|15m|1h|4h|1d|1w)-\d{6}\b", _I
)
_IDENTITIES: tuple[re.Pattern[str], ...] = (
    re.compile(r"https?://\S+", _I),
    _SCENARIO_ID,
    # Instrument keys. The venue starts with a letter: "long@97,250" is a price.
    re.compile(r"\b[A-Za-z0-9._]{1,32}@[a-z][a-z0-9-]{0,32}\b", _I),
    # Index names that hold a number.
    re.compile(r"\b(?:S&P|SPX?|Nasdaq)[ -]?(?:500|100|400|600)(?!\d|[,.]\d)", _I),
    re.compile(
        r"\b(?:US500|US100|US30|NAS100|Dow(?: Jones)? 30|Russell 2000|FTSE 100|DAX 40|"
        r"Nikkei 225|(?:Euro )?Stoxx 50)(?!\d|[,.]\d)",
        _I,
    ),
    # Ordinals and versions.
    re.compile(r"(?<![\d.,])\b\d{1,4}(?:st|nd|rd|th)\b", _I),
    re.compile(r"\bv\d{1,3}(?:\.\d{1,4}){1,3}\b", _I),
    re.compile(r"\b(?:version|engine) \d{1,3}(?:\.\d{1,4}){0,3}(?!\d|[,.]\d)", _I),
    # Markdown list markers.
    re.compile(r"(?m)^[ \t]{0,8}\d{1,2}[.)](?=\s)"),
)
# What only looks like something else when no scale, unit, currency or ratio word is next to it.
_LOOKALIKES: tuple[re.Pattern[str], ...] = (
    # The id of a citation, when the brackets hold nothing but ids.
    re.compile(
        r"\[(?:gap|plan|fvg)s? ?#?\d{1,9}(?:(?:, ?| and )(?:(?:gap|plan|fvg) )?#?\d{1,9}){0,20}\]",
        _I,
    ),
    # ISO dates and date-times, then slashed and dotted dates.
    re.compile(
        r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?"
        r"(?:Z|[+-]\d{2}:?\d{2})?)?(?!\d)",
        _I,
    ),
    re.compile(r"(?<![\d.,])\d{1,4}[/.]\d{1,2}[/.]\d{2,4}(?!\d|,\d)"),
    # Month-name dates and day ranges ("Dec 20-22, 2026"): case-sensitive, so "may 5" in a
    # sentence is not one.
    re.compile(rf"\b{_MONTH} {{1,3}}\d{{1,2}} ?- ?{_DAY}(?:,? {{1,3}}{_YEAR})?"),
    re.compile(rf"(?<![\d.,$€£])\b\d{{1,2}} ?- ?\d{{1,2}} {{1,3}}{_MONTH}(?![A-Za-z])"),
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
    # Durations and timeframes: at most three digits.
    re.compile(
        r"(?<![\w.,$€£])\d{1,3}(?:\.\d{1,2})?[\s-]?"
        r"(?:min(?:ute)?s?|h(?:ou)?rs?|hours?|h|d(?:ays?)?|w(?:ee)?ks?|weeks?|w|mo(?:nth)?s?|"
        r"y(?:ea)?rs?|years?|y|bars?|candles?|sec(?:ond)?s?|s|sessions?)(?![A-Za-z])",
        _I,
    ),
    # Lowercase m is minutes only for a timeframe's number; "7m" is millions.
    re.compile(r"(?<![\w.,$€£])(?:1|3|5|10|15|30|45|60|90|120|240)[\s-]?m(?![A-Za-z])"),
)

_PLAIN = r"\d{1,3}(?:\.\d+)?"  # a side of a ratio: a longer number is a price
_NOT_A_NUMBER_AFTER = r"(?!\d|[.,]\d| \d{3})"
# Each pattern's group 1 is the value of a ratio: "2.5:1", "1:2.5", "4 to 1", "leverage of 20".
# Markdown marks are spaces to them.
_RATIO_TO_ONE = re.compile(
    rf"(?<![\w.,:])({_PLAIN}) {{0,4}}(?:- ?to ?- ?| to )1(?!\d|[.,]\d| ?k\b| \d)", _I
)
_RATIOS: tuple[re.Pattern[str], ...] = (
    re.compile(rf"(?<![\w.:])(?<!\d,)({_PLAIN}) {{0,4}}: {{0,4}}1(?!\d|[.,]\d|:)"),
    re.compile(rf"(?<![\w.:])(?<!\d,)1 {{0,4}}: {{0,4}}({_PLAIN})(?!:){_NOT_A_NUMBER_AFTER}"),
    _RATIO_TO_ONE,
    re.compile(rf"(?<![\w.,:])1-to-({_PLAIN}){_NOT_A_NUMBER_AFTER}", _I),
)
# A word before the number that makes it a ratio: only the number is the token.
_RATIO_WORD = re.compile(
    r"(?:\bR ?: ?R|\bR/R|\bRRR?|\brisk[ /:-]{1,3}(?:to[ -])?reward|"
    r"\breward[ /:-]{1,3}(?:to[ -])?risk|\bR[ -]multiple|\bleveraged?)(?![A-Za-z])"
    r"(?: {1,3}(?:ratio|of|is|at|about|around|up to)){0,3}[ (\[]{0,4}[:=|]?[ (\[]{0,4}"
    r"(\d{1,4}(?:\.\d{1,4})?)(?![\d:]|[.,]\d| ?(?:%|[xX×R](?![A-Za-z])|to\b|-to-))",
    _I,
)
# "waves 4 to 1" counts down; it is not a reward of 4 for a risk of 1.
_LABEL = re.compile(r"\b(?:target|TP|(?:sub)?wave|rank|from|between)s? ?#?$", _I)
# A frequency is a percentage in other words: "9 in 10", "9 out of every 10", "9-in-10", "9/10".
# "3 of 5" is left alone, because "subwave 3 of 5" is a label.
_FREQUENCY = re.compile(
    r"(?<![\w.,:/$€£])(\d{1,3})"
    r"(?:[ -]{1,3}(?:out[ -]of|in)(?:[ -]{1,3}every)?[ -]{1,3}|(/))"
    r"(\d{1,3})(?![\w/%]|[.,]\d| \d{3})",
    _I,
)
_DATE_BEFORE = re.compile(r"\b(?:on|since|from|until|by) {0,3}$", _I)
# A rate written without its sign: "win rate: 80", "fill rate at 30 days: 80" (a duration is masked
# to spaces by now, so "at" and the like count only before at least three of them: "at 7, 30 and 90
# days" is a list of horizons). Not a count: "3/5", "80 in 3".
_BARE_RATE = re.compile(
    r"\b(?:win|fill|hit|success|strike)[ -]rates?"
    r"(?: {1,12}(?:is|was|of|about|around|near|roughly|now)"
    r"| {1,3}(?:at|within|after|over) {3,12}){0,4}"
    r" {0,12}[:=]? {0,3}(\d{1,3}(?:\.\d{1,4})?)"
    r"(?!\w|[.,]\d| ?[/-] ?\d"
    r"| {0,3}(?:of|in|to)\b {0,3}(?!(?:19|20)\d\d)\d)",
    _I,
)
# Nor the count in "rate of 6 tracked gaps": the number stands right after one of these words and
# a few words later comes what is counted, with no new clause between.
_COUNT_BEFORE = re.compile(r"\b(?:of|over|after) {1,3}$", _I)
_COUNT_AFTER = re.compile(
    r"(?: (?!(?:of|in|to|for|on|at|across|over|among|with|from|per|and|or|but|while|whereas|"
    r"because|as|so|which|means|meaning|though|although|yet)\b)[A-Za-z-]{1,20}){0,3}"
    r" (?:gaps|plans|trades|counts|setups|signals|cases|samples|scenarios|zones)\b",
    _I,
)
# "odds are 3 to 2", "3 to 2 odds": three in five; "3 to 2 against": two in five.
_AGAINST = re.compile(r"\bagainst\b", _I)
_AGAINST_AFTER = re.compile(r" {0,3}against\b", _I)
_ODDS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\bodds\b[^\d.!?\n]{0,30}(?<![\d.,])(\d{1,3}) {0,3}(?:to|:|-) {0,3}(\d{1,3})"
        r"(?![\d%]|[.,]\d)",
        _I,
    ),
    re.compile(r"(?<![\w.,:])(\d{1,3}) {0,3}(?:to|:|-) {0,3}(\d{1,3})[ -]{1,3}odds\b", _I),
)

_NUMBER = re.compile(
    r"(?<!\d)(?<!\d[.,])"
    r"(?:\d{1,3}(?:,\d{3})+(?!\d)(?:\.\d+)?|\d{2,3}(?: \d{3})+(?![\d%])(?:\.\d+)?|"
    r"\d+,\d+|\d+(?:\.\d+)?|(?<![A-Za-z])\.\d+)"
)
# What may stand between a number and what belongs to it.
_MARK = r"[ *_`~]{0,6}"
_WRAP = r"[ *_`~()\[\]{}\"']{0,6}"
# Right of a number: its scale, unit and currency, each optional. "m", "B" and the like must touch
# it (Markdown aside): "wave 2 B" is not two billion.
_AFTER = re.compile(
    r"(?:(?P<scale>[*_`~]{0,4}(?:m|B|mn|mm|mil|tn)(?![A-Za-z])|"
    r"[ *_`~)\]]{0,4}(?:k|K|M|bn)(?![A-Za-z])|"
    r"[ *_`~)\]]{0,4}(?:thousand|million|billion|trillion|grand)\b))?"
    rf"(?:{_WRAP}(?P<unit>%|percentage[ -]?points?\b|-?per[ -]?cent(?:age)?\b|pct\b|pp\b|bps\b|"
    r"bp\b|basis[ -]points?\b|[×xX](?![A-Za-z]|\.?\d)|R(?![A-Za-z:/])|-fold\b|"
    r"-?times\b(?! (?:in|since|before|this|during|already|now|over|on|at)\b)))?"
    rf"(?:{_MARK}(?P<money>(?i:USDT|USDC|USD|EUR|GBP|JPY|BTC|ETH|dollars?|bucks|euros?|points?|"
    r"pts?)(?![A-Za-z]))| ?(?P<sign>[$€£])(?! ?\d))?"
)
# Left of a number: a currency, a "(%)" label, or the "x" of "x1.618".
_CURRENCY_BEFORE = re.compile(
    r"(?:(?:US)?\$|[€£¥₿]|(?<![A-Za-z])(?:USDT|USDC|USD|EUR|GBP))[ *_`~(\[]{0,6}$"
)
_PERCENT_BEFORE = re.compile(r"\(%\)[ *_`~:=]{0,6}$")
_TIMES_BEFORE = re.compile(r"(?<![A-Za-z0-9])[x×]$")
_LOOK_BEHIND = 24
# "5 BTC CME gaps" and "3 points to note" count things; they are not money.
_COUNTED = {
    "btc": re.compile(
        r"(?: [A-Za-z-]+){0,2} (?:gaps|scenarios|counts|plans|levels|charts|setups|markets|"
        r"instruments|contracts|pairs)\b"
    ),
    "eth": re.compile(r"(?: [A-Za-z-]+){0,2} (?:gaps|scenarios|counts|plans|levels|charts)\b"),
    "points": re.compile(r" ?:| to [a-z]| worth\b| stand\b| about\b| in favou?r\b| against\b"),
}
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
# A bare four-digit number from 1990 to this year is a year; a later one, up to 2100, only where
# the words around it say so.
_YEAR_BEFORE = re.compile(r"\b(?:in|since|during|early|late|mid|year)[ -]$", _I)
_YEAR_AFTER = re.compile(r"[ -](?:cycle|halving)\b", _I)
# What joins the two ends of a range, which share a unit: "$93-95k", "61.8 to 78.6%".
_RANGE = re.compile(r" {0,3}(?:-{1,2}|to|through) {0,3}", _I)
_AND = re.compile(r" {1,3}and {1,3}", _I)
_BETWEEN = re.compile(r"\bbetween [$€£]?$", _I)
_MARKDOWN = str.maketrans("*_`~", "    ")
# Before a small number, these make it a label: "Target 1 - 2.5R", "Wave 4 - 38.2%".
_NUMBERED = re.compile(r"\b(?:target|TP|wave|rank)s? ?#?$", _I)
_LINE_START = re.compile(r"(?:^|\n)[ \t]{0,8}(?:[-*+•] {1,3})?[*_]{0,3}$")
_CLAUSE_END = re.compile(r"[.!?;:](?=\s|$)|\n")
_TABLE_RULE = re.compile(r"[ \t]*\|?[ \t]*:?-+[-:| \t]*")
_GROUPING = "    '’_"  # thousands separators when digits surround them


@dataclass(frozen=True)
class NumberToken:
    text: str  # the full matched text, e.g. "$95,432.5", "62 %", "2.5R", "1:2.5"
    start: int
    end: int
    kind: Kind
    value: float  # absolute value in display units (62 for "62%")
    quantum: float  # one unit of the last shown digit, scaled
    # A frequency or odds: how many percentage points a rate may lie to either side of it.
    window: float | None = None
    pair: tuple[int, int] | None = None  # "3 out of 4": the count and total, which also support it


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


def _blank(match: re.Match[str]) -> str:
    return " " * len(match.group())


def mask(text: str) -> str:
    """`text` with everything that is not a price, ratio or percentage blanked, same length."""
    for pattern in _IDENTITIES:
        text = pattern.sub(_blank, text)

    def unless_a_figure(match: re.Match[str]) -> str:
        for n in _NUMBER.finditer(match.string, match.start(), match.end()):
            if _neighbours(match.string, n).marks_a_figure:
                return match.group()
        return _blank(match)

    for pattern in _LOOKALIKES:
        text = pattern.sub(unless_a_figure, text)
    return text


def _decimals(num: str) -> int:
    return len(num.partition(".")[2])


@dataclass(frozen=True)
class _Found:
    start: int  # of the number with its neighbours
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

    @property
    def marks_a_figure(self) -> bool:
        """Whether a neighbour says this is a figure, not part of a date, time or duration. A
        lone "m" does not: "15m" is a timeframe."""
        return self.money or bool(self.unit) or self.scale not in (1, _SCALES["m"])


_THOUSANDS = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?")


def _digits(num: str) -> str:
    """The number as `float` reads it. A comma that does not group thousands is a decimal comma
    ("62,5%")."""
    if "," in num and not _THOUSANDS.fullmatch(num):
        return num.replace(",", ".")
    return num.replace(",", "").replace(" ", "")


def _neighbours(text: str, number: re.Match[str]) -> _Found:
    """A number with the scale, unit and currency written around it."""
    start, end = number.span()
    num = _digits(number.group())
    after = _AFTER.match(text, end)
    assert after is not None  # noqa: S101 - every part of it is optional
    scale_name = (after["scale"] or "").lstrip(" *_`~)]")
    unit = after["unit"] or ""
    if unit != "-fold":
        unit = unit.removeprefix("-")  # "74-percent", "4-times"
    money = bool(after["money"] or after["sign"])
    word = (after["money"] or "").lower()
    counted = _COUNTED.get("points" if word.startswith(("point", "pt")) else word)
    if counted and "." not in num and counted.match(text, after.end()):
        money = False
    last = after.end() if money else max(after.end("scale"), after.end("unit"), end)

    behind = max(start - _LOOK_BEHIND, 0)
    currency = _CURRENCY_BEFORE.search(text, behind, start)
    if currency:
        start, money = currency.start(), True
    elif _TIMES_BEFORE.search(text, behind, start):
        start, unit = start - 1, "x"
    elif not unit and _PERCENT_BEFORE.search(text, behind, start):
        unit = "%"
    scale = _SCALES[scale_name.lower()] if scale_name else 1.0
    return _Found(start, last, num, scale, unit, money)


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
        if _is_label(masked, first, between):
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


def _is_label(masked: str, first: _Found, between: str) -> bool:
    """A small number that names something ("Target 1 - 2.5R", "1 - 38.2%" opening a line), so
    the unit after the dash is not its own."""
    if first.money or first.unit or first.scale != 1 or len(first.num) > 1:
        return False
    before = masked[max(first.start - 24, 0) : first.start]
    if _NUMBERED.search(before):
        return True
    return between.startswith(" ") and between.endswith(" ") and bool(_LINE_START.search(before))


def _is_year(masked: str, f: _Found, this_year: int) -> bool:
    if f.unit or f.scale != 1 or len(f.num) != 4 or "." in f.num:
        return False
    written = masked[f.start : f.end]
    if written == f.num and 1990 <= int(f.num) <= this_year:
        return True
    written = written.removesuffix(" BTC").removesuffix(" ETH")  # "in 2027 BTC"
    if not 1990 <= int(f.num) <= 2100 or written != f.num:
        return False
    before = masked[max(f.start - 10, 0) : f.start]
    return bool(_YEAR_BEFORE.search(before) or _YEAR_AFTER.match(masked, f.end))


def _header_unit(cell: str) -> str:
    cell = cell.lower()
    if "%" in cell or "percent" in cell or "per cent" in cell:
        return "%"
    return "x" if re.search(r"leverage|r ?: ?r|\br/r\b|\(x\)|\(×\)|\(r\)", cell) else ""


def _column(text: str, at: int) -> int:
    line = text[text.rfind("\n", 0, at) + 1 : at]
    return line.count("|") - (1 if line.lstrip().startswith("|") else 0)


def _table_units(text: str) -> list[tuple[int, int, list[str]]]:
    """Each Markdown table's body, as (start, end, the unit each column's header names)."""
    lines = text.split("\n")
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    tables = []
    i = 1
    while i < len(lines):
        if not ("|" in lines[i - 1] and "|" in lines[i] and _TABLE_RULE.fullmatch(lines[i])):
            i += 1
            continue
        header = lines[i - 1].strip().removeprefix("|")
        units = [_header_unit(cell) for cell in header.split("|")]
        end = i + 1
        while end < len(lines) and "|" in lines[end]:
            end += 1
        if any(units):
            tables.append((starts[i + 1], starts[end], units))
        i = end + 1
    return tables


def _in_tables(masked: str, found: list[_Found]) -> None:
    """Gives a bare cell the unit its column's header names."""
    tables = _table_units(masked)
    if not tables:
        return
    begins = [start for start, _, _ in tables]
    column, line_end, seen = 0, -1, 0
    for i, f in enumerate(found):
        at = bisect_right(begins, f.start) - 1
        if at < 0 or f.start >= tables[at][1]:
            continue
        # Count the cells of each line once, however many numbers it holds.
        if f.start > line_end:
            column, seen = _column(masked, f.start), f.start
            line_end = masked.find("\n", f.start)
            line_end = len(masked) if line_end < 0 else line_end
        else:
            column, seen = column + masked.count("|", seen, f.start), f.start
        units = tables[at][2]
        if not (f.unit or f.money) and column < len(units) and units[column]:
            found[i] = replace(f, unit=units[column])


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


def extract(text: str, *, counts: bool = False, year: int | None = None) -> list[NumberToken]:
    """The prices, ratios, percentages and other figures of a text, in order. With `counts`, the
    bare small integers too. `year` is the current one: a bare number up to it can be a year."""
    this_year = year or datetime.now(UTC).year
    normal, origin = _normalize(text)
    masked = mask(normal)

    def token(
        start: int,
        end: int,
        kind: Kind,
        value: float,
        quantum: float,
        window: float | None = None,
        pair: tuple[int, int] | None = None,
    ) -> NumberToken:
        a, b = origin[start], origin[end - 1] + 1
        return NumberToken(text[a:b], a, b, kind, value, quantum, window, pair)

    out: list[NumberToken] = []
    taken = bytearray(len(masked))

    def ratio(start: int, end: int, num: str) -> None:
        if not any(taken[start:end]):
            taken[start:end] = b"\x01" * (end - start)
            out.append(token(start, end, "ratio", float(num), 10.0 ** -_decimals(num)))

    unmarked = masked.translate(_MARKDOWN)

    def share(
        start: int, end: int, part: int, whole: int, pair: tuple[int, int] | None = None
    ) -> None:
        if not any(taken[start:end]):
            taken[start:end] = b"\x01" * (end - start)
            # Half a step of "in `whole`", at most 5 points.
            value, window = 100 * part / whole, min(5.0, 50 / whole)
            out.append(token(start, end, "percent", value, 2 * window, window, pair))

    if not counts:  # reading a question's numbers, "3 out of 4" is a 3 and a 4
        for m in _FREQUENCY.finditer(unmarked):
            a, b = int(m.group(1)), int(m.group(3))
            before = unmarked[max(m.start() - 12, 0) : m.start()]
            if not (a <= b and 2 <= b <= 100) or _LABEL.search(before):
                continue
            if m.group(2) and (b not in (10, 100) or _DATE_BEFORE.search(before)):
                continue
            share(*m.span(), a, b, (a, b))
        for pattern in _ODDS:
            for m in pattern.finditer(unmarked):
                a, b = int(m.group(1)), int(m.group(2))
                before = unmarked[max(m.start(1) - 12, 0) : m.start(1)]
                if a + b and not _LABEL.search(before):
                    against = _AGAINST.search(unmarked, m.start(), m.start(1)) or (
                        _AGAINST_AFTER.match(unmarked, m.end())
                    )
                    share(m.start(1), m.end(2), b if against else a, a + b)
        for m in _BARE_RATE.finditer(unmarked):
            start, end = m.span(1)
            n = _NUMBER.match(masked, start)
            if n is None or n.end() != end or not 1 < float(m.group(1)) <= 100:
                continue
            before = unmarked[max(start - 10, 0) : start]
            if _COUNT_BEFORE.search(before) and _COUNT_AFTER.match(unmarked, end):
                continue
            f = _neighbours(masked, n)
            if f.unit or f.money or f.scale != 1 or any(taken[start:end]):
                continue
            taken[start:end] = b"\x01" * (end - start)
            quantum = 10.0 ** -_decimals(m.group(1))
            out.append(token(start, end, "percent", float(m.group(1)), quantum))
    for pattern in _RATIOS:
        for m in pattern.finditer(unmarked):
            before = unmarked[max(m.start() - 12, 0) : m.start()]
            if pattern is _RATIO_TO_ONE and _LABEL.search(before):
                continue
            ratio(*m.span(), m.group(1))
    for m in _RATIO_WORD.finditer(unmarked):
        ratio(*m.span(1), m.group(1))

    found = [_neighbours(masked, m) for m in _NUMBER.finditer(masked)]
    found = [f for f in found if not any(taken[f.start : f.end])]
    _share_units(masked, found)
    _in_tables(masked, found)
    for f in found:
        if not counts and (f.plain_count or _is_year(masked, f, this_year)):
            continue
        out.append(token(f.start, f.end, *_kind(f)))
    out.sort(key=lambda t: t.start)
    return out


def _is_quantity(key: str) -> bool:
    """Candle rows, and fields that hold a size or an amount of money."""
    return key in ("rows", "qty", "volume") or key.endswith(("_usd", "_qty", "_volume"))


class NumberPool:
    """The values an answer may quote, by what they can support: any figure, a ratio, or a
    percentage. A whole number from a tool result (a rank, a count, an id) is not a ratio or a
    fraction."""

    def __init__(self) -> None:
        self._values: list[float] = []
        self._ratios: list[float] = []
        self._percents: list[float] = []  # in percent units: 62 for 62 %
        self._parts: set[tuple[int, int]] = set()  # a count and the total it is part of

    def add(self, value: float, *, quantity: bool = False) -> None:
        """A `quantity` (a price bar, a size, an amount of money) is a figure, never a ratio or a
        fraction: a volume of 10.0 does not support "10x"."""
        if not math.isfinite(value):
            return
        size = abs(float(value))
        insort(self._values, size)
        if isinstance(value, float) and not quantity:
            insort(self._ratios, size)
            insort(self._percents, size * 100)

    def add_json(self, data: object, *, quantity: bool = False) -> None:
        if isinstance(data, bool):
            return
        if isinstance(data, int | float):
            self.add(data, quantity=quantity)
        elif isinstance(data, str):
            self.add_text(data)
        elif isinstance(data, Mapping):
            self._add_parts(data)
            for key, value in data.items():
                self.add_json(value, quantity=quantity or _is_quantity(str(key)))
        elif isinstance(data, list | tuple):
            for value in data:
                self.add_json(value, quantity=quantity)

    def _add_parts(self, group: Mapping[object, object]) -> None:
        """The counts of one group of gap statistics with its total `n`, which no other tool
        result has: its own `filled` and `open`, and each rate's `filled`."""
        total, rates = group.get("n"), group.get("rates")
        if not isinstance(total, int):
            return
        parts = [group.get("filled"), group.get("open")]
        if isinstance(rates, list):
            parts += [r.get("filled") for r in rates if isinstance(r, Mapping)]
        self._parts.update((part, total) for part in parts if isinstance(part, int))

    def has_part(self, part: int, total: int) -> bool:
        return (part, total) in self._parts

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
        pool._parts = set(self._parts)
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
    if token.window is not None:
        w = token.window * (1 + _EPS)
        if pool.has_between(x - w, x + w, kind="percent"):
            return True
        return token.pair is not None and pool.has_part(*token.pair)
    lo, hi = x - q / 2 * (1 + _EPS), x + q * (1 - _EPS)
    if pool.has_between(lo, hi, kind=token.kind, hi_open=True):
        return True
    if token.kind in ("price", "number") and x >= _RELATIVE_FROM:
        return pool.has_between(x / (1 + _RELATIVE), x / (1 - _RELATIVE))
    return False


def _alone_in_its_clause(masked: str, token: NumberToken) -> bool:
    start = max((m.end() for m in _CLAUSE_END.finditer(masked, 0, token.start)), default=0)
    after = _CLAUSE_END.search(masked, token.end)
    rest = masked[start : token.start] + masked[token.end : after.start() if after else None]
    return not any(c.isdigit() for c in rest)


def check(text: str, pool: NumberPool, *, year: int | None = None) -> list[NumberToken]:
    """The tokens of `text` that no pool value supports, in order. A "100%" with no other number
    in its clause is a figure of speech ("they sum to 100%")."""
    failed = [t for t in extract(text, year=year) if not matches(t, pool)]
    # "10 in 10" is a claim, not the figure of speech "100%".
    whole = [t for t in failed if t.kind == "percent" and t.value == 100 and t.window is None]
    if not whole:
        return failed
    masked = _SCENARIO_ID.sub(_blank, text)  # a cited scenario is not a number of the clause
    figures_of_speech = {t.start for t in whole if _alone_in_its_clause(masked, t)}
    return [t for t in failed if t.start not in figures_of_speech]


def strip(text: str, failures: Sequence[NumberToken]) -> str:
    for token in sorted(failures, key=lambda t: t.start, reverse=True):
        text = text[: token.start] + REMOVED + text[token.end :]
    return text
