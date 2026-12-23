"""The Databento client for the CME ingest (spec: Data layer › Sources, CME rows).

`DatabentoClient` is what the CME ingest needs from Databento. `HistoricalDatabentoClient`
implements it on the historical API; tests use `tests/databento_fakes.FakeDatabento`.

`databento` (pandas, pyarrow) is imported only inside `make_databento_client` and `_call`, so the
API process never loads it. This is the only module that may import it.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Protocol

import polars as pl
from pydantic import SecretStr

from swellchart.domain import DatabentoSchema, DatabentoSType

log = logging.getLogger(__name__)

GLBX = "GLBX.MDP3"


class DatabentoError(Exception):
    """Databento refused the request (bad symbols, key, range)."""


class DatabentoUnavailable(DatabentoError):  # noqa: N818
    """Transient: 5xx, 408, 429, network, stream errors. Try later."""


class DatabentoNotConfigured(DatabentoError):  # noqa: N818
    """DATABENTO_API_KEY is not set."""


@dataclass(frozen=True, slots=True)
class DatabentoRequest:
    schema: DatabentoSchema
    symbols: tuple[str, ...]  # continuous ("BTC.v.0") or instrument ids as strings
    stype_in: DatabentoSType
    start: datetime  # aware UTC, inclusive
    end: datetime  # aware UTC, exclusive; > start
    dataset: str = GLBX


OHLCV_SCHEMA: dict[str, pl.DataType | type[pl.DataType]] = {
    "ts_open": pl.Datetime("us", "UTC"),
    "instrument_id": pl.Int64,
    "symbol": pl.String,
    "o": pl.Float64,
    "h": pl.Float64,
    "l": pl.Float64,
    "c": pl.Float64,
    "v": pl.Float64,
}
DEFINITION_SCHEMA: dict[str, pl.DataType | type[pl.DataType]] = {
    "ts_recv": pl.Datetime("us", "UTC"),
    "instrument_id": pl.Int64,
    "symbol": pl.String,
    "raw_symbol": pl.String,
    "instrument_class": pl.String,
    "expiration": pl.Datetime("us", "UTC"),
    "maturity_year": pl.Int64,
    "maturity_month": pl.Int64,
    "min_price_increment": pl.Float64,
    "unit_of_measure_qty": pl.Float64,
}


class DatabentoClient(Protocol):
    def available_end(self, schema: DatabentoSchema) -> datetime:
        """The end of the data the dataset has now (metadata.get_dataset_range)."""
        ...

    def estimate_cost(self, request: DatabentoRequest) -> float:
        """USD, metadata.get_cost (free)."""
        ...

    def fetch(self, request: DatabentoRequest) -> pl.DataFrame:
        """An OHLCV_SCHEMA or DEFINITION_SCHEMA frame, by `request.schema`; sorted by time."""
        ...

    def resolve_raw_symbols(
        self, instrument_ids: Sequence[int], start: date, end: date
    ) -> dict[int, list[tuple[date, date, str]]]:
        """symbology.resolve instrument_id -> raw_symbol (free): per id, [d0, d1) and symbol."""
        ...


# Converters ------------------------------------------------------------------------------------


def ohlcv_frame(raw: pl.DataFrame) -> pl.DataFrame:
    """`DBNStore.to_pl(price_type="float", pretty_ts=True, map_symbols=True)` of an ohlcv-1m
    request as an OHLCV_SCHEMA frame. For OHLCV, `ts_event` is the bar's open."""
    needed = {"ts_event", "instrument_id", "symbol", "open", "high", "low", "close", "volume"}
    if raw.is_empty() or not needed <= set(raw.columns):
        return pl.DataFrame(schema=OHLCV_SCHEMA)
    out = raw.select(
        pl.col("ts_event").dt.convert_time_zone("UTC").dt.cast_time_unit("us").alias("ts_open"),
        pl.col("instrument_id").cast(pl.Int64),
        pl.col("symbol").cast(pl.String),
        pl.col("open").cast(pl.Float64).alias("o"),
        pl.col("high").cast(pl.Float64).alias("h"),
        pl.col("low").cast(pl.Float64).alias("l"),
        pl.col("close").cast(pl.Float64).alias("c"),
        pl.col("volume").cast(pl.Float64).alias("v"),
    )
    return out.sort("ts_open", "symbol", maintain_order=True).cast(OHLCV_SCHEMA)  # type: ignore[arg-type]


def definition_frame(raw: pl.DataFrame) -> pl.DataFrame:
    """The same for a definition request, as a DEFINITION_SCHEMA frame sorted by `ts_recv`."""
    if raw.is_empty() or not set(DEFINITION_SCHEMA) <= set(raw.columns):
        return pl.DataFrame(schema=DEFINITION_SCHEMA)
    out = raw.select(
        pl.col("ts_recv").dt.convert_time_zone("UTC").dt.cast_time_unit("us"),
        pl.col("instrument_id").cast(pl.Int64),
        pl.col("symbol").cast(pl.String),
        pl.col("raw_symbol").cast(pl.String),
        pl.col("instrument_class").cast(pl.String),
        pl.col("expiration").dt.convert_time_zone("UTC").dt.cast_time_unit("us"),
        pl.col("maturity_year").cast(pl.Int64),
        pl.col("maturity_month").cast(pl.Int64),
        pl.col("min_price_increment").cast(pl.Float64),
        pl.col("unit_of_measure_qty").cast(pl.Float64),
    )
    return out.sort("ts_recv", maintain_order=True).cast(DEFINITION_SCHEMA)  # type: ignore[arg-type]


def _parse_instant(text: str) -> datetime:
    """An ISO instant that may carry nanoseconds and a Z."""
    value = text.strip().replace("Z", "+00:00")
    head, sep, rest = value.partition(".")
    if sep:
        digits = ""
        tail = ""
        for i, ch in enumerate(rest):
            if ch.isdigit():
                digits += ch
            else:
                tail = rest[i:]
                break
        value = f"{head}.{digits[:6].ljust(6, '0')}{tail}"
    parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def parse_dataset_end(info: Mapping[str, Any], schema: DatabentoSchema) -> datetime:
    """The end of the data for `schema` from `metadata.get_dataset_range`."""
    per_schema = info.get("schema")
    entry = per_schema.get(schema.value) if isinstance(per_schema, Mapping) else None
    text = entry.get("end") if isinstance(entry, Mapping) else None
    if not text:
        text = info.get("end")
    if not isinstance(text, str) or not text:
        raise DatabentoError("dataset range has no end")
    try:
        return _parse_instant(text)
    except ValueError as exc:
        raise DatabentoError(f"dataset range end is not a time: {text!r}") from exc


def parse_resolution(res: Mapping[str, Any]) -> dict[int, list[tuple[date, date, str]]]:
    """`symbology.resolve` output: {"result": {"4242": [{"d0", "d1", "s"}, ...]}}."""
    out: dict[int, list[tuple[date, date, str]]] = {}
    result = res.get("result")
    if not isinstance(result, Mapping):
        return out
    for key, intervals in result.items():
        if not str(key).isdigit() or not isinstance(intervals, list):
            continue
        rows: list[tuple[date, date, str]] = []
        for interval in intervals:
            symbol = interval.get("s")
            if not symbol:
                continue
            rows.append(
                (
                    date.fromisoformat(str(interval["d0"])),
                    date.fromisoformat(str(interval["d1"])),
                    str(symbol),
                )
            )
        if rows:
            out[int(key)] = rows
    return out


# The real client -------------------------------------------------------------------------------


def _status(exc: BaseException) -> int | None:
    status = getattr(exc, "http_status", None)
    return status if isinstance(status, int) else None


class HistoricalDatabentoClient:
    """`DatabentoClient` on a `databento.Historical` (typed Any: the package is heavy)."""

    def __init__(self, historical: Any) -> None:
        self._h = historical

    def _call[T](self, name: str, fn: Callable[[], T]) -> T:
        import databento
        import requests

        try:
            return fn()
        except databento.BentoClientError as exc:
            if _status(exc) in (408, 429):
                raise DatabentoUnavailable(f"{name}: {exc}") from exc
            raise DatabentoError(f"{name}: HTTP {_status(exc)}: {exc}") from exc
        except (databento.BentoServerError, databento.BentoError) as exc:
            raise DatabentoUnavailable(f"{name}: {exc}") from exc
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
            raise DatabentoUnavailable(f"{name}: {exc}") from exc

    def available_end(self, schema: DatabentoSchema) -> datetime:
        info = self._call(
            "get_dataset_range", lambda: self._h.metadata.get_dataset_range(dataset=GLBX)
        )
        return parse_dataset_end(info, schema)

    def estimate_cost(self, request: DatabentoRequest) -> float:
        cost = self._call(
            "get_cost",
            lambda: float(
                self._h.metadata.get_cost(
                    dataset=request.dataset,
                    start=request.start,
                    end=request.end,
                    symbols=list(request.symbols),
                    schema=request.schema.value,
                    stype_in=request.stype_in.value,
                )
            ),
        )
        if not math.isfinite(cost) or cost < 0:
            raise DatabentoError(f"get_cost: unusable estimate {cost!r}")
        return cost

    def fetch(self, request: DatabentoRequest) -> pl.DataFrame:
        def run() -> pl.DataFrame:
            store = self._h.timeseries.get_range(
                dataset=request.dataset,
                start=request.start,
                end=request.end,
                symbols=list(request.symbols),
                schema=request.schema.value,
                stype_in=request.stype_in.value,
                stype_out="instrument_id",
            )
            raw = store.to_pl(price_type="float", pretty_ts=True, map_symbols=True)
            if request.schema is DatabentoSchema.DEFINITION:
                return definition_frame(raw)
            return ohlcv_frame(raw)

        return self._call("get_range", run)

    def resolve_raw_symbols(
        self, instrument_ids: Sequence[int], start: date, end: date
    ) -> dict[int, list[tuple[date, date, str]]]:
        res = self._call(
            "symbology.resolve",
            lambda: self._h.symbology.resolve(
                dataset=GLBX,
                symbols=[str(i) for i in instrument_ids],
                stype_in="instrument_id",
                stype_out="raw_symbol",
                start_date=start,
                end_date=end,
            ),
        )
        return parse_resolution(res)


def make_databento_client(key: SecretStr | str | None) -> HistoricalDatabentoClient:
    """A client on the historical API. The key is always passed: `Historical()` without one reads
    the environment."""
    plain = key.get_secret_value() if isinstance(key, SecretStr) else key
    if plain is None or not plain.strip():
        raise DatabentoNotConfigured("DATABENTO_API_KEY is not set")
    import databento

    return HistoricalDatabentoClient(databento.Historical(key=plain.strip()))


class RetryingDatabento:
    """Retries `DatabentoUnavailable` on every method (2, 4, 8 s), then raises. Backfills and the
    CLI use it; the live poll does not, because the next poll is its retry."""

    def __init__(
        self,
        client: DatabentoClient,
        *,
        attempts: int = 4,
        first_delay: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self._attempts = attempts
        self._first_delay = first_delay
        self._sleep = sleep

    @property
    def inner(self) -> DatabentoClient:
        """The wrapped client: one attempt per call."""
        return self._client

    def retry[T](self, name: str, fn: Callable[[], T]) -> T:
        delay = self._first_delay
        for attempt in range(1, self._attempts + 1):
            try:
                return fn()
            except DatabentoUnavailable as exc:
                if attempt == self._attempts:
                    raise
                log.warning(
                    "%s failed (%s); retry %d of %d in %.0f s",
                    name,
                    exc,
                    attempt,
                    self._attempts - 1,
                    delay,
                )
                self._sleep(delay)
                delay *= 2
        raise AssertionError("unreachable")

    def available_end(self, schema: DatabentoSchema) -> datetime:
        return self.retry("available_end", lambda: self._client.available_end(schema))

    def estimate_cost(self, request: DatabentoRequest) -> float:
        return self.retry("estimate_cost", lambda: self._client.estimate_cost(request))

    def fetch(self, request: DatabentoRequest) -> pl.DataFrame:
        return self.retry("fetch", lambda: self._client.fetch(request))

    def resolve_raw_symbols(
        self, instrument_ids: Sequence[int], start: date, end: date
    ) -> dict[int, list[tuple[date, date, str]]]:
        return self.retry(
            "resolve_raw_symbols",
            lambda: self._client.resolve_raw_symbols(instrument_ids, start, end),
        )
