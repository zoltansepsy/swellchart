"""The database's resampling (`CandleSession.resampled`) against `resample`, and the live ingest
on Postgres. They need a database with the migrations applied: set SWELLCHART_TEST_DATABASE_URL
(see the README) or they are skipped."""

from __future__ import annotations

import math
import os
import random
import threading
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
from swellchart.data.quality import SPIKE_HISTORY_BARS
from swellchart.data.resample import resample
from swellchart.data.service import CandleService
from swellchart.data.store import CandleSession, PostgresCandleStore, _PgSession
from swellchart.data.timeframes import ORDER, bucket_end, bucket_start, higher_timeframes
from swellchart.domain import InstrumentKind, Timeframe
from swellchart.settings import DataSettings
from tests.data_fakes import MemoryCandleStore, flat_bars
from tests.pg_traffic import Traffic, traffic_pool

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


# The live ingest -----------------------------------------------------------------------------


@pytest.fixture
def venues(pool: ConnectionPool) -> Iterator[tuple[Instrument, Instrument]]:
    """Two markets of one asset."""
    pair = _create(pool), _create(pool)
    yield pair
    for instrument in pair:
        _delete(pool, instrument)


def _peered(a: Instrument, b: Instrument) -> DataSettings:
    return DataSettings().model_copy(update={"spike_peers": {a.key: [b.key], b.key: [a.key]}})


def _market(start: datetime, n: int, seed: int) -> pl.DataFrame:
    """`n` minutes with random volumes and, now and then, a bar 30 times too wide."""
    rng = random.Random(seed)  # noqa: S311
    rows = []
    for i in range(n):
        o, c = 100 + rng.random(), 100 + rng.random()
        half = 30.0 if i > 20 and rng.random() < 0.03 else 1.0
        row = (start + i * MIN, o, max(o, c) + half, min(o, c) - half, c, rng.random())
        rows.append((*row, None, False))
    return pl.DataFrame(rows, schema=CANDLE_SCHEMA, orient="row")


def _stored(pool: ConnectionPool, instrument: Instrument, tf: Timeframe) -> pl.DataFrame:
    store = PostgresCandleStore(pool)
    frame = store.read_candles(instrument.id, tf, start=None, end=None, limit=1_000_000)
    return frame.reverse()


def test_two_writers(pool: ConnectionPool, venues: tuple[Instrument, Instrument]) -> None:
    assert URL is not None
    start = datetime(2026, 11, 8, 22, 0, tzinfo=UTC)  # two hours before a Monday
    bars = {venue.id: _market(start, 300, seed) for seed, venue in enumerate(venues)}
    now = start + timedelta(days=1)
    settings_ = _peered(*venues)
    queue = [(v, bars[v.id].slice(at, 7)) for at in range(0, 300, 7) for v in venues]
    errors: list[BaseException] = []

    def write(chunks: list[tuple[Instrument, pl.DataFrame]]) -> None:
        try:
            with ConnectionPool(URL, min_size=1, max_size=2, open=True) as own:
                service = CandleService(PostgresCandleStore(own), settings_)
                for venue, chunk in chunks:
                    service.ingest(venue, chunk, now=now)
        except BaseException as exc:
            errors.append(exc)

    # Each writer takes every other minute-chunk of both markets.
    halves = [queue[0::4] + queue[1::4], queue[2::4] + queue[3::4]]
    halves = [sorted(h, key=lambda q: (q[1]["ts_open"][0], q[0].id)) for h in halves]
    threads = [threading.Thread(target=write, args=[half]) for half in halves]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    assert not errors
    assert not any(thread.is_alive() for thread in threads)

    alone = MemoryCandleStore(list(venues))
    service = CandleService(alone, settings_)
    for venue, chunk in queue:
        service.ingest(venue, chunk, now=now)
    for venue in venues:
        minutes = _stored(pool, venue, Timeframe.M1)
        assert minutes.equals(alone.frame(venue, Timeframe.M1))
        assert minutes["is_spike"].sum() > 0
        for tf in ORDER[1:]:
            assert_same_bars(_stored(pool, venue, tf), resample(minutes, tf))


def test_live_bars_equal_a_rebuild(pool: ConnectionPool, inst: Instrument) -> None:
    start = datetime(2026, 11, 30, 23, 0, tzinfo=UTC)  # a Monday, into December
    store = PostgresCandleStore(pool)
    service = CandleService(store, DataSettings())
    bars = _market(start, 90, 3)
    for at in range(bars.height):
        service.ingest(inst, bars.slice(at, 1), now=start + timedelta(days=1))
    live = {tf: _stored(pool, inst, tf) for tf in ORDER[1:]}
    service.rebuild(inst, start, start + timedelta(minutes=90))
    for tf, frame in live.items():
        assert frame.equals(_stored(pool, inst, tf)), tf
    with pool.connection() as conn:
        conn.execute("delete from candle where instrument_id = %s", [inst.id])


# The higher bars of a full week (672 + 168 + 42 + 7 + 1) and a few single values.
ROWS_A_WEEK = 950


def _drop_minutes(pool: ConnectionPool, instrument: Instrument, lo: datetime, hi: datetime) -> None:
    with pool.connection() as conn:
        conn.execute(
            "delete from candle where instrument_id = %s and tf = '1m' "
            "and ts_open >= %s and ts_open < %s",
            [instrument.id, lo, hi],
        )


def test_a_rebuilt_week_reads_no_minutes(
    pool: ConnectionPool, venues: tuple[Instrument, Instrument]
) -> None:
    """A full week, then the same week partly archived at both ends, then gone: the rows read
    stay few, and the bars are those `resample` makes (a rebuild in memory)."""
    assert URL is not None
    instrument = venues[0]
    week = datetime(2026, 11, 9, tzinfo=UTC)
    end = week + timedelta(days=7)
    bars = _market(week, 7 * 24 * 60, 5)
    memory = MemoryCandleStore([instrument])
    for store in (memory, PostgresCandleStore(pool)):
        with store.session() as s:
            s.upsert(instrument.id, Timeframe.M1, bars)
    traffic = Traffic()
    with traffic_pool(URL, traffic) as counted:
        services = [
            CandleService(memory, DataSettings()),
            CandleService(PostgresCandleStore(counted), DataSettings()),
        ]

        def rebuild() -> None:
            traffic.clear()
            for service in services:
                service.rebuild(instrument, week, end)
            assert traffic.total_rows() <= ROWS_A_WEEK, traffic.rows
            for tf in ORDER[1:]:
                assert_same_bars(_stored(pool, instrument, tf), memory.frame(instrument, tf))

        rebuild()
        lo, hi = week + timedelta(days=2, minutes=7), end - timedelta(days=1, minutes=7)
        _drop_minutes(pool, instrument, week, lo)
        _drop_minutes(pool, instrument, hi, end)
        key = (instrument.id, Timeframe.M1)
        memory.bars[key] = memory.bars[key].filter(
            (pl.col("ts_open") >= lo) & (pl.col("ts_open") < hi)
        )
        rebuild()
        # No minutes left: the higher bars stay.
        kept = {tf: _stored(pool, instrument, tf) for tf in ORDER[1:]}
        _drop_minutes(pool, instrument, week, end)
        services[1].rebuild(instrument, week, end)
        for tf, frame in kept.items():
            assert frame.height > 0
            assert frame.equals(_stored(pool, instrument, tf)), tf


def test_a_delete_during_a_rebuild_rolls_the_week_back(
    pool: ConnectionPool, inst: Instrument, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A delete that takes no lock, just after the 15m bars are written."""
    week = datetime(2026, 11, 16, tzinfo=UTC)
    end = week + timedelta(days=7)
    store = PostgresCandleStore(pool)
    service = CandleService(store, DataSettings())
    with store.session() as s:
        s.upsert(inst.id, Timeframe.M1, _market(week, 2 * 24 * 60, 7))
    service.rebuild(inst, week, end)
    kept = {tf: _stored(pool, inst, tf) for tf in ORDER[1:]}
    replace_range = _PgSession.replace_range

    def replace_then_delete(
        self: _PgSession,
        instrument_id: int,
        tf: Timeframe,
        lo: datetime,
        hi: datetime,
        bars: pl.DataFrame,
    ) -> None:
        replace_range(self, instrument_id, tf, lo, hi, bars)
        if tf is Timeframe.M15:
            _drop_minutes(pool, inst, week, end)

    monkeypatch.setattr(_PgSession, "replace_range", replace_then_delete)
    with pytest.raises(RuntimeError, match="changed while it was rebuilt"):
        service.rebuild(inst, week, end)
    assert _stored(pool, inst, Timeframe.M1).is_empty()
    for tf, frame in kept.items():
        assert frame.height > 0
        assert frame.equals(_stored(pool, inst, tf)), tf
    with pool.connection() as conn:
        conn.execute("delete from candle where instrument_id = %s", [inst.id])


def test_a_rebuild_does_not_depend_on_the_session_time_zone(
    pool: ConnectionPool, inst: Instrument
) -> None:
    """The last minute left is the one before Budapest's clocks go back, and the higher bars of
    the minutes after it (archived) must stay."""
    assert URL is not None
    week = datetime(2026, 10, 19, tzinfo=UTC)
    end = week + timedelta(days=7)
    cut = datetime(2026, 10, 25, 1, 0, tzinfo=UTC)
    store = PostgresCandleStore(pool)
    with store.session() as s:
        s.upsert(inst.id, Timeframe.M1, _market(week, 7 * 24 * 60, 9))
    CandleService(store, DataSettings()).rebuild(inst, week, end)
    _drop_minutes(pool, inst, cut, end)
    CandleService(store, DataSettings()).rebuild(inst, week, end)
    want = {tf: _stored(pool, inst, tf) for tf in ORDER[1:]}
    budapest = {"options": "-c timezone=Europe/Budapest"}
    with ConnectionPool(URL, min_size=1, max_size=1, kwargs=budapest, open=True) as local:
        CandleService(PostgresCandleStore(local), DataSettings()).rebuild(inst, week, end)
    for tf, frame in want.items():
        assert frame.equals(_stored(pool, inst, tf)), tf
    with pool.connection() as conn:
        conn.execute("delete from candle where instrument_id = %s", [inst.id])


@pytest.mark.parametrize(
    "now",
    [
        datetime(2026, 12, 27, 23, 59, tzinfo=UTC),  # Sunday: a full week is stored
        datetime(2026, 12, 28, 0, 1, tzinfo=UTC),  # Monday: the week has just begun
    ],
)
@pytest.mark.parametrize("wide", [False, True])
def test_a_minute_reads_a_fixed_number_of_rows(
    pool: ConnectionPool, venues: tuple[Instrument, Instrument], now: datetime, wide: bool
) -> None:
    assert URL is not None
    newest = now - MIN
    start = bucket_start(now, Timeframe.W1) - timedelta(days=1)
    stored = (newest - start) // MIN
    with PostgresCandleStore(pool).session() as s:
        for venue in venues:
            s.upsert(venue.id, Timeframe.M1, flat_bars(start, stored))
    traffic = Traffic()
    budget = 60 + (2 * SPIKE_HISTORY_BARS if wide else 0)
    with traffic_pool(URL, traffic) as counted:
        service = CandleService(PostgresCandleStore(counted), _peered(*venues))
        for i, venue in enumerate(venues):
            half = 20.0 if wide and i == 0 else 0.5
            traffic.clear()
            service.ingest(venue, flat_bars(newest, 1, half_range=half), now=now)
            rows = traffic.total_rows(without=["from instrument"])
            assert 0 < rows <= budget, traffic.rows
    assert _stored(pool, venues[0], Timeframe.M1)["is_spike"].to_list()[-1] is wide
