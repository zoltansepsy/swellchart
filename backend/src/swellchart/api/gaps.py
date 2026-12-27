"""The gap ledger, fill statistics and seed reconciliation (spec: UI, alerts and API › API):
/gaps, /gaps/stats and /gaps/reconciliation. Read only; `*_pct` values are fractions (0.01 = 1%)."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import AwareDatetime, BaseModel

from swellchart.api.auth import UserDep
from swellchart.data.frame import Instrument
from swellchart.data.store import MarketReader, get_market_reader
from swellchart.db import AnalysisSettingsStore, get_analysis_settings_store
from swellchart.domain import Direction, GapKind, GapSource, GapStatus, GapTier, Timeframe
from swellchart.gaps.ledger import (
    BasisNow,
    PriceNow,
    current_basis,
    distance_pct,
    gap_size,
    latest_price,
    spot_level,
)
from swellchart.gaps.read_store import GapFilter, GapReader, GapRow, HiddenFilter, get_gap_reader
from swellchart.gaps.seed import SEED_GAPS, SEED_INSTRUMENT_KEY
from swellchart.gaps.seed_match import (
    CandidateGap,
    SeedMatch,
    UnmatchedReason,
    inputs_range,
    reconcile_seeds,
)
from swellchart.gaps.session_gaps import BASIS_LOOKBACK, spot_key_for
from swellchart.gaps.stats import (
    DEFAULT_GROUP_BY,
    GroupStats,
    HorizonKey,
    StatsDim,
    group_stats,
    size_bucket,
    size_buckets,
)
from swellchart.settings import AnalysisSettings

router = APIRouter(tags=["gaps"])

DEFAULT_LIMIT = 200
MAX_LIMIT = 2000
_MIN = timedelta(minutes=1)


def get_now() -> datetime:
    return datetime.now(UTC)


class StatsCache:
    """The last 32 statistics responses by query, each valid for one data version and for `ttl`
    seconds: a revision of a gap in place (`gaps history`, `gaps fvg`) leaves the version as it
    is, so the time limit bounds how stale a response can get."""

    def __init__(
        self, size: int = 32, ttl: float = 60.0, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._size = size
        self._ttl = ttl
        self._clock = clock
        self._items: OrderedDict[object, tuple[tuple[object, ...], float, GapStatsOut]] = (
            OrderedDict()
        )
        self._lock = threading.Lock()

    def get(self, key: object, version: tuple[object, ...]) -> GapStatsOut | None:
        with self._lock:
            hit = self._items.get(key)
            if hit is None or hit[0] != version or self._clock() - hit[1] > self._ttl:
                return None
            self._items.move_to_end(key)
            return hit[2]

    def put(self, key: object, version: tuple[object, ...], value: GapStatsOut) -> None:
        with self._lock:
            self._items[key] = (version, self._clock(), value)
            self._items.move_to_end(key)
            while len(self._items) > self._size:
                self._items.popitem(last=False)


@lru_cache
def get_stats_cache() -> StatsCache:
    return StatsCache()


MarketReaderDep = Annotated[MarketReader, Depends(get_market_reader)]
GapReaderDep = Annotated[GapReader, Depends(get_gap_reader)]
AnalysisStoreDep = Annotated[AnalysisSettingsStore, Depends(get_analysis_settings_store)]
NowDep = Annotated[datetime, Depends(get_now)]
StatsCacheDep = Annotated[StatsCache, Depends(get_stats_cache)]


def _instruments(market: MarketReader) -> dict[str, Instrument]:
    return {i.key: i for i in market.instruments()}


def _ids(keys: list[str] | None, by_key: dict[str, Instrument]) -> tuple[int, ...]:
    out: list[int] = []
    for key in keys or []:
        found = by_key.get(key)
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown instrument: {key}")
        out.append(found.id)
    return tuple(out)


# Matches no row: an empty filter would mean every instrument.
_NO_INSTRUMENT = 0


def _asked(keys: list[str] | None, by_key: dict[str, Instrument]) -> tuple[int, ...]:
    """The instruments named; with none named, the watched ones, so that a hidden market's gaps
    are not listed."""
    if keys:
        return _ids(keys, by_key)
    return tuple(i.id for i in by_key.values() if i.watched) or (_NO_INSTRUMENT,)


def _check_range(start: datetime | None, end: datetime | None) -> None:
    if start is not None and end is not None and start >= end:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "formed_from must be before formed_to"
        )


# GET /gaps ----------------------------------------------------------------------------------------


class SpotEquivalentOut(BaseModel):
    approximate: Literal[True] = True  # the basis drifts: always labelled approximate
    fill_target: float
    zone_low: float | None
    zone_high: float | None
    basis: float
    basis_at: datetime
    spot_instrument: str


class GapOut(BaseModel):
    id: int
    instrument: str
    kind: GapKind
    tier: GapTier
    tf: Timeframe | None
    source: GapSource
    formed_at: datetime
    direction: Direction | None  # None for seed rows
    zone_low: float | None
    zone_high: float | None
    fill_target: float  # the CME level for session gaps
    contract_symbol: str | None
    basis_at_formation: float | None
    status: GapStatus
    fill_pct: float
    filled_at: datetime | None
    max_excursion: float | None
    hidden: bool
    notes: str | None
    tracked: bool  # False: the fill state is not computed yet (status is the default)
    size_pct: float | None  # zone height / fill target; None for seed rows
    size_bucket: int | None
    age_seconds: int  # as_of - formed_at
    time_to_fill_seconds: int | None  # filled_at - formed_at
    distance_pct: float | None  # (fill_target - price) / price; > 0: the target is above price
    spot_equivalent: SpotEquivalentOut | None  # BTC and ETH CME gaps only


class BasisOut(BaseModel):
    basis: float
    at: datetime
    spot_instrument: str


class InstrumentPriceOut(BaseModel):
    instrument: str
    price: float
    price_at: datetime
    basis: BasisOut | None


class GapsOut(BaseModel):
    as_of: datetime
    total: int
    has_more: bool  # offset + len(gaps) < total
    gaps: list[GapOut]  # formed_at desc, id desc
    prices: list[InstrumentPriceOut]  # the instruments of this page that have a price


def _prices(
    market: MarketReader, instruments: list[Instrument], by_key: dict[str, Instrument],
    settings: AnalysisSettings,
) -> dict[int, tuple[PriceNow, BasisNow | None]]:  # fmt: skip
    # One read at a time: this never holds a connection while it opens another.
    out: dict[int, tuple[PriceNow, BasisNow | None]] = {}
    for inst in instruments:
        price = latest_price(
            market.read_candles(inst.id, Timeframe.M1, start=None, end=None, limit=10)
        )
        if price is None:
            continue
        basis = None
        spot_key = spot_key_for(inst, settings)
        spot = by_key.get(spot_key) if spot_key else None
        if spot is not None and spot_key is not None:
            frame = market.read_candles(
                spot.id,
                Timeframe.M1,
                start=price.at - BASIS_LOOKBACK,
                end=price.at + _MIN,
                limit=10,
            )
            basis = current_basis(price, frame, spot_key)
        out[inst.id] = (price, basis)
    return out


def _gap_out(
    r: GapRow,
    key: str,
    now: datetime,
    bounds: list[float],
    price: tuple[PriceNow, BasisNow | None] | None,
) -> GapOut:
    size = gap_size(r.zone_low, r.zone_high, r.fill_target)
    basis = price[1] if price else None
    spot = None
    if basis is not None and r.kind is not GapKind.FVG:
        spot = SpotEquivalentOut(
            fill_target=r.fill_target - basis.basis,
            zone_low=spot_level(r.zone_low, basis),
            zone_high=spot_level(r.zone_high, basis),
            basis=basis.basis,
            basis_at=basis.at,
            spot_instrument=basis.spot_instrument,
        )
    return GapOut(
        id=r.id,
        instrument=key,
        kind=r.kind,
        tier=r.tier,
        tf=r.tf,
        source=r.source,
        formed_at=r.formed_at,
        direction=r.direction,
        zone_low=r.zone_low,
        zone_high=r.zone_high,
        fill_target=r.fill_target,
        contract_symbol=r.contract_symbol,
        basis_at_formation=r.basis_at_formation,
        status=r.status,
        fill_pct=r.fill_pct,
        filled_at=r.filled_at,
        max_excursion=r.max_excursion,
        hidden=r.hidden,
        notes=r.notes,
        tracked=r.tracked,
        size_pct=size,
        size_bucket=None if size is None else size_bucket(size, bounds),
        age_seconds=max(0, int((now - r.formed_at).total_seconds())),
        time_to_fill_seconds=(
            None
            if r.filled_at is None
            else max(0, int((r.filled_at - r.formed_at).total_seconds()))
        ),
        distance_pct=distance_pct(r.fill_target, price[0] if price else None),
        spot_equivalent=spot,
    )


@router.get("/gaps")
def list_gaps(
    _: UserDep,
    reader: GapReaderDep,
    market: MarketReaderDep,
    analysis: AnalysisStoreDep,
    now: NowDep,
    id_: Annotated[list[int] | None, Query(alias="id", max_length=100)] = None,
    instrument: Annotated[list[str] | None, Query()] = None,
    kind: Annotated[list[GapKind] | None, Query()] = None,
    status_: Annotated[list[GapStatus] | None, Query(alias="status")] = None,
    tier: Annotated[list[GapTier] | None, Query()] = None,
    tf: Annotated[list[Timeframe] | None, Query()] = None,
    hidden: HiddenFilter = "visible",
    source: Literal["computed", "seed", "all"] = "computed",
    formed_from: AwareDatetime | None = None,
    formed_to: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> GapsOut:
    """The gap ledger, newest first, with each gap's size, age, time to fill, distance from the
    newest price and, for BTC and ETH CME levels, an approximate spot equivalent. Seed rows only
    with source=seed or all; `id` (repeatable, at most 100) looks gaps up by id. Without
    `instrument` and `id`, only the watched markets. The fill state is the stored one (`tracked`
    says whether it is computed)."""
    _check_range(formed_from, formed_to)
    by_key = _instruments(market)
    settings = AnalysisSettings.from_overrides(analysis.load_overrides())
    f = GapFilter(
        ids=tuple(id_ or ()),
        instrument_ids=_ids(instrument, by_key) if id_ else _asked(instrument, by_key),
        kinds=tuple(kind or ()),
        tiers=tuple(tier or ()),
        statuses=tuple(status_ or ()),
        tfs=tuple(tf or ()),
        hidden=hidden,
        source=None if source == "all" else GapSource(source),
        formed_from=formed_from,
        formed_to=formed_to,
    )
    page = reader.list_gaps(f, limit=limit, offset=offset)
    by_id = {i.id: i for i in by_key.values()}
    used = [by_id[i] for i in dict.fromkeys(r.instrument_id for r in page.rows)]
    prices = _prices(market, used, by_key, settings)
    bounds = settings.gaps.size_buckets_pct
    return GapsOut(
        as_of=now,
        total=page.total,
        has_more=offset + len(page.rows) < page.total,
        gaps=[
            _gap_out(r, by_id[r.instrument_id].key, now, bounds, prices.get(r.instrument_id))
            for r in page.rows
        ],
        prices=[_price_out(inst.key, prices[inst.id]) for inst in used if inst.id in prices],
    )


def _price_out(key: str, got: tuple[PriceNow, BasisNow | None]) -> InstrumentPriceOut:
    price, basis = got
    return InstrumentPriceOut(
        instrument=key,
        price=price.price,
        price_at=price.at,
        basis=(
            None
            if basis is None
            else BasisOut(basis=basis.basis, at=basis.at, spot_instrument=basis.spot_instrument)
        ),
    )


# GET /gaps/stats ----------------------------------------------------------------------------------


class FillRateOut(BaseModel):
    horizon: HorizonKey
    seconds: int | None
    rate: float | None  # None: no gap was followed that long (see `beyond`)
    filled: int
    censored: int
    beyond: int


class CurvePointOut(BaseModel):
    seconds: int
    survival: float
    at_risk: int


class StatsKeyOut(BaseModel):
    instrument: str | None
    kind: GapKind | None
    tier: GapTier | None
    tf: Timeframe | None
    direction: Direction | None
    size_bucket: int | None


class GapStatsGroupOut(BaseModel):
    key: StatsKeyOut
    n: int
    filled: int
    open: int  # censored: open or partial
    untracked: int  # gaps of this group whose fill state is not computed yet: not in n
    median_seconds: int | None
    rates: list[FillRateOut]  # 24h, 7d, 30d, 90d, to_date
    curve: list[CurvePointOut] | None  # only with curve=true


class SizeBucketOut(BaseModel):
    index: int
    low_pct: float
    high_pct: float | None
    label: str


class WatermarkOut(BaseModel):
    instrument: str
    tracked_until: datetime


class GapStatsOut(BaseModel):
    as_of: datetime  # when this result was computed (a cached response keeps it)
    group_by: list[StatsDim]
    size_buckets: list[SizeBucketOut]
    tracked_until: list[WatermarkOut]
    untracked: int
    groups: list[GapStatsGroupOut]


def _group_out(g: GroupStats, keys: dict[int, str]) -> GapStatsGroupOut:
    k = g.key
    return GapStatsGroupOut(
        key=StatsKeyOut(
            instrument=None if k.instrument_id is None else keys[k.instrument_id],
            kind=k.kind,
            tier=k.tier,
            tf=k.tf,
            direction=k.direction,
            size_bucket=k.size_bucket,
        ),
        n=g.survival.n,
        filled=g.survival.filled,
        open=g.survival.n - g.survival.filled,
        untracked=g.untracked,
        median_seconds=g.median_seconds,
        rates=[FillRateOut(**asdict(r)) for r in g.rates],
        curve=(
            None
            if g.curve is None
            else [
                CurvePointOut(seconds=s.seconds, survival=s.survival, at_risk=s.at_risk)
                for s in g.curve
            ]
        ),
    )


@router.get("/gaps/stats")
def gap_stats(
    _: UserDep,
    reader: GapReaderDep,
    market: MarketReaderDep,
    analysis: AnalysisStoreDep,
    now: NowDep,
    cache: StatsCacheDep,
    instrument: Annotated[list[str] | None, Query()] = None,
    kind: Annotated[list[GapKind] | None, Query()] = None,
    tier: Annotated[list[GapTier] | None, Query()] = None,
    tf: Annotated[list[Timeframe] | None, Query()] = None,
    direction: Annotated[list[Direction] | None, Query()] = None,
    size_bucket_: Annotated[list[int] | None, Query(alias="size_bucket")] = None,
    formed_from: AwareDatetime | None = None,
    formed_to: AwareDatetime | None = None,
    group_by: Annotated[list[StatsDim] | None, Query()] = None,
    curve: bool = False,
) -> GapStatsOut:
    """Kaplan–Meier time to fill of the computed gaps: fill rates at 24 h, 7, 30 and 90 days and to
    date with their sample sizes, split by `group_by` (default instrument, kind, tier, timeframe).
    Open gaps are censored at the fill watermark; gaps whose fill state is not computed are counted
    in `untracked` and left out. Without `instrument`, only the watched markets. No status filter:
    it would bias the estimate."""
    _check_range(formed_from, formed_to)
    by_key = _instruments(market)
    settings = AnalysisSettings.from_overrides(analysis.load_overrides())
    bounds = settings.gaps.size_buckets_pct
    for b in size_bucket_ or []:
        if not 0 <= b <= len(bounds):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"size_bucket must be between 0 and {len(bounds)}",
            )
    dims: list[StatsDim] = list(dict.fromkeys(group_by or DEFAULT_GROUP_BY))
    f = GapFilter(
        instrument_ids=_asked(instrument, by_key),
        kinds=tuple(kind or ()),
        tiers=tuple(tier or ()),
        tfs=tuple(tf or ()),
        directions=tuple(direction or ()),
        hidden="all",
        source=GapSource.COMPUTED,
        formed_from=formed_from,
        formed_to=formed_to,
    )
    buckets = None if size_bucket_ is None else tuple(sorted(set(size_bucket_)))
    cache_key = (
        tuple(sorted(f.instrument_ids)), tuple(sorted(f.kinds)), tuple(sorted(f.tiers)),
        tuple(sorted(f.tfs)), tuple(sorted(f.directions)), buckets, formed_from, formed_to,
        tuple(dims), curve, tuple(bounds),
    )  # fmt: skip
    version = reader.stats_version()
    hit = cache.get(cache_key, version)
    if hit is not None:
        return hit
    grouped = group_stats(
        reader.fill_observations(f, now),
        dims,
        bounds,
        size_buckets=buckets,
        with_curve=curve,
    )
    keys = {i.id: i.key for i in by_key.values()}
    out = GapStatsOut(
        as_of=now,
        group_by=dims,
        size_buckets=[
            SizeBucketOut(index=b.index, low_pct=b.low, high_pct=b.high, label=b.label)
            for b in size_buckets(bounds)
        ],
        tracked_until=[
            WatermarkOut(instrument=keys[i], tracked_until=t)
            for i, t in sorted(reader.watermarks().items())
            if i in f.instrument_ids
        ],
        untracked=grouped.untracked,
        groups=[_group_out(g, keys) for g in grouped.groups],
    )
    cache.put(cache_key, version, out)
    return out


# GET /gaps/reconciliation -------------------------------------------------------------------------


class SeedLevelOut(BaseModel):
    reopen_date: date
    level: float
    status_on_list: Literal["open", "filled"]
    marked_invalid: bool


class MatchedGapOut(BaseModel):
    id: int
    kind: GapKind
    tier: GapTier
    formed_at: datetime
    direction: Direction
    zone_low: float
    zone_high: float
    fill_target: float
    contract_symbol: str | None
    status: GapStatus
    fill_pct: float
    filled_at: datetime | None
    tracked: bool


class SeedRowOut(BaseModel):
    seed: SeedLevelOut
    seed_gap_id: int | None
    week_start: datetime
    week_end: datetime
    matched: MatchedGapOut | None
    distance_pct: float | None
    agrees: bool | None
    reason: UnmatchedReason | None
    explanation: str
    hints: list[str]


class ReconciliationSummaryOut(BaseModel):
    seeds: int
    matched: int
    agree: int
    disagree: int
    no_verdict: int
    unmatched: int


class ReconciliationOut(BaseModel):
    instrument: str
    tolerance_pct: float
    as_of: datetime
    tracked_until: datetime | None
    summary: ReconciliationSummaryOut
    rows: list[SeedRowOut]  # in list order


def _matched_out(g: CandidateGap) -> MatchedGapOut:
    return MatchedGapOut(
        id=g.id,
        kind=g.kind,
        tier=g.tier,
        formed_at=g.formed_at,
        direction=g.direction,
        zone_low=g.zone_low,
        zone_high=g.zone_high,
        fill_target=g.fill_target,
        contract_symbol=g.contract_symbol,
        status=g.status,
        fill_pct=g.fill_pct,
        filled_at=g.filled_at,
        tracked=g.tracked,
    )


def _seed_row_out(m: SeedMatch) -> SeedRowOut:
    status_on_list: Literal["open", "filled"] = (
        "filled" if m.seed.status_on_list == "filled" else "open"
    )
    return SeedRowOut(
        seed=SeedLevelOut(
            reopen_date=m.seed.reopen_date,
            level=m.seed.level_usd,
            status_on_list=status_on_list,
            marked_invalid=m.seed.marked_invalid,
        ),
        seed_gap_id=m.seed_gap_id,
        week_start=m.week_start,
        week_end=m.week_end,
        matched=None if m.matched is None else _matched_out(m.matched),
        distance_pct=m.distance_pct,
        agrees=m.agrees,
        reason=m.reason,
        explanation=m.explanation,
        hints=list(m.hints),
    )


@router.get("/gaps/reconciliation")
def gap_reconciliation(
    _: UserDep,
    reader: GapReaderDep,
    market: MarketReaderDep,
    analysis: AnalysisStoreDep,
    now: NowDep,
) -> ReconciliationOut:
    """Each seed level against the computed BTC session gaps of the same week: the nearest fill
    target within `gaps.seed_match_tolerance_pct`, its computed status and whether it agrees with
    the list; for an unmatched level, why and what to look at. The list is read from code, so the
    report works before `swellchart-data gaps seed` has run."""
    btc = _instruments(market).get(SEED_INSTRUMENT_KEY)
    if btc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown instrument: {SEED_INSTRUMENT_KEY}")
    settings = AnalysisSettings.from_overrides(analysis.load_overrides())
    start, end = inputs_range(SEED_GAPS)
    inputs = reader.seed_inputs(btc.id, start, end)
    report = reconcile_seeds(SEED_GAPS, inputs, settings.gaps)
    return ReconciliationOut(
        instrument=btc.key,
        tolerance_pct=settings.gaps.seed_match_tolerance_pct,
        as_of=now,
        tracked_until=inputs.tracked_until,
        summary=ReconciliationSummaryOut(
            seeds=report.seeds,
            matched=report.matched,
            agree=report.agree,
            disagree=report.disagree,
            no_verdict=report.no_verdict,
            unmatched=report.unmatched,
        ),
        rows=[_seed_row_out(m) for m in report.rows],
    )
