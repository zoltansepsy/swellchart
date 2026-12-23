"""The live poll reads a fixed number of rows (#75), and stores the same bars as the loop that
read the whole week: `OldService` keeps that loop as the reference."""

from __future__ import annotations

import logging
import random
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from swellchart.data.frame import CANDLE_SCHEMA, Instrument, conform
from swellchart.data.quality import (
    SPIKE_HISTORY_BARS,
    contradicted,
    flag_spikes,
    relative_range,
)
from swellchart.data.resample import BarChanges, classify_buckets, resample
from swellchart.data.service import CandleService, IngestResult, _bucket_runs
from swellchart.data.store import CandleSession
from swellchart.data.timeframes import DURATION, ORDER, bucket_start, higher_timeframes
from swellchart.domain import Timeframe
from swellchart.indicators import Wilder
from swellchart.settings import DataSettings
from tests.data_fakes import BINANCE, BYBIT, CME_BTC, MemoryCandleStore, flat_bars
from tests.test_live_feed import build

log = logging.getLogger(__name__)
MIN = timedelta(minutes=1)
PEERED = (BINANCE, BYBIT, CME_BTC)  # CME_BTC: both as peers, and contracts that change


def old_flag_spikes(
    bars: pl.DataFrame,
    *,
    peers: Sequence[pl.DataFrame],
    history: pl.DataFrame | None = None,
    atr_period: int = 14,
    atr_multiple: float = 10.0,
    confirm_ratio: float = 0.5,
) -> pl.DataFrame:
    """`quality.flag_spikes` as it was before #75, its peer rule inline."""
    frame = conform(bars)
    if frame.is_empty():
        return frame
    peer_ranges: list[dict[datetime, float]] = []
    for peer in peers:
        p = conform(peer)
        rel = p.select("ts_open", relative_range(p).alias("rel"))
        peer_ranges.append(dict(rel.iter_rows()))

    wilder = Wilder(atr_period)
    prev_close: float | None = None

    def feed(h: float, low: float, c: float) -> None:
        nonlocal prev_close
        rng = h - low
        tr = rng if prev_close is None else max(rng, abs(h - prev_close), abs(low - prev_close))
        wilder.update(tr)
        prev_close = c

    if history is not None and not history.is_empty():
        for h, low, c, spike in conform(history).select("h", "l", "c", "is_spike").iter_rows():
            if not spike:
                feed(h, low, c)

    flags: list[bool] = []
    for ts, h, low, c in frame.select("ts_open", "h", "l", "c").iter_rows():
        atr = wilder.value
        spike = False
        if atr is not None and (h - low) > atr_multiple * atr:
            checked = [r[ts] for r in peer_ranges if ts in r]
            if checked:
                own = (h - low) / ((h + low) / 2)
                spike = not any(rel >= confirm_ratio * own for rel in checked)
        flags.append(spike)
        if not spike:
            feed(h, low, c)
    return frame.with_columns(pl.Series("is_spike", flags, dtype=pl.Boolean))


class OldService(CandleService):
    """`_flag` and `_resample` as they were before #75, with `flag_spikes` as it was too."""

    def _flag(
        self,
        s: CandleSession,
        inst: Instrument,
        bars: pl.DataFrame,
        by_key: Mapping[str, Instrument],
    ) -> pl.DataFrame:
        peer_keys = self._settings.spike_peers.get(inst.key)
        if not peer_keys:
            return bars.with_columns(pl.lit(False).alias("is_spike"))
        peers: list[Instrument] = []
        for key in peer_keys:
            if key in by_key:
                peers.append(by_key[key])
            elif key not in self._warned:
                self._warned.add(key)
                log.warning("Unknown spike peer %s for %s: skipped", key, inst.key)
        first, last = bars["ts_open"].min(), bars["ts_open"].max()
        if not isinstance(first, datetime) or not isinstance(last, datetime):
            return bars
        history = s.read_tail(inst.id, Timeframe.M1, first, SPIKE_HISTORY_BARS)
        peer_frames = [s.read_range(p.id, Timeframe.M1, first, last + MIN) for p in peers]
        return old_flag_spikes(
            bars,
            peers=peer_frames,
            history=history,
            atr_multiple=self._settings.spike_atr_multiple,
            confirm_ratio=self._settings.spike_confirm_ratio,
        )

    def _resample(
        self,
        s: CandleSession,
        inst: Instrument,
        base: Timeframe,
        touched: Sequence[datetime],
        prev_last: datetime | None,
        now: datetime,
    ) -> dict[Timeframe, BarChanges]:
        new_last = s.latest_ts(inst.id, base)
        if new_last is None:
            return {}
        cutoff = (
            now - timedelta(days=self._settings.one_minute_days_in_postgres)
            if base is Timeframe.M1
            else None
        )
        by_week: dict[datetime, list[datetime]] = defaultdict(list)
        for ts in touched:
            by_week[bucket_start(ts, Timeframe.W1)].append(ts)

        touched_buckets: dict[Timeframe, set[datetime]] = {
            tf: set() for tf in higher_timeframes(base)
        }
        for week, week_touched in sorted(by_week.items()):
            week_bars: pl.DataFrame | None = None
            for tf in touched_buckets:
                starts = {bucket_start(ts, tf) for ts in week_touched}
                if cutoff is not None:
                    skipped = {b for b in starts if b < cutoff}
                    if skipped:
                        log.info(
                            "Not rebuilding %d %s bars of %s older than the 1m retention",
                            len(skipped),
                            tf.value,
                            inst.key,
                        )
                    starts -= skipped
                if not starts:
                    continue
                if week_bars is None:
                    week_bars = s.read_range(inst.id, base, week, week + DURATION[Timeframe.W1])
                for lo, hi in _bucket_runs(sorted(starts), tf):
                    part = week_bars.filter((pl.col("ts_open") >= lo) & (pl.col("ts_open") < hi))
                    s.replace_range(inst.id, tf, lo, hi, resample(part, tf))
                touched_buckets[tf] |= starts
        return {
            tf: classify_buckets(tf, sorted(starts), prev_last, new_last, base)
            for tf, starts in touched_buckets.items()
        }


# The same bars as the old loop ---------------------------------------------------------------

# A Sunday/Monday border, a month border in mid-week, and a Monday that starts a month.
ANCHORS = [
    datetime(2026, 11, 9, tzinfo=UTC),
    datetime(2026, 12, 1, tzinfo=UTC),
    datetime(2027, 2, 1, tzinfo=UTC),
]


def _grid(rng: random.Random, start: datetime) -> list[datetime]:
    """A few hours of minutes, shared by the venues, with now and then a long hole."""
    grid, ts = [], start
    for _ in range(rng.randrange(40, 120)):
        ts += MIN * (rng.choice([rng.randrange(2, 30), 700]) if rng.random() < 0.02 else 1)
        grid.append(ts)
    return grid


def _bars(rng: random.Random, grid: list[datetime], inst: Instrument) -> pl.DataFrame:
    """The grid with holes of its own, and on some minutes a bar 30 times too wide."""
    rows = []
    switch = rng.choice(grid)
    for ts in grid:
        if rng.random() < 0.03:
            continue
        o, c = 100 + rng.random(), 100 + rng.random()
        half = 30.0 if rng.random() < 0.06 else 1.0
        contract = ("BTCG7" if ts < switch else "BTCH7") if inst is CME_BTC else None
        rows.append(
            (ts, o, max(o, c) + half, min(o, c) - half, c, rng.random() * 10, contract, False)
        )
    return pl.DataFrame(rows, schema=CANDLE_SCHEMA, orient="row")


def _chunks(rng: random.Random, bars: pl.DataFrame) -> list[pl.DataFrame]:
    out, at = [], 0
    while at < bars.height:
        n = rng.choice([1, 3, 10, 30, 60])
        out.append(bars.slice(at, n))
        at += n
    return out


@dataclass
class Totals:
    spikes: int = 0
    reflagged: int = 0
    rechecked: int = 0


def _run(seed: int, anchor: datetime, archived: bool) -> Totals:
    rng = random.Random(seed)  # noqa: S311
    stores = [MemoryCandleStore(), MemoryCandleStore()]
    data = DataSettings()
    services = [OldService(stores[0], data), CandleService(stores[1], data)]
    start = anchor - timedelta(minutes=rng.randrange(0, 600))
    grid = _grid(rng, start)
    queue = [(inst, c) for inst in PEERED for c in _chunks(rng, _bars(rng, grid, inst))]
    # Mostly in time order, some bars late, the venues interleaved.
    queue.sort(key=lambda q: (q[1]["ts_open"][0], q[0].id))
    for _ in range(rng.randrange(0, len(queue) // 3 + 1)):
        queue.insert(rng.randrange(len(queue)), queue.pop(rng.randrange(len(queue))))
    if rng.random() < 0.5:
        # One venue's first bars arrive after everything else: its later flags change.
        first = next(q for q in queue if q[0] is BINANCE)
        queue.append(queue.pop(next(i for i, q in enumerate(queue) if q is first)))
    now = anchor + timedelta(days=3)
    totals = Totals()

    def ingest(inst: Instrument, chunk: pl.DataFrame) -> None:
        old, new = (s.ingest(inst, chunk, now=now) for s in services)
        _assert_same_result(old, new)
        totals.spikes += len(new.spikes)
        totals.reflagged += len(new.reflagged)
        totals.rechecked += len(new.rechecked)

    held_back: list[tuple[Instrument, pl.DataFrame]] = []
    if archived:
        held_back, queue = queue[::4], [q for i, q in enumerate(queue) if i % 4]
    for inst, chunk in queue:
        ingest(inst, chunk)
    if archived:
        # The week's first days leave Postgres; late bars then meet a partly archived week.
        for store in stores:
            for inst in PEERED:
                key = (inst.id, Timeframe.M1)
                store.bars[key] = store.frame(inst, Timeframe.M1).filter(
                    pl.col("ts_open") >= anchor
                )
        short = data.model_copy(update={"one_minute_days_in_postgres": 1})
        services = [OldService(stores[0], short), CandleService(stores[1], short)]
        now = anchor + timedelta(days=1, minutes=rng.randrange(0, 600))
        for inst, chunk in held_back:
            ingest(inst, chunk)

    for inst in PEERED:
        for tf in ORDER:
            old, new = (s.frame(inst, tf) for s in stores)
            assert new.equals(old), (inst.key, tf)
    return totals


def _assert_same_result(old: IngestResult, new: IngestResult) -> None:
    assert new.changes == old.changes
    assert new.spikes == old.spikes
    assert new.reflagged == old.reflagged
    assert new.rechecked == old.rechecked


@settings(max_examples=20, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 2**32), anchor=st.sampled_from(ANCHORS), archived=st.booleans())
def test_ingest_equals_the_old_loop(seed: int, anchor: datetime, archived: bool) -> None:
    _run(seed, anchor, archived)


def test_the_comparison_meets_spikes_late_bars_and_rechecks() -> None:
    totals = _run(1, ANCHORS[2], archived=False)
    assert totals.spikes > 0
    assert totals.reflagged > 0
    assert totals.rechecked > 0


# The spike history ---------------------------------------------------------------------------


@settings(max_examples=60, deadline=None)
@given(seed=st.integers(0, 2**32))
def test_no_history_is_needed_without_a_contradicted_bar(seed: int) -> None:
    """A venue's wide bars are confirmed by the peer, or the peer lacks their minute."""
    rng = random.Random(seed)  # noqa: S311
    bars = _bars(rng, _grid(rng, ANCHORS[0]), BINANCE)
    history = _bars(rng, _grid(rng, ANCHORS[0] - timedelta(days=1)), BINANCE)
    peer = bars.filter(
        pl.Series([rng.random() < 0.8 for _ in range(bars.height)], dtype=pl.Boolean)
    )
    if contradicted(bars, [peer], 0.5) != [False] * bars.height:
        raise AssertionError("a venue cannot contradict itself")
    with_history = flag_spikes(bars, peers=[peer], history=history)
    assert flag_spikes(bars, peers=[peer]).equals(with_history)


@settings(max_examples=60, deadline=None)
@given(seed=st.integers(0, 2**32))
def test_a_spike_is_always_a_contradicted_bar(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311
    grid = _grid(rng, ANCHORS[0])
    bars, peer = _bars(rng, grid, BINANCE), _bars(rng, grid, BYBIT)
    spikes = flag_spikes(bars, peers=[peer])["is_spike"].to_list()
    checked = contradicted(bars, [peer], 0.5)
    assert all(c for c, spike in zip(checked, spikes, strict=True) if spike)


# The row budget ------------------------------------------------------------------------------

# A full week so far, an empty one, and the middle of one.
POLLS = [
    datetime(2026, 12, 27, 23, 59, tzinfo=UTC),  # Sunday
    datetime(2026, 12, 28, 0, 1, tzinfo=UTC),  # Monday
    datetime(2026, 12, 30, 12, 0, tzinfo=UTC),  # Wednesday
]
ROWS_A_POLL = 40


def _poll_rows(now: datetime, wide: str | None) -> list[int]:
    """Candle rows each market's poll reads for one new minute, with the week so far stored.
    `wide` is the venue whose new bar is 30 times too wide."""
    newest = now - MIN
    start = bucket_start(now, Timeframe.W1) - timedelta(days=1)
    n = (newest - start) // MIN + 1
    bars = {inst.key: flat_bars(start, n) for inst in (BINANCE, BYBIT)}
    if wide is not None:
        bars[wide] = pl.concat([bars[wide].head(n - 1), flat_bars(newest, 1, half_range=20.0)])
    at = now + timedelta(seconds=5)
    rig = build(bars, clock_now=at)
    for inst in (BINANCE, BYBIT):
        rig.store.upsert(inst.id, Timeframe.M1, bars[inst.key].head(n - 1))
    rows = []
    for inst in (BINANCE, BYBIT):
        before = rig.store.sent
        report = rig.feeds[inst.key].poll(at)
        assert report.newest_close == now
        assert rig.store.latest_ts(inst.id, Timeframe.M1) == newest
        rows.append(rig.store.sent - before)
    if wide is not None:
        inst = BINANCE if wide == BINANCE.key else BYBIT
        assert rig.store.frame(inst, Timeframe.M1)["is_spike"].to_list()[-1]
    return rows


@pytest.mark.parametrize(
    ("wide", "budget"),
    [
        (None, ROWS_A_POLL),
        (BINANCE.key, ROWS_A_POLL + 2 * SPIKE_HISTORY_BARS),
        (BYBIT.key, ROWS_A_POLL + 2 * SPIKE_HISTORY_BARS),
    ],
)
def test_a_poll_reads_a_fixed_number_of_rows(wide: str | None, budget: int) -> None:
    counts = [_poll_rows(now, wide) for now in POLLS]
    assert max(max(rows) for rows in counts) <= budget, counts
    assert counts[0] == counts[1] == counts[2]
