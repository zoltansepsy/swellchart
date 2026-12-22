"""Integration tests for the gap read store on Postgres (SWELLCHART_TEST_DATABASE_URL, else
skipped). Temporary instruments only."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from psycopg_pool import ConnectionPool

from swellchart.data.frame import Instrument
from swellchart.domain import (
    BreakKind,
    Direction,
    GapKind,
    GapSource,
    GapStatus,
    GapTier,
    Timeframe,
)
from swellchart.gaps.read_store import GapFilter, PostgresGapReader
from tests.test_gap_fills_pg import drop, make_instrument

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

H = timedelta(hours=1)
T0 = datetime(2026, 12, 1, tzinfo=UTC)
NOW = datetime(2026, 12, 20, tzinfo=UTC)


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=4, open=True) as pool:
        yield pool


@pytest.fixture
def es(pool: ConnectionPool) -> Iterator[Instrument]:
    inst = make_instrument(pool, "continuous", "cme", "cme-equity-index")
    yield inst
    drop(pool, inst)


@pytest.fixture
def reader(pool: ConnectionPool) -> PostgresGapReader:
    return PostgresGapReader(pool)


def add_gap(
    pool: ConnectionPool,
    inst: Instrument,
    formed_at: datetime,
    *,
    kind: str = "cme_session",
    tier: str = "primary",
    tf: str | None = None,
    direction: str | None = "up",
    low: float | None = 100.0,
    high: float | None = 101.0,
    target: float = 100.0,
    status: str = "open",
    filled_at: datetime | None = None,
    hidden: bool = False,
    source: str = "computed",
    track: bool = False,
) -> int:
    with pool.connection() as conn:
        row = conn.execute(
            "insert into gap (instrument_id, kind, tier, tf, formed_at, direction, zone_low, "
            "zone_high, fill_target, contract_symbol, status, fill_pct, filled_at, hidden, source) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'ESH7', %s, %s, %s, %s, %s) returning id",
            [
                inst.id, kind, tier, tf, formed_at, direction, low, high, target, status,
                1.0 if status == "filled" else 0.0, filled_at, hidden, source,
            ],
        ).fetchone()  # fmt: skip
        assert row is not None
        if track:
            conn.execute(
                "insert into gap_fill (gap_id, formed_at, direction, zone_low, zone_high, "
                "fill_target, contract_symbol, checkpoint_at, seg_low, seg_high, deepest, farthest)"
                " values (%s, %s, %s, %s, %s, %s, 'ESH7', %s, 100, 100, 100, 100)",
                [row[0], formed_at, direction, low, high, target, formed_at + H],
            )
    return int(row[0])


def set_watermark(pool: ConnectionPool, inst: Instrument, at: datetime) -> None:
    with pool.connection() as conn:
        conn.execute(
            "insert into gap_fill_watermark (instrument_id, tracked_until) values (%s, %s) "
            "on conflict (instrument_id) do update set tracked_until = excluded.tracked_until, "
            "updated_at = clock_timestamp()",
            [inst.id, at],
        )


def only(inst: Instrument, **kw: Any) -> GapFilter:
    return GapFilter(instrument_ids=(inst.id,), **kw)


def test_list_gaps_filters_order_and_total(
    pool: ConnectionPool, reader: PostgresGapReader, es: Instrument
) -> None:
    a = add_gap(pool, es, T0)
    b = add_gap(
        pool,
        es,
        T0 + 2 * H,
        kind="maintenance",
        tier="minor",
        status="filled",
        filled_at=T0 + 3 * H,
    )
    c = add_gap(pool, es, T0 + H, kind="fvg", tier="minor", tf="1h", hidden=True)
    d = add_gap(
        pool, es, T0 + 4 * H, direction=None, low=None, high=None, source="seed", kind="cme_session"
    )
    page = reader.list_gaps(only(es), limit=10, offset=0)
    assert [r.id for r in page.rows] == [b, a]
    assert page.total == 2
    assert [r.id for r in reader.list_gaps(only(es), limit=1, offset=1).rows] == [a]
    assert reader.list_gaps(only(es), limit=1, offset=1).total == 2
    assert [r.id for r in reader.list_gaps(only(es, hidden="hidden"), limit=9, offset=0).rows] == [
        c
    ]
    all_rows = reader.list_gaps(only(es, hidden="all", source=None), limit=9, offset=0).rows
    assert [r.id for r in all_rows] == [d, b, c, a]
    seed = all_rows[0]
    assert (seed.direction, seed.zone_low, seed.source, seed.tracked) == (
        None, None, GapSource.SEED, False,
    )  # fmt: skip

    def ids(**kw: Any) -> list[int]:
        f = only(es, hidden="all", **kw)
        return [r.id for r in reader.list_gaps(f, limit=9, offset=0).rows]

    assert ids(kinds=(GapKind.MAINTENANCE,)) == [b]
    assert ids(tiers=(GapTier.MINOR,)) == [b, c]
    assert ids(statuses=(GapStatus.FILLED,)) == [b]
    assert ids(tfs=(Timeframe.H1,)) == [c]
    assert ids(directions=(Direction.DOWN,)) == []
    assert ids(formed_from=T0 + H, formed_to=T0 + 2 * H) == [c]
    assert ids(source=GapSource.SEED) == [d]
    assert ids(ids=(a, c), source=None) == [c, a]
    assert ids(ids=(d,)) == []
    assert ids(ids=(d,), source=None) == [d]
    assert ids(ids=(999_999,), source=None) == []


def test_tracked_follows_the_checkpoint_identity(
    pool: ConnectionPool, reader: PostgresGapReader, es: Instrument
) -> None:
    tracked = add_gap(pool, es, T0, track=True)
    untracked = add_gap(pool, es, T0 + H)
    changed = add_gap(pool, es, T0 + 2 * H, track=True)
    with pool.connection() as conn:
        conn.execute("update gap set zone_high = 105 where id = %s", [changed])
    rows = {r.id: r.tracked for r in reader.list_gaps(only(es), limit=9, offset=0).rows}
    assert rows == {tracked: True, untracked: False, changed: False}


def test_fill_observations_seconds(
    pool: ConnectionPool, reader: PostgresGapReader, es: Instrument
) -> None:
    other = make_instrument(pool, "continuous", "cme", "cme-equity-index")
    try:
        add_gap(pool, es, T0, status="filled", filled_at=T0 + 5 * H, track=True)
        add_gap(pool, es, T0 + H, status="filled", filled_at=T0 + H, track=True)
        add_gap(pool, es, T0 + 2 * H, track=True, hidden=True)
        add_gap(
            pool,
            es,
            T0 + 3 * H,
            kind="fvg",
            tier="minor",
            tf="1h",
            direction="down",
            low=99,
            high=100,
            target=100,
        )
        add_gap(pool, es, T0 + 4 * H, direction=None, low=None, high=None, source="seed")
        add_gap(pool, other, T0 + 2 * H, status="partial")
        set_watermark(pool, es, T0 + 10 * H)
        by_secs = {
            r.seconds: r for r in reader.fill_observations(only(es, hidden="all", source=None), NOW)
        }
        assert set(by_secs) == {5 * 3600, 0, 8 * 3600, 7 * 3600}
        assert by_secs[5 * 3600].filled
        assert by_secs[0].filled
        assert not by_secs[8 * 3600].filled
        assert by_secs[8 * 3600].tracked
        assert not by_secs[7 * 3600].tracked  # the FVG has no checkpoint
        assert by_secs[7 * 3600].tf is Timeframe.H1
        assert by_secs[7 * 3600].size == pytest.approx(1 / 100)
        # An open gap on an instrument without a watermark is followed until now.
        (row,) = reader.fill_observations(only(other), NOW)
        assert row.seconds == int((NOW - (T0 + 2 * H)).total_seconds())
        # A future watermark is capped at now; one before the gap forms floors at 0.
        set_watermark(pool, other, NOW + timedelta(days=2))
        (row,) = reader.fill_observations(only(other), NOW)
        assert row.seconds == int((NOW - (T0 + 2 * H)).total_seconds())
        set_watermark(pool, other, T0)
        (row,) = reader.fill_observations(only(other), NOW)
        assert row.seconds == 0
    finally:
        drop(pool, other)


def test_stats_version_moves(
    pool: ConnectionPool, reader: PostgresGapReader, es: Instrument
) -> None:
    v0 = reader.stats_version()
    set_watermark(pool, es, T0)
    v1 = reader.stats_version()
    assert v1 != v0
    set_watermark(pool, es, T0 + H)
    v2 = reader.stats_version()
    assert v2 != v1
    # Every watermark counts, not only the newest: a save that commits later but started earlier
    # for another instrument changes the version too.
    other = make_instrument(pool, "continuous", "cme", "cme-equity-index")
    try:
        set_watermark(pool, other, T0)
        v_other = reader.stats_version()
        assert v_other != v2
        with pool.connection() as conn:
            conn.execute(
                "update gap_fill_watermark set updated_at = updated_at - interval '1 hour' "
                "where instrument_id = %s",
                [other.id],
            )
        assert reader.stats_version() != v_other
    finally:
        drop(pool, other)
    v2 = reader.stats_version()
    add_gap(pool, es, T0)
    assert reader.stats_version() != v2
    assert reader.watermarks()[es.id] == T0 + H


def test_seed_inputs(pool: ConnectionPool, reader: PostgresGapReader, es: Instrument) -> None:
    week = datetime(2026, 12, 14, tzinfo=UTC)
    inside = add_gap(pool, es, week + H)
    add_gap(pool, es, week + 2 * H, kind="fvg", tier="minor", tf="1h")
    add_gap(pool, es, week - timedelta(days=30))
    seed = add_gap(pool, es, week, direction=None, low=None, high=None, source="seed")
    with pool.connection() as conn:
        for kind, close in [
            ("weekend", week),
            ("unscheduled", week + H),
            ("daily_maint", week - timedelta(days=30)),
        ]:
            conn.execute(
                "insert into session_break (instrument_id, contract_symbol, ts_close, ts_reopen, "
                "kind, last_price_before, first_price_after, notes) values "
                "(%s, 'ESH7', %s, %s, %s, 100, 101, 'n')",
                [es.id, close, close + H, kind],
            )
    set_watermark(pool, es, week + 5 * H)
    got = reader.seed_inputs(es.id, week - timedelta(days=1), week + timedelta(days=7))
    assert [g.id for g in got.gaps] == [inside]
    assert got.gaps[0].tracked is False
    assert [b.kind for b in got.breaks] == [BreakKind.WEEKEND]
    assert got.breaks[0].notes == "n"
    assert got.history == (week - timedelta(days=30), week + H)
    assert got.seed_ids == {week: seed}
    assert got.tracked_until == week + 5 * H


def test_a_final_checkpoint_with_an_open_row_is_not_tracked(
    pool: ConnectionPool, reader: PostgresGapReader, es: Instrument
) -> None:
    gid = add_gap(pool, es, T0, track=True)
    with pool.connection() as conn:
        conn.execute("update gap_fill set filled_at = %s where gap_id = %s", [T0 + H, gid])
    assert [r.tracked for r in reader.list_gaps(only(es), limit=9, offset=0).rows] == [False]
    (row,) = reader.fill_observations(only(es), NOW)
    assert row.tracked is False
    with pool.connection() as conn:
        conn.execute(
            "update gap set status = 'filled', fill_pct = 1, filled_at = %s where id = %s",
            [T0 + H, gid],
        )
    assert [r.tracked for r in reader.list_gaps(only(es), limit=9, offset=0).rows] == [True]


def test_open_gap_ids_keeps_only_the_gaps_that_are_open(
    pool: ConnectionPool, reader: PostgresGapReader, es: Instrument
) -> None:
    open_one = add_gap(pool, es, T0)
    filled = add_gap(pool, es, T0 + H, status="filled", filled_at=T0 + 3 * H)
    partial = add_gap(pool, es, T0 + 2 * H, status="partial")
    assert reader.open_gap_ids([open_one, filled, partial, 99_999_999]) == {open_one, partial}
    assert reader.open_gap_ids([filled]) == set()
    assert reader.open_gap_ids([]) == set()
    assert reader.open_gap_ids([open_one, open_one]) == {open_one}


def test_the_filled_window(pool: ConnectionPool, reader: PostgresGapReader, es: Instrument) -> None:
    add_gap(pool, es, T0)
    first = add_gap(pool, es, T0 + H, status="filled", filled_at=T0 + 5 * H)
    add_gap(pool, es, T0 + 2 * H, status="filled", filled_at=T0 + 9 * H)
    f = only(es, filled_from=T0 + 5 * H, filled_to=T0 + 9 * H)
    assert [r.id for r in reader.list_gaps(f, limit=9, offset=0).rows] == [first]
