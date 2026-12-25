"""Degree notation (spec: Elliott Wave engine › Degrees and timeframes). Pure functions.

The engine labels waves 1–5, A–E and W–Z; a degree draws them its own way: Cycle I II III and
a b c, Primary circled, Intermediate (1) and (A), Minor 1 and A, Minute i and a, Minuette (i)
and (a). The strings are the same as the web's `features/scenarios/notation.ts`
(test_waves_notation.py pins them). Only bare labels are converted, so `label` is idempotent.
"""

from __future__ import annotations

import re

from swellchart.domain import Degree
from swellchart.waves.model import Structure, WaveCount

_DEGREES: tuple[Degree, ...] = tuple(Degree)  # Cycle ... Minuette
_BARE = re.compile(r"^(?:[1-5]|[A-EW-Z])$")
_ROMAN = ("I", "II", "III", "IV", "V")
_CIRCLED_DIGIT = ("①", "②", "③", "④", "⑤")
_CIRCLED_UPPER = {c: chr(0x24B6 + ord(c) - ord("A")) for c in "ABCDEWXYZ"}


def lower_degree(d: Degree) -> Degree | None:
    """The next degree down; None below Minuette."""
    i = _DEGREES.index(d)
    return _DEGREES[i + 1] if i + 1 < len(_DEGREES) else None


def higher_degree(d: Degree) -> Degree | None:
    """The next degree up; None above Cycle."""
    i = _DEGREES.index(d)
    return _DEGREES[i - 1] if i > 0 else None


def label(raw: str, degree: Degree | None) -> str:
    """A wave label in a degree's notation; `degree` None means below Minuette (plain, like
    Minute). Labels that are not bare pass through unchanged."""
    if not _BARE.match(raw):
        return raw
    digit = raw.isdigit()
    n = int(raw) - 1 if digit else 0
    if degree is Degree.CYCLE:
        return _ROMAN[n] if digit else raw.lower()
    if degree is Degree.PRIMARY:
        return _CIRCLED_DIGIT[n] if digit else _CIRCLED_UPPER.get(raw, raw)
    if degree is Degree.INTERMEDIATE:
        return f"({raw})"
    if degree is Degree.MINOR:
        return raw
    plain = _ROMAN[n].lower() if digit else raw.lower()
    return f"({plain})" if degree is Degree.MINUETTE else plain


_BASIS = re.compile(r"^(\S+) = (.+?) × (.+)$")
_SPAN = re.compile(r"^\(0→(\d)\)$")
_WIDEST = "widest of "
# A wave's span as a level (#104): "4 at the end of 4 of 3", "Correction at the start of 4".
_AT = re.compile(r"^(\S+) at the (end|start) of (?:(\S+) of )?(\S+)$")
# A wave of one lesser degree against another: "C of 4 = 1 × A of 4".
_INNER = re.compile(r"^(\S+) of (\S+) = (.+?) × (\S+) of (\S+)$")


def basis(text: str, degree: Degree) -> str:
    """ "5 = 0.382 × (0→3)" -> "(5) = 0.382 × (1)–(3)" at Intermediate. Other text is unchanged."""
    m = _BASIS.match(text)
    if m is None:
        return _inner_basis(text, degree)
    name, coefficient, reference = m.groups()
    span = _SPAN.match(reference)
    widest = reference.removeprefix(_WIDEST)
    if span is not None:
        ref = f"{label('1', degree)}–{label(span.group(1), degree)}"
    elif widest != reference:  # the triangle thrust: the widest part of that wave's triangle
        ref = f"{_WIDEST}{label(widest, degree)}"
    else:
        ref = label(reference, degree)
    return f"{label(name, degree)} = {coefficient} × {ref}"


def _inner_basis(text: str, degree: Degree) -> str:
    """The forms that name a wave inside another: that one is written a degree lower."""
    lower = lower_degree(degree)
    m = _AT.match(text)
    if m is not None:
        name, edge, inner, outer = m.groups()
        of = f"{label(inner, lower)} of " if inner is not None else ""
        return f"{label(name, degree)} at the {edge} of {of}{label(outer, degree)}"
    m = _INNER.match(text)
    if m is None:
        return text
    name, wave, coefficient, reference, other = m.groups()
    return (
        f"{label(name, lower)} of {label(wave, degree)} = {coefficient} × "
        f"{label(reference, lower)} of {label(other, degree)}"
    )


def position(
    count: WaveCount,
    subwave: tuple[int, int] | None,
    degree: Degree,
    *,
    correcting: bool = False,
) -> str:
    """ "wave 3 of (3) in progress", "wave (3) in progress" or "zigzag complete" ("contracting
    triangle complete"); `correcting`: "impulse complete, correction in progress" (#104)."""
    if not count.last_in_progress:
        text = f"{count.pattern.value.replace('_', ' ')} complete"
        return f"{text}, correction in progress" if correcting else text
    wave = label(count.labels[-1], degree)
    if subwave is None:
        return f"wave {wave} in progress"
    n = subwave[0]
    raw = str(n) if count.structure(count.waves) is Structure.FIVE else "ABC"[n - 1]
    return f"wave {label(raw, lower_degree(degree))} of {wave} in progress"
