"""PivotStore tests, run on MemoryPivotStore and (with SWELLCHART_TEST_DATABASE_URL, see the
README) on PostgresPivotStore."""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from psycopg_pool import ConnectionPool

from swellchart.domain import Direction, PivotKind, Sensitivity, Timeframe
from swellchart.indicators import WilderState
from swellchart.swings.levels import ZIGZAG_VERSION, LevelKey
from swellchart.swings.model import Pivot
from swellchart.swings.store import (
    BarFingerprint,
    Checkpoint,
    LevelWrite,
    MemoryPivotStore,
    PivotStore,
    PostgresPivotStore,
    StoredLevel,
    StoredOrder,
)
from swellchart.swings.zigzag import Extreme, ZigZagState
from tests.data_fakes import T0

URL = os.environ.get("SWELLCHART_TEST_DATABASE_URL")
HOUR = timedelta(hours=1)
TF = Timeframe.H1
M, C, F = Sensitivity.MEDIUM, Sensitivity.COARSE, Sensitivity.FINE
H, L = PivotKind.HIGH, PivotKind.LOW


def piv(i: int, price: float, kind: PivotKind, confirmed: int | None) -> Pivot:
    return Pivot(T0 + i * HOUR, price, kind, None if confirmed is None else T0 + confirmed * HOUR)


def level(
    state: ZigZagState | None = None, *, threshold: str = "4atr", scale: str = "linear"
) -> StoredLevel:
    key = LevelKey(threshold, scale, 14, ZIGZAG_VERSION)  # type: ignore[arg-type]
    state = state or ZigZagState(processed_through=T0 + 9 * HOUR)
    return StoredLevel(key, T0, state, 7, BarFingerprint(1.5, 2.5, 1 / 3, 0.1 + 0.2, True))


@pytest.fixture(params=["memory", "postgres"])
def env(request: pytest.FixtureRequest) -> Iterator[tuple[PivotStore, int]]:
    if request.param == "memory":
        yield MemoryPivotStore(), 1
        return
    if not URL:
        pytest.skip("SWELLCHART_TEST_DATABASE_URL is not set")
    with ConnectionPool(URL, min_size=1, max_size=3, open=True) as pool:
        with pool.connection() as conn:
            row = conn.execute(
                "insert into instrument (symbol, venue, kind, tick_size) "
                "values (%s, 'test', 'spot', 0.01) returning id",
                [f"T{uuid4().hex[:10]}"],
            ).fetchone()
        assert row is not None
        instrument_id = row[0]
        yield PostgresPivotStore(pool), instrument_id
        with pool.connection() as conn:
            for table in ("pivot", "swing_state", "swing_checkpoint", "bar_order"):
                conn.execute(f"delete from {table} where instrument_id = %s", [instrument_id])  # noqa: S608
            conn.execute("delete from instrument where id = %s", [instrument_id])


def save(store: PivotStore, i: int, write: LevelWrite) -> None:
    with store.session(i, TF) as s:
        s.save(i, TF, write)


def read(store: PivotStore, i: int, sens: Sensitivity = M, **kw: object) -> object:
    args: dict[str, object] = {"start": None, "end": None, "confirmed_by": None, "limit": 100}
    args.update(kw)
    return store.read(i, TF, sensitivities=[sens], **args)[sens]  # type: ignore[arg-type]


FULL = LevelWrite(M, level(), True, (piv(0, 99, L, 2), piv(2, 110, H, 4)), piv(4, 95, L, None))


def test_a_rebuild_reads_back_oldest_first_with_the_provisional(
    env: tuple[PivotStore, int],
) -> None:
    store, i = env
    save(store, i, FULL)
    got = store.read(i, TF, sensitivities=[M], start=None, end=None, confirmed_by=None, limit=10)[M]
    assert got.pivots == [piv(0, 99, L, 2), piv(2, 110, H, 4), piv(4, 95, L, None)]
    assert got.pivots[-1].provisional
    assert (got.threshold, got.scale, got.has_more) == ("4atr", "linear", False)
    assert got.processed_through == T0 + 9 * HOUR


def test_an_incremental_save_replaces_the_provisional_and_is_idempotent(
    env: tuple[PivotStore, int],
) -> None:
    store, i = env
    save(store, i, FULL)
    more = LevelWrite(M, level(), False, (piv(4, 95, L, 6),), piv(6, 105, H, None))
    for _ in range(2):
        save(store, i, more)
        got = store.read(
            i, TF, sensitivities=[M], start=None, end=None, confirmed_by=None, limit=10
        )[M]
        assert got.pivots == [
            piv(0, 99, L, 2),
            piv(2, 110, H, 4),
            piv(4, 95, L, 6),
            piv(6, 105, H, None),
        ]


STATES = [
    ZigZagState(processed_through=T0),
    ZigZagState(
        T0 + 5 * HOUR,
        Direction.UP,
        high=Extreme(T0 + 4 * HOUR, 0.1 + 0.2, 1 / 3),
        atr=WilderState(1e-300, 14, 1 / 3),
        prev_close=1e-300,
    ),
    ZigZagState(
        T0 + 5 * HOUR,
        Direction.DOWN,
        low=Extreme(T0 + 4 * HOUR, 12345.678901234567, 0.0277758988),
        atr=WilderState(None, 3, 0.1 + 0.2),
        prev_close=-1.5,
    ),
    ZigZagState(
        T0 + 5 * HOUR,
        None,
        high=Extreme(T0 + HOUR, 101.5, 4.0),
        low=Extreme(T0 + 2 * HOUR, 99.25, 4.0),
    ),
]


@pytest.mark.parametrize("state", STATES)
def test_load_returns_the_stored_level_exactly(
    env: tuple[PivotStore, int], state: ZigZagState
) -> None:
    store, i = env
    stored = level(state, threshold="35%", scale="log")
    save(store, i, LevelWrite(C, stored, True, (), None))
    with store.session(i, TF) as s:
        loaded = s.load(i, TF)
        assert loaded == {C: stored}
        assert s.load(i, Timeframe.H4) == {}
    got = loaded[C]
    assert got.first_bar.utcoffset() == timedelta(0)
    assert got.state.processed_through is not None
    assert got.state.processed_through.utcoffset() == timedelta(0)


def test_reads_come_back_in_utc(env: tuple[PivotStore, int]) -> None:
    store, i = env
    save(store, i, FULL)
    got = store.read(i, TF, sensitivities=[M], start=None, end=None, confirmed_by=None, limit=10)[M]
    assert all(p.ts.utcoffset() == timedelta(0) for p in got.pivots)
    assert datetime(2026, 12, 21, 10, tzinfo=timezone(timedelta(hours=3))) < got.pivots[0].ts


def test_read_filters(env: tuple[PivotStore, int]) -> None:
    store, i = env
    save(store, i, FULL)

    def ts_of(**kw: object) -> list[datetime]:
        args: dict[str, object] = {"start": None, "end": None, "confirmed_by": None, "limit": 10}
        args.update(kw)
        got = store.read(i, TF, sensitivities=[M], **args)[M]  # type: ignore[arg-type]
        return [p.ts for p in got.pivots]

    t = [T0 + n * HOUR for n in (0, 2, 4)]
    # start and end are half-open.
    assert ts_of(start=t[1]) == t[1:]
    assert ts_of(end=t[2]) == t[:2]
    assert ts_of(start=t[1], end=t[2]) == [t[1]]
    # confirmed_by excludes the provisional and anything confirmed later.
    assert ts_of(confirmed_by=T0 + 4 * HOUR) == t[:2]
    assert ts_of(confirmed_by=T0 + 3 * HOUR) == t[:1]
    assert ts_of(confirmed_by=T0 + HOUR) == []
    # limit returns the latest pivots, and has_more says there are older ones.
    got = store.read(i, TF, sensitivities=[M], start=None, end=None, confirmed_by=None, limit=2)[M]
    assert [p.ts for p in got.pivots] == t[1:]
    assert got.has_more
    got = store.read(i, TF, sensitivities=[M], start=None, end=None, confirmed_by=None, limit=3)[M]
    assert not got.has_more


def test_a_level_without_state_reads_empty(env: tuple[PivotStore, int]) -> None:
    store, i = env
    got = store.read(i, TF, sensitivities=[C, F], start=None, end=None, confirmed_by=None, limit=10)
    assert set(got) == {C, F}
    for read_level in got.values():
        assert (read_level.threshold, read_level.scale) == (None, None)
        assert read_level.processed_through is None
        assert read_level.pivots == []
        assert not read_level.has_more


def test_a_rebuild_leaves_the_other_sensitivities_alone(env: tuple[PivotStore, int]) -> None:
    store, i = env
    save(store, i, FULL)
    save(store, i, LevelWrite(F, level(threshold="2.5atr"), True, (piv(1, 50, L, 3),), None))
    save(store, i, LevelWrite(M, level(), True, (piv(7, 70, H, 8),), None))
    got = store.read(i, TF, sensitivities=[M, F], start=None, end=None, confirmed_by=None, limit=10)
    assert got[M].pivots == [piv(7, 70, H, 8)]
    assert got[F].pivots == [piv(1, 50, L, 3)]
    assert got[F].threshold == "2.5atr"


def test_the_session_takes_the_series_lock() -> None:
    store = MemoryPivotStore()
    with store.session(5, TF):
        pass
    assert store.locks == [(5, TF)]


def test_decided_orders_round_trip_and_update(env: tuple[PivotStore, int]) -> None:
    store, i = env
    first = StoredOrder(T0, 112.0, 98.5, "HL")
    second = StoredOrder(T0 + HOUR, 0.1 + 0.2, 1 / 3, "LH")
    with store.session(i, TF) as s:
        assert s.load_orders(i, TF) == {}
        s.save_orders(i, TF, [first, second])
        s.save_orders(i, TF, [])
    redecided = StoredOrder(T0, 113.0, 98.5, "LH")
    with store.session(i, TF) as s:
        s.save_orders(i, TF, [redecided])
        loaded = s.load_orders(i, TF)
        assert s.load_orders(i, Timeframe.H4) == {}
    assert loaded == {T0: redecided, T0 + HOUR: second}


def point(hours: int, high: float = 110.0) -> Checkpoint:
    state = ZigZagState(
        T0 + hours * HOUR,
        Direction.UP,
        high=Extreme(T0 + (hours - 1) * HOUR, high, 0.1 + 0.2),
        atr=WilderState(1e-300, 14, 1 / 3),
        prev_close=high / 3,
    )
    return Checkpoint(T0, state)


def checkpoint_at(
    store: PivotStore, i: int, *, before: int, at_most: int = 10_000
) -> Checkpoint | None:
    with store.session(i, TF) as s:
        return s.checkpoint(i, TF, M, before=T0 + before * HOUR, at_most=T0 + at_most * HOUR)


def test_checkpoints_round_trip_and_the_latest_one_before_a_change_is_found(
    env: tuple[PivotStore, int],
) -> None:
    store, i = env
    save(store, i, replace(FULL, checkpoints=(point(5), point(9), point(14))))
    assert checkpoint_at(store, i, before=14) == point(9)  # strictly before
    assert checkpoint_at(store, i, before=15) == point(14)
    assert checkpoint_at(store, i, before=15, at_most=12) == point(9)
    assert checkpoint_at(store, i, before=6) == point(5)
    assert checkpoint_at(store, i, before=5) is None
    other = LevelWrite(C, level(), True, (), None)
    save(store, i, other)  # another level has its own
    with store.session(i, TF) as s:
        assert s.checkpoint(i, TF, C, before=T0 + 99 * HOUR, at_most=T0 + 99 * HOUR) is None


def test_a_resume_keeps_what_the_checkpoint_covers_and_replaces_the_rest(
    env: tuple[PivotStore, int],
) -> None:
    store, i = env
    save(store, i, replace(FULL, checkpoints=(point(3), point(9))))
    # Resume from the checkpoint after hour 3 (bucket end: hour 4): pivots confirmed by then stay.
    resumed = LevelWrite(
        M,
        level(),
        False,
        (piv(4, 96, L, 6),),
        piv(6, 105, H, None),
        resume_from=T0 + 3 * HOUR,
        checkpoints=(point(7),),
    )
    save(store, i, resumed)
    got = read(store, i, confirmed_by=None)
    assert [(p.ts, p.confirmed_at) for p in got.pivots] == [  # type: ignore[attr-defined]
        (T0, T0 + 2 * HOUR),
        (T0 + 2 * HOUR, T0 + 4 * HOUR),
        (T0 + 4 * HOUR, T0 + 6 * HOUR),
        (T0 + 6 * HOUR, None),
    ]
    assert got.pivots[2].price == 96  # type: ignore[attr-defined]
    assert checkpoint_at(store, i, before=100) == point(7)
    assert checkpoint_at(store, i, before=7) == point(3)  # the one at hour 9 is gone


def test_a_rebuild_drops_the_checkpoints_and_old_ones_are_pruned(
    env: tuple[PivotStore, int],
) -> None:
    store, i = env
    save(store, i, replace(FULL, checkpoints=(point(1), point(5))))
    late = level(ZigZagState(processed_through=T0 + 31 * 24 * HOUR))
    save(store, i, LevelWrite(M, late, False, (), None, checkpoints=(point(40),)))
    assert checkpoint_at(store, i, before=10) is None  # 30 days behind the last bar
    assert checkpoint_at(store, i, before=100) == point(40)
    save(store, i, LevelWrite(M, level(), True, (), None))
    assert checkpoint_at(store, i, before=1000) is None


def test_dropping_checkpoints_from_a_time(env: tuple[PivotStore, int]) -> None:
    store, i = env
    save(store, i, replace(FULL, checkpoints=(point(5), point(9), point(14))))
    with store.session(i, TF) as s:
        s.drop_checkpoints(i, TF, M, from_ts=T0 + 9 * HOUR)
    assert checkpoint_at(store, i, before=100) == point(5)
