"""Funding, mark price and risk tiers of a perpetual (spec: Trade planner › Size, leverage and
liquidation), and how sizing reads them. Must not import ccxt: the API imports this module."""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from psycopg_pool import ConnectionPool

from swellchart.data.exchanges import (
    CryptoSource,
    ExchangeClient,
    FeedError,
    FundingRate,
    PerpQuote,
)
from swellchart.data.frame import Instrument
from swellchart.db import exact_connection, get_pool
from swellchart.planner.exchange import BYBIT_BTCUSDT_PERP, PerpSpec, RiskTier

log = logging.getLogger(__name__)

FUNDING_PAGE = 200  # Bybit's maximum per request
LIVE_FUNDING_MAX_AGE = timedelta(minutes=15)
DEFAULT_PERP_SPECS: Mapping[str, PerpSpec] = {BYBIT_BTCUSDT_PERP.key: BYBIT_BTCUSDT_PERP}
# For a source marked as a perpetual that has no entry above; its bars are still fetched.
NO_PERP_FACTS = (
    "%s is marked as a perpetual but has no lot and tick sizes in DEFAULT_PERP_SPECS: "
    "its funding, mark price and risk tiers are not fetched"
)


@dataclass(frozen=True, slots=True)
class StoredQuote:
    quote: PerpQuote
    fetched_at: datetime


@dataclass(frozen=True, slots=True)
class PerpFacts:
    """What sizing reads for one perpetual."""

    tiers: tuple[RiskTier, ...]  # lowest limit first; () when none stored
    quote: StoredQuote | None


class PerpReader(Protocol):
    def perp_facts(self, key: str) -> PerpFacts: ...


class PerpStore(PerpReader, Protocol):
    def upsert_quote(self, instrument_id: int, quote: PerpQuote, fetched_at: datetime) -> None: ...

    def upsert_funding(self, instrument_id: int, rates: Sequence[FundingRate]) -> int: ...

    def funding_history(
        self, instrument_id: int, start: datetime, end: datetime
    ) -> list[FundingRate]: ...

    def risk_tiers(self, instrument_id: int) -> tuple[RiskTier, ...]: ...

    def replace_risk_tiers(
        self, instrument_id: int, tiers: Sequence[RiskTier], fetched_at: datetime
    ) -> bool:
        """Atomic; False (only fetched_at updated) when the tiers equal the stored ones."""
        ...


_TIER_COLUMNS = (
    "tier_id, risk_limit_value, maintenance_margin_rate, initial_margin_rate, max_leverage, "
    "mm_deduction"
)
_INSERT_TIER = (
    "insert into risk_tier (instrument_id, tier_id, risk_limit_value, maintenance_margin_rate, "
    "initial_margin_rate, max_leverage, mm_deduction, fetched_at) "
    "values (%s, %s, %s, %s, %s, %s, %s, %s)"
)


class PostgresPerpStore:
    """`PerpStore` on Postgres. The pool is looked up lazily, so tests can pass their own."""

    def __init__(self, pool: ConnectionPool | None = None) -> None:
        self._given = pool

    def _pool(self) -> ConnectionPool:
        return self._given or get_pool()

    def perp_facts(self, key: str) -> PerpFacts:
        with exact_connection(self._pool()) as conn:
            tiers = conn.execute(
                f"select {_TIER_COLUMNS} from risk_tier t "  # noqa: S608
                "join instrument i on i.id = t.instrument_id where i.key = %s "
                "order by t.risk_limit_value",
                [key],
            ).fetchall()
            row = conn.execute(
                "select q.mark_price, q.index_price, q.funding_rate, q.next_funding_at, "
                "q.funding_interval_hours, q.ts, q.fetched_at from perp_quote q "
                "join instrument i on i.id = q.instrument_id where i.key = %s",
                [key],
            ).fetchone()
        quote = None
        if row is not None:
            quote = StoredQuote(PerpQuote(row[0], row[1], row[2], row[3], row[4], row[5]), row[6])
        return PerpFacts(tuple(RiskTier(*t) for t in tiers), quote)

    def upsert_quote(self, instrument_id: int, quote: PerpQuote, fetched_at: datetime) -> None:
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into perp_quote (instrument_id, ts, mark_price, index_price, funding_rate, "
                "next_funding_at, funding_interval_hours, fetched_at) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s) "
                "on conflict (instrument_id) do update set ts = excluded.ts, "
                "mark_price = excluded.mark_price, index_price = excluded.index_price, "
                "funding_rate = excluded.funding_rate, next_funding_at = excluded.next_funding_at, "
                "funding_interval_hours = excluded.funding_interval_hours, "
                "fetched_at = excluded.fetched_at",
                [
                    instrument_id,
                    quote.ts or fetched_at,
                    quote.mark_price,
                    quote.index_price,
                    quote.funding_rate,
                    quote.next_funding_at,
                    quote.funding_interval_hours,
                    fetched_at,
                ],
            )

    def upsert_funding(self, instrument_id: int, rates: Sequence[FundingRate]) -> int:
        if not rates:
            return 0
        with exact_connection(self._pool()) as conn:
            conn.execute(
                "insert into funding_rate (instrument_id, ts, rate) "
                "select %s, unnest(%s::timestamptz[]), unnest(%s::float8[]) "
                "on conflict (instrument_id, ts) do update set rate = excluded.rate",
                [instrument_id, [r.ts for r in rates], [r.rate for r in rates]],
            )
        return len(rates)

    def funding_history(
        self, instrument_id: int, start: datetime, end: datetime
    ) -> list[FundingRate]:
        with exact_connection(self._pool()) as conn:
            rows = conn.execute(
                "select ts, rate from funding_rate where instrument_id = %s "
                "and ts >= %s and ts < %s order by ts",
                [instrument_id, start, end],
            ).fetchall()
        return [FundingRate(r[0], r[1]) for r in rows]

    def risk_tiers(self, instrument_id: int) -> tuple[RiskTier, ...]:
        with exact_connection(self._pool()) as conn:
            return self._tiers(conn, instrument_id)

    @staticmethod
    def _tiers(conn: object, instrument_id: int) -> tuple[RiskTier, ...]:
        rows = conn.execute(  # type: ignore[attr-defined]
            f"select {_TIER_COLUMNS} from risk_tier where instrument_id = %s "  # noqa: S608
            "order by risk_limit_value",
            [instrument_id],
        ).fetchall()
        return tuple(RiskTier(*r) for r in rows)

    def replace_risk_tiers(
        self, instrument_id: int, tiers: Sequence[RiskTier], fetched_at: datetime
    ) -> bool:
        with exact_connection(self._pool()) as conn, conn.transaction():
            if self._tiers(conn, instrument_id) == tuple(tiers):
                conn.execute(
                    "update risk_tier set fetched_at = %s where instrument_id = %s",
                    [fetched_at, instrument_id],
                )
                return False
            conn.execute("delete from risk_tier where instrument_id = %s", [instrument_id])
            with conn.cursor() as cur:
                cur.executemany(
                    _INSERT_TIER,
                    [
                        (
                            instrument_id,
                            t.tier_id,
                            t.risk_limit_value,
                            t.maintenance_margin_rate,
                            t.initial_margin_rate,
                            t.max_leverage,
                            t.mm_deduction,
                            fetched_at,
                        )
                        for t in tiers
                    ],
                )
        return True


def get_perp_reader() -> PerpReader:
    return PostgresPerpStore()


# Sizing helpers -----------------------------------------------------------------------------


def live_perp_spec(default: PerpSpec, facts: PerpFacts) -> PerpSpec:
    """`default` with the stored risk tiers and funding interval; `default` itself when there is
    nothing stored or the stored tiers are invalid."""
    changes: dict[str, object] = {}
    if facts.tiers:
        changes["risk_tiers"] = facts.tiers
    if facts.quote is not None and facts.quote.quote.funding_interval_hours:
        changes["funding_interval_hours"] = facts.quote.quote.funding_interval_hours
    if not changes:
        return default
    try:
        return dataclasses.replace(default, **changes)  # type: ignore[arg-type]
    except ValueError as exc:
        log.warning("Stored perp facts for %s are invalid, using the default: %s", default.key, exc)
        return default


def live_funding_rate(
    facts: PerpFacts, *, now: datetime, max_age: timedelta = LIVE_FUNDING_MAX_AGE
) -> float | None:
    """The stored current rate when fetched within `max_age`, else None."""
    if facts.quote is None or now - facts.quote.fetched_at > max_age:
        return None
    return facts.quote.quote.funding_rate


class PerpSync:
    """Quote, funding and tiers of one perpetual, for the worker's jobs and the CLI."""

    def __init__(
        self,
        client: ExchangeClient,
        store: PerpStore,
        source: CryptoSource,
        instrument: Instrument,
        default: PerpSpec,
    ) -> None:
        self._client = client
        self._store = store
        self.source = source
        self.instrument = instrument
        self._default = default

    def quote(self, now: datetime) -> PerpQuote:
        quote = self._client.fetch_perp_quote(self.source.symbol)
        self._store.upsert_quote(self.instrument.id, quote, now)
        return quote

    def funding(self, now: datetime, *, since: datetime | None = None) -> int:
        """Live (`since` None): the newest page. Backfill: walk back from `now` until a page is
        empty or reaches `since`. Idempotent, so a re-run is the resume."""
        until = now
        total = 0
        while True:
            page = self._client.fetch_funding_history(self.source.symbol, until, FUNDING_PAGE)
            if not page:
                break
            oldest = page[0].ts
            keep = [r for r in page if since is None or r.ts >= since]
            total += self._store.upsert_funding(self.instrument.id, keep)
            if since is None:
                break
            log.info(
                "%s funding: %d stored so far, back to %s",
                self.source.key,
                total,
                oldest.isoformat(),
            )
            if oldest <= since:
                break
            if oldest >= until:
                raise FeedError(f"{self.source.key}: funding history made no progress")
            until = oldest - timedelta(milliseconds=1)
        return total

    def tiers(self, now: datetime) -> bool:
        tiers = tuple(self._client.fetch_risk_tiers(self.source.symbol))
        try:
            dataclasses.replace(self._default, risk_tiers=tiers)
        except ValueError as exc:
            log.error("Not storing the %s risk tiers: %s", self.source.key, exc)
            return False
        changed = self._store.replace_risk_tiers(self.instrument.id, tiers, now)
        if changed:
            log.info("%s risk tiers changed: %d tiers stored", self.source.key, len(tiers))
        return changed
