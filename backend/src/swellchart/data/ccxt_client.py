"""`ExchangeClient` over ccxt, on public endpoints only (no keys). The only module that imports
ccxt: it loads every exchange and takes a second or more, so only the worker and `swellchart-data`
import this module (and they do it inside functions)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import polars as pl

from swellchart.data.exchanges import FeedError, FeedUnavailable, FundingRate, PerpQuote
from swellchart.domain import Timeframe
from swellchart.planner.exchange import RiskTier

OPTIONS: dict[str, dict[str, Any]] = {
    # Markets load from /api/v3/exchangeInfo only.
    "binance": {"fetchMarkets": {"types": ["spot"]}, "fetchCurrencies": False},
    "bybit": {"fetchMarkets": {"types": ["linear"]}},
}


def _ms(ts: datetime) -> int:
    return int(ts.timestamp() * 1000)


def _from_ms(ms: Any) -> datetime:
    return datetime.fromtimestamp(float(ms) / 1000, tz=UTC)


def _float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    return float(value)


class CcxtClient:
    """`ExchangeClient` over one ccxt exchange object. Calls are serialized with a lock: the
    worker's jobs share one client per venue, and a ccxt object is not thread-safe."""

    def __init__(self, exchange: Any) -> None:
        self._exchange = exchange
        self._lock = threading.Lock()
        self.venue: str = str(exchange.id)

    def _call(self, method: str, *args: Any) -> Any:
        import ccxt

        with self._lock:
            try:
                return getattr(self._exchange, method)(*args)
            except ccxt.NetworkError as exc:
                raise FeedUnavailable(f"{self.venue} {method}: {exc}") from exc
            except ccxt.BaseError as exc:
                raise FeedError(f"{self.venue} {method}: {exc}") from exc

    def fetch_ohlcv(self, symbol: str, tf: Timeframe, since: datetime, limit: int) -> pl.DataFrame:
        rows = self._call("fetch_ohlcv", symbol, tf.value, _ms(since), limit)
        if not rows:
            return pl.DataFrame(
                schema={
                    "ts_open": pl.Datetime("us", "UTC"),
                    "o": pl.Float64,
                    "h": pl.Float64,
                    "l": pl.Float64,
                    "c": pl.Float64,
                    "v": pl.Float64,
                }
            )
        frame = pl.DataFrame(
            {
                "ts_open": [int(r[0]) for r in rows],
                "o": [_float(r[1]) for r in rows],
                "h": [_float(r[2]) for r in rows],
                "l": [_float(r[3]) for r in rows],
                "c": [_float(r[4]) for r in rows],
                "v": [_float(r[5]) for r in rows],
            },
            schema={
                "ts_open": pl.Int64,
                "o": pl.Float64,
                "h": pl.Float64,
                "l": pl.Float64,
                "c": pl.Float64,
                "v": pl.Float64,
            },
        )
        return frame.with_columns(
            pl.from_epoch("ts_open", time_unit="ms")
            .dt.replace_time_zone("UTC")
            .dt.cast_time_unit("us")
        ).sort("ts_open")

    def fetch_funding_history(self, symbol: str, until: datetime, limit: int) -> list[FundingRate]:
        rows = self._call("fetch_funding_rate_history", symbol, None, limit, {"until": _ms(until)})
        rates = [
            FundingRate(_from_ms(r["timestamp"]), float(r["fundingRate"]))
            for r in rows
            if r.get("timestamp") is not None and r.get("fundingRate") is not None
        ]
        return sorted(rates, key=lambda r: r.ts)

    def fetch_perp_quote(self, symbol: str) -> PerpQuote:
        info = self._call("fetch_funding_rate", symbol)
        mark = _float(info.get("markPrice"))
        rate = _float(info.get("fundingRate"))
        if mark is None or rate is None:
            raise FeedError(f"{self.venue} {symbol}: no mark price or funding rate in the answer")
        interval = info.get("interval")
        hours = (
            float(interval[:-1]) if isinstance(interval, str) and interval.endswith("h") else None
        )
        next_at = info.get("fundingTimestamp")
        snapshot = info.get("timestamp")
        return PerpQuote(
            mark_price=mark,
            index_price=_float(info.get("indexPrice")),
            funding_rate=rate,
            next_funding_at=None if next_at is None else _from_ms(next_at),
            funding_interval_hours=hours,
            ts=None if snapshot is None else _from_ms(snapshot),
        )

    def fetch_risk_tiers(self, symbol: str) -> list[RiskTier]:
        rows = self._call("fetch_market_leverage_tiers", symbol)
        tiers = []
        for row in rows:
            info = row["info"]
            tiers.append(
                RiskTier(
                    int(info["id"]),
                    float(info["riskLimitValue"]),
                    float(info["maintenanceMargin"]),
                    float(info["initialMargin"]),
                    float(info["maxLeverage"]),
                    float(info.get("mmDeduction") or 0),
                )
            )
        return sorted(tiers, key=lambda t: t.risk_limit_value)


def make_ccxt_client(
    venue: str, *, binance_api_url: str | None = None, timeout_ms: int = 10_000
) -> CcxtClient:
    import ccxt

    exchange = getattr(ccxt, venue)(
        {"enableRateLimit": True, "timeout": timeout_ms, "options": OPTIONS.get(venue, {})}
    )
    if venue == "binance" and binance_api_url:
        exchange.urls["api"]["public"] = f"{binance_api_url.rstrip('/')}/api/v3"
    if venue == "bybit":
        # Bybit's transient errors that ccxt reads as permanent, which ended a backfill at the
        # first one: server timeout, internal error ("svc error"), system-wide rate protection
        # (https://bybit-exchange.github.io/docs/v5/error). As NetworkErrors they are retried.
        for code in ("10000", "10016", "10429"):
            exchange.exceptions["exact"][code] = ccxt.ExchangeNotAvailable
    return CcxtClient(exchange)


ClientFactory = Callable[[str], CcxtClient]
