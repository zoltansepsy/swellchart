"""Scoring stored sets again with other guideline weights: `scoring.combine` and `search.softmax`
over arrays. Pure.

Exact for the sets one replay stored. What other weights would also have changed, which counts the
search keeps, when they are first shown and the parents' ranking, is not recomputed.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import polars as pl

from swellchart.domain import Guideline
from swellchart.settings import WaveSettings
from swellchart.waves.scoring import NEUTRAL_SCORE

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]
IntArray = npt.NDArray[np.int64]

TOLERANCE = 1e-4
_NO_WEIGHT = 1e-9  # below this a sum of weights is the residue of additions


class RescoreMismatch(RuntimeError):  # noqa: N818
    """Scoring the stored sets with the run's own weights does not give its likelihoods."""


@dataclass(frozen=True)
class ScoreRows:
    """Many sets of competing counts, the rows of one set together."""

    guidelines: tuple[Guideline, ...]
    values: FloatArray  # (rows, guidelines), 0 where absent
    present: BoolArray  # (rows, guidelines)
    penalty: FloatArray  # >= 0
    stored: FloatArray  # the run's confidence
    starts: IntArray  # the first row of each set
    set_of: IntArray  # each row's set

    @classmethod
    def of(cls, frame: pl.DataFrame) -> ScoreRows:
        """From `features` rows, which keep each set's together."""
        guidelines = tuple(Guideline)
        columns = [frame[g.value].cast(pl.Float64) for g in guidelines]
        values = np.column_stack(
            [c.fill_null(0.0).to_numpy().astype(np.float64) for c in columns]
        ).reshape(frame.height, len(guidelines))
        present = np.column_stack(
            [c.is_not_null().to_numpy().astype(np.bool_) for c in columns]
        ).reshape(frame.height, len(guidelines))
        sets = frame["set_id"].to_numpy().astype(np.int64)
        first = np.ones(len(sets), dtype=np.bool_)
        first[1:] = sets[1:] != sets[:-1]
        return cls(
            guidelines,
            values,
            present,
            frame["penalty"].to_numpy().astype(np.float64),
            frame["confidence"].to_numpy().astype(np.float64),
            np.flatnonzero(first).astype(np.int64),
            (np.cumsum(first) - 1).astype(np.int64),
        )


class Rescorer:
    """Keeps each row's weighted sum and weight, so changing one weight costs one column."""

    def __init__(
        self,
        rows: ScoreRows,
        weights: Mapping[Guideline, float],
        *,
        prior: float,
        temperature: float,
    ) -> None:
        self._rows = rows
        self._prior = prior
        self._temperature = temperature
        self._weights = np.array([weights.get(g, 1.0) for g in rows.guidelines])
        self._sum: FloatArray = rows.values @ self._weights
        self._total: FloatArray = rows.present @ self._weights

    def _of(self, total_score: FloatArray, total: FloatArray) -> FloatArray:
        rows = self._rows
        if len(rows.stored) == 0:
            return np.zeros(0)
        over = total + self._prior
        mean = np.where(
            over > _NO_WEIGHT,
            (total_score + self._prior * NEUTRAL_SCORE) / np.maximum(over, _NO_WEIGHT),
            NEUTRAL_SCORE,
        )
        score = mean - rows.penalty
        top = np.maximum.reduceat(score, rows.starts)
        exp = np.exp((score - top[rows.set_of]) / self._temperature)
        out: FloatArray = exp / np.add.reduceat(exp, rows.starts)[rows.set_of]
        return out

    def confidences(self) -> FloatArray:
        return self._of(self._sum, self._total)

    def _changed(self, guideline: Guideline, weight: float) -> tuple[FloatArray, FloatArray]:
        i = self._rows.guidelines.index(guideline)
        delta = weight - self._weights[i]
        return (
            self._sum + delta * self._rows.values[:, i],
            self._total + delta * self._rows.present[:, i],
        )

    def trial(self, guideline: Guideline, weight: float) -> FloatArray:
        """The confidences with one weight changed."""
        return self._of(*self._changed(guideline, weight))

    def accept(self, guideline: Guideline, weight: float) -> None:
        self._sum, self._total = self._changed(guideline, weight)
        self._weights[self._rows.guidelines.index(guideline)] = weight


def rescorer(
    rows: ScoreRows, weights: Mapping[Guideline, float], settings: WaveSettings
) -> Rescorer:
    return Rescorer(
        rows,
        weights,
        prior=settings.score_prior_weight,
        temperature=settings.confidence_temperature,
    )


def check_reproduces(rows: ScoreRows, settings: WaveSettings) -> None:
    """With the run's own weights the stored likelihoods must come out again; otherwise the data
    or the formula is not what tuning assumes."""
    if len(rows.stored) == 0:
        return
    found = rescorer(rows, settings.guideline_weights, settings).confidences()
    error = np.abs(found - rows.stored)
    if (worst := float(error.max())) > TOLERANCE:
        raise RescoreMismatch(
            f"{int((error > TOLERANCE).sum())} of {len(error)} stored likelihoods are not "
            f"reproduced by the run's own weights (worst difference {worst:.4f})"
        )
