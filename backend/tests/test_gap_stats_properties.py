from __future__ import annotations

import random

from hypothesis import given
from hypothesis import strategies as st

from swellchart.gaps.stats import DAY, Observation, fill_rates, kaplan_meier

observations = st.lists(
    st.builds(Observation, st.integers(0, 200 * DAY), st.booleans()), min_size=0, max_size=60
)


@given(st.lists(st.integers(0, 200 * DAY), min_size=1, max_size=60))
def test_without_censoring_the_rate_is_the_share_filled(times: list[int]) -> None:
    s = kaplan_meier(Observation(t, True) for t in times)
    tau = max(times)
    for r in fill_rates(s)[:-1]:
        assert r.seconds is not None
        if r.seconds <= tau:
            assert r.rate is not None
            assert abs(r.rate - sum(t <= r.seconds for t in times) / len(times)) < 1e-9
        else:
            assert r.rate == 1.0  # the curve reached 0


@given(observations)
def test_sample_sizes_partition_n_and_survival_is_monotone(obs: list[Observation]) -> None:
    s = kaplan_meier(obs)
    for r in fill_rates(s):
        assert r.filled + r.censored + r.beyond == s.n
    values = [step.survival for step in s.steps]
    assert all(0.0 <= v <= 1.0 for v in values)
    assert values == sorted(values, reverse=True)


@given(observations, st.randoms())
def test_input_order_does_not_matter(obs: list[Observation], rnd: random.Random) -> None:
    shuffled = list(obs)
    rnd.shuffle(shuffled)
    assert kaplan_meier(obs) == kaplan_meier(shuffled)
