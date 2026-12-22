"""Integration tests for the fill and FVG stores on Postgres. They need a database with the
migrations applied: set SWELLCHART_TEST_DATABASE_URL (see the README) or they are skipped."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.alerts.engine import _too_old
from swellchart.alerts.model import FeedEvent
from swellchart.data.frame import Instrument
from swellchart.data.step import LoadBars
from swellchart.data.store import PostgresCandleStore
from swellchart.db import exact_connection
from swellchart.domain import (
    Direction,
    EventType,
    GapKind,
    GapStatus,
    GapTier,
    InstrumentKind,
    Timeframe,
)
from swellchart.gaps.fill_store import FILL_LOCK_NAMESPACE, FillWrite, PostgresFillStore
from swellchart.gaps.fill_tracker import FillTracker, PostgresMonths, track_history
from swellchart.gaps.fills import FillGap, FillResult, FillState
from swellchart.gaps.fvg import FoundFvg
from swellchart.gaps.fvg_step import DetectFvgs, FvgResult
from swellchart.gaps.fvg_store import FvgScope, Hide, PostgresFvgStore
from swellchart.gaps.job import StoreMinutes
from swellchart.gaps.reconcile import Desired
from swellchart.gaps.store import PostgresGapStore, Scope
from swellchart.pipeline import BarClose, Step, run_bar_close
from swellchart.settings import AnalysisSettings
from tests.data_fakes import minute_bars
from tests.test_fvg_step import LEVELS, level_rows
from tests.test_session_gaps_pg import brk, gap

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="SWELLCHART_TEST_DATABASE_URL is not set")

T0 = datetime(2026, 12, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)
MIN = timedelta(minutes=1)
H1 = Timeframe.H1


def z(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


@pytest.fixture
def pool() -> Iterator[ConnectionPool]:
    assert URL is not None
    with ConnectionPool(URL, min_size=1, max_size=4, open=True) as pool:
        yield pool


def make_instrument(pool: ConnectionPool, kind: str, venue: str, profile: str | None) -> Instrument:
    symbol = f"T{uuid4().hex[:8]}"
    with pool.connection() as conn:
        row = conn.execute(
            "insert into instrument (symbol, venue, kind, tick_size, multiplier, "
            "session_profile_id) values (%s, %s, %s, 0.25, 1, %s) returning id, key",
            [symbol, venue, kind, profile],
        ).fetchone()
    assert row is not None
    return Instrument(row[0], row[1], symbol, venue, InstrumentKind(kind), 0.25, 1, profile, True)


def drop(pool: ConnectionPool, inst: Instrument) -> None:
    with pool.connection() as conn:
        conn.execute("delete from event where payload->>'instrument' = %s", [inst.key])
        conn.execute("delete from gap_fill_watermark where instrument_id = %s", [inst.id])
        conn.execute("delete from gap where instrument_id = %s", [inst.id])
        conn.execute("delete from session_break where instrument_id = %s", [inst.id])
        conn.execute("delete from candle where instrument_id = %s", [inst.id])
        conn.execute("delete from candle_change where instrument_id = %s", [inst.id])
        conn.execute("delete from candle_version where instrument_id = %s", [inst.id])
        conn.execute("delete from instrument where id = %s", [inst.id])


@pytest.fixture
def es(pool: ConnectionPool) -> Iterator[Instrument]:
    inst = make_instrument(pool, "continuous", "cme", "cme-equity-index")
    yield inst
    drop(pool, inst)


@pytest.fixture
def btc(pool: ConnectionPool) -> Iterator[Instrument]:
    inst = make_instrument(pool, "spot", "binance", None)
    yield inst
    drop(pool, inst)


def rows(pool: ConnectionPool, sql: str, *params: object) -> list[tuple[Any, ...]]:
    with exact_connection(pool) as conn:
        return conn.execute(sql, list(params)).fetchall()


def add_gap(
    pool: ConnectionPool,
    inst: Instrument,
    formed_at: datetime,
    *,
    source: str = "computed",
    zone: tuple[float, float] = (100.0, 110.0),
) -> int:
    seed = source == "seed"
    with pool.connection() as conn:
        row = conn.execute(
            "insert into gap (instrument_id, kind, tier, formed_at, direction, zone_low, "
            "zone_high, fill_target, contract_symbol, source) values (%s, 'cme_session', "
            "'primary', %s, %s, %s, %s, %s, 'Z', %s) returning id",
            [
                inst.id, formed_at, None if seed else "up", None if seed else zone[0],
                None if seed else zone[1], zone[0], source,
            ],
        ).fetchone()  # fmt: skip
    assert row is not None
    return int(row[0])


def write(
    gap_id: int,
    formed_at: datetime,
    status: GapStatus,
    *,
    zone: tuple[float, float] = (100.0, 110.0),
    filled_at: datetime | None = None,
    cp_at: datetime | None = None,
    contract: str | None = "Z",
    may_emit: bool = True,
    pct: float = 0.5,
) -> FillWrite:
    g = FillGap(
        gap_id, GapKind.CME_SESSION, GapTier.PRIMARY, Direction.UP, zone[0], zone[1], zone[0],
        contract, formed_at,
    )  # fmt: skip
    state = FillState("Z", 105.0, 112.0, 105.0, 112.0, filled_at)
    cp = cp_at or filled_at or formed_at
    return FillWrite(
        g, None, FillResult(status, 1.0 if filled_at else pct, filled_at, 2.0), cp, state, True,
        may_emit,
    )  # fmt: skip


def test_the_fill_store_round_trip(pool: ConnectionPool, es: Instrument) -> None:
    store = PostgresFillStore(pool)
    formed = z(2026, 12, 13, 23, 1)
    exact = 100.00000000000001
    gid = add_gap(pool, es, formed, zone=(exact, 110.0))
    seed = add_gap(pool, es, formed + HOUR, source="seed")
    assert [t.gap.id for t in store.trackable(es.id)] == [gid]  # seed rows are not tracked
    assert store.watermark(es.id) is None
    w = write(gid, formed, GapStatus.PARTIAL, zone=(exact, 110.0))
    out = store.save(es, [w], z(2026, 12, 20), emit_events=False)
    assert (out.rows_changed, out.checkpoints, out.stale, out.events) == (1, 1, 0, 0)
    assert store.watermark(es.id) == z(2026, 12, 20)
    row = rows(pool, "select status, fill_pct, zone_low from gap where id = %s", gid)[0]
    assert row == ("partial", 0.5, exact)
    (t,) = store.trackable(es.id)
    assert t.checkpoint is not None
    assert t.checkpoint[1] == w.checkpoint  # exact floats and all
    # An older run never lowers the watermark.
    store.save(es, [], z(2026, 12, 19), emit_events=False)
    assert store.watermark(es.id) == z(2026, 12, 20)
    # A final checkpoint is no longer loaded; computed() still lists it, without a checkpoint.
    done = write(gid, formed, GapStatus.FILLED, zone=(exact, 110.0), filled_at=z(2026, 12, 14, 1))
    store.save(es, [done], z(2026, 12, 21), emit_events=False)
    assert store.trackable(es.id) == []
    assert [t.gap.id for t in store.computed(es.id, None)] == [gid]
    assert store.computed(es.id, None)[0].checkpoint is None
    assert store.computed(es.id, formed + MIN) == []
    assert seed not in [t.gap.id for t in store.computed(es.id, None)]


def test_a_gap_revised_by_the_session_gap_store_is_dropped_as_stale_and_tracked_again(
    pool: ConnectionPool, es: Instrument
) -> None:
    gaps = PostgresGapStore(pool)
    store = PostgresFillStore(pool)
    scope = Scope(z(2026, 12, 1), z(2026, 12, 20))
    gaps.apply(es, scope, [Desired(brk(), gap())], None, emit_events=False)
    (t,) = store.trackable(es.id)
    w = write(
        t.gap.id, t.gap.formed_at, GapStatus.PARTIAL, zone=(t.gap.zone_low, t.gap.zone_high),
        contract=t.gap.contract_symbol,
    )  # fmt: skip
    store.save(es, [w], z(2026, 12, 20), emit_events=False)
    assert store.trackable(es.id)[0].checkpoint is not None
    (t2,) = store.trackable(es.id)
    # #15 revises the gap between our read and our write.
    gaps.apply(es, scope, [Desired(brk(after=6090.0), gap(after=6090.0))], None, emit_events=False)
    g2 = t2.gap
    w2 = write(
        g2.id, g2.formed_at, GapStatus.FILLED, filled_at=z(2026, 12, 14),
        zone=(g2.zone_low, g2.zone_high), contract=g2.contract_symbol,
    )  # fmt: skip
    out = store.save(es, [w2], z(2026, 12, 21), emit_events=False)
    assert out.stale == 1
    assert rows(pool, "select status from gap where id = %s", t.gap.id) == [("open",)]
    again = store.trackable(es.id)
    assert [x.checkpoint for x in again] == [None]  # the identity changed: tracked from the start
    # A gap deleted by #15 takes its checkpoint along.
    store.save(es, [write(t.gap.id, again[0].gap.formed_at, GapStatus.PARTIAL,
                          zone=(again[0].gap.zone_low, again[0].gap.zone_high),
                          contract=again[0].gap.contract_symbol)],
               z(2026, 12, 22), emit_events=False)  # fmt: skip
    gaps.apply(es, scope, [], None, emit_events=False)
    assert rows(pool, "select count(*) from gap_fill where gap_id = %s", t.gap.id) == [(0,)]


def test_events_for_a_primary_transition(pool: ConnectionPool, es: Instrument) -> None:
    store = PostgresFillStore(pool)
    formed = z(2026, 12, 13, 23, 1)
    gid = add_gap(pool, es, formed)
    w = write(gid, formed, GapStatus.FILLED, filled_at=z(2026, 12, 14, 2))
    store.save(es, [w], z(2026, 12, 21), emit_events=True)
    ev = rows(
        pool,
        "select ref_id, payload from event where type = 'gap' and payload->>'instrument' = %s",
        es.key,
    )
    assert [(r[0], r[1]["action"], r[1]["status"]) for r in ev] == [(str(gid), "filled", "filled")]
    # No event when the run may not emit, or the status did not change.
    store.save(es, [w], z(2026, 12, 22), emit_events=True)
    quiet = add_gap(pool, es, formed + HOUR)
    store.save(es, [write(quiet, formed + HOUR, GapStatus.PARTIAL, may_emit=False)],
               z(2026, 12, 22), emit_events=True)  # fmt: skip
    assert len(rows(pool, "select 1 from event where payload->>'instrument' = %s", es.key)) == 1


def test_save_waits_for_the_instrument_lock(pool: ConnectionPool, es: Instrument) -> None:
    store = PostgresFillStore(pool)
    formed = z(2026, 12, 13, 23, 1)
    gid = add_gap(pool, es, formed)
    done = threading.Event()

    def work() -> None:
        store.save(es, [write(gid, formed, GapStatus.PARTIAL)], z(2026, 12, 20), emit_events=False)
        done.set()

    with pool.connection() as holder, holder.transaction():
        holder.execute(
            "select pg_advisory_xact_lock(%s::int, %s::int)", [FILL_LOCK_NAMESPACE, es.id]
        )
        t = threading.Thread(target=work)
        t.start()
        time.sleep(0.5)
        assert not done.is_set()
    t.join(timeout=10)
    assert done.is_set()


def found(formed_at: datetime, *, low: float = 101.0, high: float = 109.0) -> FoundFvg:
    return FoundFvg(H1, formed_at - HOUR, formed_at, Direction.UP, low, high, low, None, 2.0)


def test_the_fvg_store_inserts_revises_deletes_and_hides(
    pool: ConnectionPool, btc: Instrument
) -> None:
    store = PostgresFvgStore(pool)
    fills = PostgresFillStore(pool)
    a, b, c = T0 + 10 * HOUR, T0 + 20 * HOUR, T0 + 30 * HOUR
    out = store.reconcile(btc, H1, FvgScope(None, c), [found(a), found(b), found(c)], Hide(a))
    assert (out.inserted, out.revised, out.deleted) == (3, 0, 0)
    q = "select formed_at, hidden, tier, kind, tf from gap where instrument_id = %s order by 1"
    assert [(r[1], r[2], r[3], r[4]) for r in rows(pool, q, btc.id)] == [
        (True, "minor", "fvg", "1h"), (False, "minor", "fvg", "1h"), (False, "minor", "fvg", "1h"),
    ]  # fmt: skip
    # Track one so it has a checkpoint, then revise it: the fill state and checkpoint reset.
    (t,) = [x for x in fills.trackable(btc.id) if x.gap.formed_at == b]
    fills.save(
        btc,
        [write(t.gap.id, b, GapStatus.PARTIAL, zone=(101.0, 109.0), contract=None)],
        c,
        emit_events=False,
    )
    assert rows(pool, "select count(*) from gap_fill where gap_id = %s", t.gap.id) == [(1,)]
    out = store.reconcile(btc, H1, FvgScope(a, c), [found(b, high=108.0)], Hide(b))
    assert (out.inserted, out.revised, out.deleted) == (0, 1, 1)  # c vanished; a is out of scope
    assert rows(pool, "select count(*) from gap_fill where gap_id = %s", t.gap.id) == [(0,)]
    assert rows(pool, "select status, zone_high from gap where id = %s", t.gap.id) == [
        ("open", 108.0)
    ]
    # Hidden both ways; a scope-bounded reconcile leaves rows outside it alone.
    assert out.hidden >= 1
    out = store.reconcile(btc, H1, FvgScope(a, c), [found(b, high=108.0)], Hide(None))
    assert out.shown == 2
    assert rows(pool, "select count(*) from gap where instrument_id = %s and hidden", btc.id) == [
        (0,)
    ]
    # Without a Hide, existing flags stay.
    store.reconcile(btc, H1, FvgScope(None, c), [found(a), found(b, high=108.0)], Hide(c))
    out = store.reconcile(btc, H1, FvgScope(None, c), [found(a), found(b, high=108.0)], None)
    assert out.hidden == out.shown == 0
    # The unique index and the tf check reject bad rows.
    with pytest.raises(Exception, match="gap_fvg_idx"), pool.connection() as conn:
        conn.execute(
            "insert into gap (instrument_id, kind, tier, tf, formed_at, direction, zone_low, "
            "zone_high, fill_target) values (%s, 'fvg', 'minor', '1h', %s, 'up', 1, 2, 1)",
            [btc.id, a],
        )
    with pytest.raises(Exception, match="gap_tf_only_for_fvg"), pool.connection() as conn:
        conn.execute(
            "insert into gap (instrument_id, kind, tier, formed_at, direction, zone_low, "
            "zone_high, fill_target) values (%s, 'fvg', 'minor', %s, 'up', 1, 2, 1)",
            [btc.id, a],
        )


def test_end_to_end_fvg_step_then_a_filling_minute(pool: ConnectionPool, btc: Instrument) -> None:
    candles = PostgresCandleStore(pool)
    rowset = level_rows(LEVELS)
    with candles.session() as s:
        s.upsert(btc.id, H1, _bars(rowset, H1))
        # The 1m bars follow the 1h ones, but stop before the bridge bar of hour 61 fills the
        # first FVG (formed at bar 31): hours 0-60.
        s.upsert(btc.id, Timeframe.M1, _bars([r for r in rowset[:61] for _ in range(60)], None))
    settings = AnalysisSettings.from_overrides(
        {"data": {"wave_series_btc": btc.key, "plan_instrument": btc.key}}
    )
    step = DetectFvgs(
        PostgresFvgStore(pool),
        FillTracker(PostgresFillStore(pool), StoreMinutes(candles), candles),
        candles,
    )
    steps: list[Step] = [LoadBars(candles), step]
    as_of = T0 + 61 * HOUR
    res = run_bar_close(BarClose(btc.key, H1, as_of, settings), steps).results["fvgs"]
    assert isinstance(res, FvgResult)
    assert res.changes is not None
    assert res.changes.inserted == 1
    q = (
        "select status, filled_at from gap where instrument_id = %s and kind = 'fvg' "
        "order by formed_at"  # the second FVG is inserted before the first one's row is updated
    )
    assert rows(pool, q, btc.id) == [("open", None)]
    # The bridge hour's first minute reaches the target.
    with candles.session() as s:
        s.upsert(
            btc.id, Timeframe.M1, _bars([r for r in rowset[61:62] for _ in range(60)], None, 61)
        )
    later = T0 + 63 * HOUR
    run_bar_close(BarClose(btc.key, H1, later, settings), steps)
    assert rows(pool, q, btc.id)[0][0] == "filled"
    assert rows(pool, q, btc.id)[0][1] == T0 + 61 * HOUR + MIN
    # The backfill agrees with the live state.
    before = rows(pool, "select id, status, fill_pct, filled_at, max_excursion from gap "
                  "where instrument_id = %s order by id", btc.id)  # fmt: skip
    track_history(
        PostgresFillStore(pool), PostgresMonths(candles), btc, later, since=None, dry_run=False
    )
    after = rows(pool, "select id, status, fill_pct, filled_at, max_excursion from gap "
                 "where instrument_id = %s order by id", btc.id)  # fmt: skip
    assert after == before


def _bars(rowset: list[tuple[float, ...]], tf: Timeframe | None, hour: int = 0) -> Any:
    return minute_bars(T0 + hour * HOUR, rowset, tf=tf or Timeframe.M1)


def test_a_backfill_behind_the_watermark_writes_only_checkpoints_and_a_guarded_write_yields(
    pool: ConnectionPool, es: Instrument
) -> None:
    store = PostgresFillStore(pool)
    formed = z(2026, 12, 13, 23, 1)
    gid = add_gap(pool, es, formed)
    live = write(gid, formed, GapStatus.FILLED, filled_at=z(2026, 12, 14, 2))
    store.save(es, [live], z(2026, 12, 21), emit_events=False)
    stale_history = write(gid, formed, GapStatus.OPEN, cp_at=z(2026, 12, 14), pct=0.0)
    out = store.save(es, [stale_history], z(2026, 12, 20), emit_events=False, history=True)
    assert out.rows_changed == 0
    assert rows(pool, "select status from gap where id = %s", gid) == [("filled",)]
    assert rows(pool, "select checkpoint_at from gap_fill where gap_id = %s", gid) == [
        (z(2026, 12, 14),)
    ]
    assert store.watermark(es.id) == z(2026, 12, 21)
    # A history save that is not behind writes the rows too.
    ahead = write(gid, formed, GapStatus.PARTIAL, cp_at=z(2026, 12, 15))
    assert (
        store.save(es, [ahead], z(2026, 12, 22), emit_events=False, history=True).rows_changed == 1
    )
    # A live write that read an older checkpoint yields; one that read the current one writes.
    from dataclasses import replace

    base = write(gid, formed, GapStatus.FILLED, filled_at=z(2026, 12, 16), cp_at=z(2026, 12, 17))
    old_read = replace(base, guard=True, read_checkpoint_at=z(2026, 12, 14))
    assert store.save(es, [old_read], z(2026, 12, 23), emit_events=False).stale == 1
    assert rows(pool, "select status from gap where id = %s", gid) == [("partial",)]
    current = replace(base, guard=True, read_checkpoint_at=z(2026, 12, 15))
    assert store.save(es, [current], z(2026, 12, 23), emit_events=False).rows_changed == 1
    # A gap whose stored checkpoint is for another identity reads as "none".
    other = add_gap(pool, es, formed + HOUR)
    store.save(
        es, [write(other, formed + HOUR, GapStatus.PARTIAL)], z(2026, 12, 24), emit_events=False
    )
    with pool.connection() as conn:
        conn.execute("update gap set zone_high = 111 where id = %s", [other])
    fresh = replace(write(other, formed + HOUR, GapStatus.PARTIAL, zone=(100.0, 111.0)), guard=True)
    assert store.save(es, [fresh], z(2026, 12, 25), emit_events=False).stale == 0


def test_a_backfill_behind_the_watermark_writes_the_row_of_a_gap_it_found_filled(
    pool: ConnectionPool, es: Instrument
) -> None:
    store = PostgresFillStore(pool)
    formed = z(2026, 12, 1, 23, 1)
    done, open_ = add_gap(pool, es, formed), add_gap(pool, es, formed + HOUR)
    store.save(es, [], z(2026, 12, 22), emit_events=False)  # the worker is ahead
    final = write(done, formed, GapStatus.FILLED, filled_at=z(2026, 12, 2), cp_at=z(2026, 12, 14))
    not_final = write(open_, formed + HOUR, GapStatus.OPEN, cp_at=z(2026, 12, 14), pct=0.0)
    out = store.save(es, [final, not_final], z(2026, 12, 21), emit_events=True, history=True)
    assert (out.rows_changed, out.checkpoints, out.events) == (1, 2, 0)
    assert rows(pool, "select status, filled_at from gap where id = %s", done) == [
        ("filled", z(2026, 12, 2))
    ]
    assert rows(pool, "select status from gap where id = %s", open_) == [("open",)]
    assert store.watermark(es.id) == z(2026, 12, 22)


def test_gap_fills_behind_the_watermark_announces_no_old_gap_as_new(
    pool: ConnectionPool, es: Instrument
) -> None:
    store = PostgresFillStore(pool)
    candles = PostgresCandleStore(pool)
    start, end = z(2026, 12, 1), z(2026, 12, 3)
    base, inside = (111.5, 112.0, 110.5, 111.0), (106.0, 106.0, 105.0, 105.5)
    bars = [inside if i == 120 else base for i in range(int((end - start) / MIN))]
    with candles.session() as s:
        s.upsert(es.id, Timeframe.M1, minute_bars(start, bars, contract=["Z"] * len(bars)))
    store.save(es, [], end, emit_events=False)  # the worker is up to here
    gids = [add_gap(pool, es, start + HOUR + i * MIN) for i in range(3)]  # `gaps history`
    track_history(store, PostgresMonths(candles), es, end - 5 * MIN, since=None, dry_run=False)
    FillTracker(store, StoreMinutes(candles), candles).track(es, end, emit_events=True)
    found = rows(
        pool,
        "select ref_id, payload from event where payload->>'instrument' = %s order by id",
        es.key,
    )
    assert [(int(r), p["action"]) for r, p in found] == [(g, "partial") for g in gids]
    assert {p["entered_at"] for _, p in found} == {(start + 121 * MIN).isoformat()}
    assert all(
        _too_old(FeedEvent(n, end, EventType.GAP, r, None, p), end)
        for n, (r, p) in enumerate(found)
    )
