"""The periods: nothing is fitted or chosen on what was not yet known."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.calibration.model import Observation
from swellchart.calibration.periods import split
from tests.calibration_fakes import observation

times = st.datetimes(
    datetime(2016, 1, 1),  # noqa: DTZ001  # hypothesis takes naive bounds
    datetime(2027, 1, 1),  # noqa: DTZ001
    timezones=st.just(UTC),
)
observations = st.lists(
    st.tuples(times, st.timedeltas(timedelta(0), timedelta(days=1200))).map(
        lambda t: observation(made_at=t[0], days=t[1] / timedelta(days=1))
    ),
    max_size=60,
)


@settings(max_examples=200, deadline=None)
@given(observations)
def test_no_look_ahead(data: list[Observation]) -> None:
    found = split(data)
    y2018, y2023, y2025 = (datetime(y, 1, 1, tzinfo=UTC) for y in (2018, 2023, 2025))
    assert all(y2018 <= o.made_at and o.resolved_at < y2023 for o in found.train)
    assert all(y2023 <= o.made_at and o.resolved_at < y2025 for o in found.validation)
    assert all(y2025 <= o.made_at for o in found.test)
    assert all(o.made_at < y2023 <= o.resolved_at < y2025 for o in found.train_to_validation)
    assert all(o.resolved_at < y2025 for o in found.fit_sample)
    total = len(found.fit_sample) + len(found.test) + found.purged + found.before
    assert total == len(data)
