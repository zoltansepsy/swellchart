from __future__ import annotations

import re
from pathlib import Path

import pytest

from swellchart.domain import Degree, Pattern
from swellchart.waves import notation
from swellchart.waves.model import WaveCount
from tests.wave_fakes import wave_count

NUMBERS = ["1", "2", "3", "4", "5"]
LETTERS = ["A", "B", "C", "D", "E", "W", "X", "Y", "Z"]

# The same strings as web/src/features/scenarios/notation.ts (#21): degree -> (digits, letters).
TABLE: dict[Degree, tuple[list[str], list[str]]] = {
    Degree.CYCLE: (["I", "II", "III", "IV", "V"], ["a", "b", "c", "d", "e", "w", "x", "y", "z"]),
    Degree.PRIMARY: (
        ["①", "②", "③", "④", "⑤"],
        ["Ⓐ", "Ⓑ", "Ⓒ", "Ⓓ", "Ⓔ", "Ⓦ", "Ⓧ", "Ⓨ", "Ⓩ"],
    ),
    Degree.INTERMEDIATE: (
        ["(1)", "(2)", "(3)", "(4)", "(5)"],
        ["(A)", "(B)", "(C)", "(D)", "(E)", "(W)", "(X)", "(Y)", "(Z)"],
    ),
    Degree.MINOR: (NUMBERS, LETTERS),
    Degree.MINUTE: (["i", "ii", "iii", "iv", "v"], ["a", "b", "c", "d", "e", "w", "x", "y", "z"]),
    Degree.MINUETTE: (
        ["(i)", "(ii)", "(iii)", "(iv)", "(v)"],
        ["(a)", "(b)", "(c)", "(d)", "(e)", "(w)", "(x)", "(y)", "(z)"],
    ),
}


@pytest.mark.parametrize("degree", list(Degree))
def test_every_degree_writes_digits_and_letters_as_the_table_says(degree: Degree) -> None:
    digits, letters = TABLE[degree]
    assert [notation.label(x, degree) for x in NUMBERS] == digits
    assert [notation.label(x, degree) for x in LETTERS] == letters


def test_below_minuette_is_plain_lower_case() -> None:
    assert [notation.label(x, None) for x in NUMBERS] == ["i", "ii", "iii", "iv", "v"]
    assert notation.label("C", None) == "c"


def test_the_table_equals_the_web_modules_when_it_is_in_the_tree() -> None:
    web = Path(__file__).resolve().parents[2] / "web/src/features/scenarios/notation.ts"
    if not web.exists():
        pytest.skip("web/src/features/scenarios/notation.ts arrives with #21")
    source = web.read_text()
    roman = re.search(r"const ROMAN = \[(.*?)\]", source)
    circled = re.search(r"const CIRCLED_NUMBER = \[(.*?)\]", source)
    assert roman is not None
    assert circled is not None
    assert re.findall(r"'([^']+)'", roman.group(1)) == TABLE[Degree.CYCLE][0]
    assert re.findall(r"'([^']+)'", circled.group(1)) == TABLE[Degree.PRIMARY][0]
    upper = re.findall(r"(\w): '(.)'", source)
    assert [c for _, c in upper] == TABLE[Degree.PRIMARY][1]


@pytest.mark.parametrize("degree", list(Degree))
def test_label_is_idempotent(degree: Degree) -> None:
    for raw in [*NUMBERS, *LETTERS]:
        once = notation.label(raw, degree)
        assert notation.label(once, degree) == once


def test_labels_that_are_not_bare_pass_through() -> None:
    assert notation.label("(3)", Degree.INTERMEDIATE) == "(3)"
    assert notation.label("iii", Degree.MINUTE) == "iii"
    assert notation.label("③", Degree.PRIMARY) == "③"
    assert notation.label("6", Degree.CYCLE) == "6"


def test_lower_and_higher_degree_at_the_ends() -> None:
    assert notation.lower_degree(Degree.CYCLE) is Degree.PRIMARY
    assert notation.lower_degree(Degree.MINUETTE) is None
    assert notation.higher_degree(Degree.PRIMARY) is Degree.CYCLE
    assert notation.higher_degree(Degree.CYCLE) is None


def _count(wave: int, pattern: Pattern = Pattern.IMPULSE) -> WaveCount:
    prices = {1: [100, 110], 2: [100, 120, 110], 3: [100, 120, 110, 140]}[wave]
    return wave_count(pattern, prices, in_progress=True)


def test_position_text() -> None:
    three = _count(3)
    assert notation.position(three, (3, 5), Degree.INTERMEDIATE) == "wave 3 of (3) in progress"
    assert notation.position(three, None, Degree.PRIMARY) == "wave ③ in progress"
    assert notation.position(three, (2, 5), Degree.MINUTE) == "wave (ii) of iii in progress"
    # Wave B has three subwaves, lettered in the next degree down.
    zig_b = wave_count(Pattern.ZIGZAG, [100, 120, 110], in_progress=True)
    assert notation.position(zig_b, (2, 3), Degree.INTERMEDIATE) == "wave B of (B) in progress"
    # Below Minuette the sub-labels fall back to the plain style.
    assert notation.position(zig_b, (1, 3), Degree.MINUETTE) == "wave a of (b) in progress"
    done = wave_count(Pattern.IMPULSE, [100, 120, 110, 150, 135, 160])
    assert notation.position(done, None, Degree.MINOR) == "impulse complete"
    # A pattern's name reads as words, not as its stored value.
    tri = wave_count(Pattern.CONTRACTING_TRIANGLE, [100, 110, 103, 109, 105, 108])
    assert notation.position(tri, None, Degree.MINOR) == "contracting triangle complete"
    diag = wave_count(Pattern.ENDING_DIAGONAL, [100, 110, 103, 111.5, 105.5, 112.5])
    assert notation.position(diag, None, Degree.MINOR) == "ending diagonal complete"
    # Basis text with a thrust keeps the "name = coefficient × reference" shape.
    assert notation.basis("5 = 1 × widest of 4", Degree.INTERMEDIATE) == "(5) = 1 × widest of (4)"
    assert notation.basis("Y = 0.618 × W", Degree.INTERMEDIATE) == "(Y) = 0.618 × (W)"


def test_basis_converts_labels_and_spans() -> None:
    assert notation.basis("3 = 1.618 × 1", Degree.INTERMEDIATE) == "(3) = 1.618 × (1)"
    assert notation.basis("5 = 0.382 × (0→3)", Degree.INTERMEDIATE) == "(5) = 0.382 × (1)–(3)"
    assert notation.basis("C = 1 × A", Degree.PRIMARY) == "Ⓒ = 1 × Ⓐ"
    assert notation.basis("1d: (5) = 1.618 × (1)", Degree.MINOR) == "1d: (5) = 1.618 × (1)"
    assert notation.basis("something else", Degree.MINOR) == "something else"


INNER_BASES = [
    ("Correction = 0.382 × (0→5)", "Correction = 0.382 × (1)–(5)"),
    ("Correction at the end of 4", "Correction at the end of (4)"),
    ("Correction at the start of 4", "Correction at the start of (4)"),
    ("4 at the end of 4 of 3", "(4) at the end of 4 of (3)"),
    ("4 at the start of 4 of 3", "(4) at the start of 4 of (3)"),
    ("C of 4 = 1 × A of 4", "C of (4) = 1 × A of (4)"),
    ("C of 2 = 0.618 × A of 2", "C of (2) = 0.618 × A of (2)"),
]


@pytest.mark.parametrize(("raw", "written"), INNER_BASES)
def test_the_basis_texts_of_a_correction_and_of_inner_waves(raw: str, written: str) -> None:
    assert notation.basis(raw, Degree.INTERMEDIATE) == written


def test_inner_basis_below_minuette_is_plain() -> None:
    assert notation.basis("C of 4 = 1 × A of 4", Degree.MINUETTE) == "c of (iv) = 1 × a of (iv)"
