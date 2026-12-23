"""`missing_minutes` on Postgres (#75). Needs a database with the migrations applied: set
SWELLCHART_TEST_DATABASE_URL (see the README) or it is skipped."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl
import psycopg
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from psycopg_pool import ConnectionPool

from swellchart.data.frame import Instrument
from swellchart.data.quality import find_missing_minutes
from swellchart.data.service import CandleService
from swellchart.data.store import PostgresCandleStore
from swellchart.domain import Timeframe
from swellchart.settings import AnalysisSettings
from tests.data_fakes import T0, flat_bars
from tests.pg_traffic import Traffic, traffic_pool
from tests.test_data_holes import Closed
from tests.test_data_resample_pg import URL, inst, pool  # noqa: F401

pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

MIN = timedelta(minutes=1)
offsets = st.sets(st.integers(0, 199))


# T0, and a span over a month border: two partitions.
@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    anchor=st.sampled_from([T0, datetime(2026, 11, 30, 22, 0, tzinfo=UTC)]),
    holes=offsets,
    closed=offsets,
    start=st.integers(0, 199),
    length=st.integers(1, 200),
)
def test_the_missing_minutes_are_those_the_bars_leave_out(
    pool: ConnectionPool,  # noqa: F811
    inst: Instrument,  # noqa: F811
    anchor: datetime,
    holes: set[int],
    closed: set[int],
    start: int,
    length: int,
) -> None:
    store = PostgresCandleStore(pool)
    service = CandleService(store, AnalysisSettings().data)
    hours = Closed({i + (anchor - T0) // MIN for i in closed})
    span = (anchor + start * MIN, anchor + (start + length) * MIN)
    bars = flat_bars(anchor, 200).filter(
        ~pl.col("ts_open").is_in([anchor + i * MIN for i in holes])
    )
    with store.session() as s:
        if not bars.is_empty():
            s.upsert(inst.id, Timeframe.M1, bars)
        present = s.read_range(inst.id, Timeframe.M1, *span)["ts_open"]
        want = find_missing_minutes(present, *span, hours)
        assert service._missing(s, inst, span, hours) == want
        raise psycopg.Rollback  # every example starts from an empty series


def test_a_full_window_returns_no_rows(pool: ConnectionPool, inst: Instrument) -> None:  # noqa: F811
    assert URL is not None
    end = T0 + timedelta(hours=72)
    traffic = Traffic()
    with traffic_pool(URL, traffic) as counted, PostgresCandleStore(counted).session() as s:
        s.upsert(inst.id, Timeframe.M1, flat_bars(T0, 72 * 60))
        traffic.clear()
        assert s.missing_minutes(inst.id, T0, end) == []
        assert traffic.total_rows() == 0
        raise psycopg.Rollback


def test_the_hole_check_of_a_full_window_reads_next_to_nothing(
    pool: ConnectionPool,  # noqa: F811
    inst: Instrument,  # noqa: F811
) -> None:
    """Through the service: reading the 4,320 bars back again fails here."""
    assert URL is not None
    end = T0 + timedelta(hours=72)
    settings_ = AnalysisSettings().data.model_copy(update={"hole_check_instruments": [inst.key]})
    with PostgresCandleStore(pool).session() as s:
        s.upsert(inst.id, Timeframe.M1, flat_bars(T0, 72 * 60))
    traffic = Traffic()
    with traffic_pool(URL, traffic) as counted:
        service = CandleService(PostgresCandleStore(counted), settings_)
        result = service.repair_holes(inst, T0, end, None, now=end)
    assert result.holes == []
    assert 0 < traffic.total_rows() <= 10, traffic.rows
    with pool.connection() as conn:
        conn.execute("delete from candle where instrument_id = %s", [inst.id])
