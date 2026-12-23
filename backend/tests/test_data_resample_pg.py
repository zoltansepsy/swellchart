"""The database's resampling (`CandleSession.resampled`) against `resample`, and the live ingest
on Postgres. They need a database with the migrations applied: set SWELLCHART_TEST_DATABASE_URL
(see the README) or they are skipped."""

from __future__ import annotations

import math
import os
import random
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import polars as pl
import psycopg
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from psycopg_pool import ConnectionPool

from swellchart.data.frame import CANDLE_SCHEMA, Instrument
from swellchart.data.resample import resample
from swellchart.data.store import CandleSession, PostgresCandleStore
from swellchart.data.timeframes import bucket_end, bucket_start, higher_timeframes
from swellchart.domain import InstrumentKind, Timeframe

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

MIN = timedelta(minutes=1)
# A week border, a month border in mid-week, a Monday that starts a month, and a 4h border.
ANCHORS = [
    datetime(2026, 11, 9, tzinfo=UTC),
    datetime(2026, 12, 1, tzinfo=UTC),
    datetime(2027, 2, 1, tzinfo=UTC),
    datetime(2026, 12, 16, 12, 0, tzinfo=UTC),
]


@pytest.fixture(scope="module")
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=3, open=True) as pool:
        yield pool


def _create(pool: ConnectionPool) -> Instrument:
    symbol = f"T{uuid4().hex[:10]}"
    with pool.connection() as conn:
        row = conn.execute(
            "insert into instrument (symbol, venue, kind, tick_size) "
            "values (%s, 'test', 'spot', 0.01) returning id, key",
            [symbol],
        ).fetchone()
    assert row is not None
    return Instrument(row[0], row[1], symbol, "test", InstrumentKind.SPOT, 0.01, 1, None, True)


def _delete(pool: ConnectionPool, instrument: Instrument) -> None:
    with pool.connection() as conn:
        for table in ("candle", "candle_hole", "feed_status", "candle_change", "candle_version"):
            conn.execute(f"delete from {table} where instrument_id = %s", [instrument.id])  # noqa: S608
        conn.execute("delete from instrument where id = %s", [instrument.id])


@pytest.fixture(scope="module")
def inst(pool: ConnectionPool) -> Iterator[Instrument]:
    instrument = _create(pool)
    yield instrument
    _delete(pool, instrument)


@st.composite
def minute_frames(draw: st.DrawFn) -> pl.DataFrame:
    """Runs of minutes with holes between them: each run has one contract (or none), and none,
    all or some of its bars are spikes. Prices and volumes are arbitrary floats."""
    anchor = draw(st.sampled_from(ANCHORS))
    ts = anchor - draw(st.integers(0, 3000)) * MIN
    rng = random.Random(draw(st.integers(0, 2**32)))  # noqa: S311
    rows = []
    runs = draw(
        st.lists(
            st.tuples(
                st.one_of(st.just(0), st.integers(1, 20), st.integers(100, 2500)),  # hole before
                st.integers(1, 90),  # length
                st.sampled_from([None, "ESH7", "ESM7"]),
                st.sampled_from(["none", "all", "mixed"]),
            ),
            min_size=1,
            max_size=10,
        )
    )
    for hole, length, contract, spikes in runs:
        ts += hole * MIN
        for _ in range(length):
            a, b, c, d = sorted(rng.uniform(0.001, 100_000.0) for _ in range(4))
            o, close = rng.sample([b, c], 2)
            rows.append(
                (
                    ts,
                    o,
                    d,
                    a,
                    close,
                    rng.choice([0.0, rng.random(), rng.uniform(0, 1e9)]),
                    contract,
                    spikes == "all" or (spikes == "mixed" and rng.random() < 0.5),
                )
            )
            ts += MIN
    return pl.DataFrame(rows, schema=CANDLE_SCHEMA, orient="row")


def assert_same_bars(got: pl.DataFrame, want: pl.DataFrame) -> None:
    """Every column exact, except the volume: the two add in another order."""
    assert got.schema == want.schema
    assert got.drop("v").equals(want.drop("v")), f"{got}\n{want}"
    for a, b in zip(got["v"].to_list(), want["v"].to_list(), strict=True):
        assert math.isclose(a, b, rel_tol=1e-12, abs_tol=0), (a, b)


def _check(s: CandleSession, instrument_id: int, base: Timeframe) -> None:
    first, last = s.first_ts(instrument_id, base), s.latest_ts(instrument_id, base)
    assert first is not None
    assert last is not None
    for tf in higher_timeframes(base):
        lo, hi = bucket_start(first, tf), bucket_end(last, tf)
        want = resample(s.read_range(instrument_id, base, lo, hi), tf)
        assert_same_bars(s.resampled(instrument_id, base, tf, lo, hi), want)


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(bars=minute_frames())
def test_the_database_builds_the_bars_of_resample(
    pool: ConnectionPool, inst: Instrument, bars: pl.DataFrame
) -> None:
    with PostgresCandleStore(pool).session() as s:
        s.upsert(inst.id, Timeframe.M1, bars)
        _check(s, inst.id, Timeframe.M1)
        # And over daily bars, as a backfill of daily history uses them.
        daily = resample(bars, Timeframe.D1).unique("ts_open", keep="first", maintain_order=True)
        s.upsert(inst.id, Timeframe.D1, daily)
        _check(s, inst.id, Timeframe.D1)
        raise psycopg.Rollback  # every example starts from an empty series


def test_a_range_without_bars_gives_none(pool: ConnectionPool, inst: Instrument) -> None:
    start = ANCHORS[0]
    with PostgresCandleStore(pool).session() as s:
        got = s.resampled(inst.id, Timeframe.M1, Timeframe.W1, start, start + timedelta(days=7))
    assert got.is_empty()
    assert dict(got.schema) == CANDLE_SCHEMA
