"""The years things are fitted, chosen and judged on. Constants, not settings: changing them after
seeing a result would be a choice made on the test years."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from swellchart.calibration.model import Observation


@dataclass(frozen=True, slots=True)
class Period:
    name: str
    start: datetime
    end: datetime | None  # exclusive

    def holds(self, o: Observation) -> bool:
        """Made and resolved inside it."""
        return o.made_at >= self.start and (self.end is None or o.resolved_at < self.end)


TRAIN = Period("train", datetime(2018, 1, 1, tzinfo=UTC), datetime(2023, 1, 1, tzinfo=UTC))
VALIDATION = Period(
    "validation", datetime(2023, 1, 1, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC)
)
TEST = Period("test", datetime(2025, 1, 1, tzinfo=UTC), None)


@dataclass(frozen=True, slots=True)
class Split:
    train: tuple[Observation, ...]
    validation: tuple[Observation, ...]
    test: tuple[Observation, ...]
    train_to_validation: tuple[Observation, ...]  # made in train, resolved in validation
    purged: int  # made before the test period, resolved in it
    before: int  # made before the train period

    @property
    def fit_sample(self) -> tuple[Observation, ...]:
        """Everything resolved before the test period: what the served curves are fitted on."""
        return self.train + self.train_to_validation + self.validation


def split(observations: Iterable[Observation]) -> Split:
    train: list[Observation] = []
    validation: list[Observation] = []
    test: list[Observation] = []
    across: list[Observation] = []
    purged = before = 0
    assert TRAIN.end is not None and VALIDATION.end is not None  # noqa: S101
    for o in observations:
        if o.made_at < TRAIN.start:
            before += 1
        elif TEST.holds(o):
            test.append(o)
        elif o.resolved_at >= VALIDATION.end:
            purged += 1
        elif TRAIN.holds(o):
            train.append(o)
        elif VALIDATION.holds(o):
            validation.append(o)
        else:
            across.append(o)
    return Split(tuple(train), tuple(validation), tuple(test), tuple(across), purged, before)
