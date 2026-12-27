"""CME products, contract symbols, roll detection, MBT fill-in and the definition check
(spec: Data layer › Sources, CME rows; Domain facts 3 and 4). Pure: no database, no Databento."""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import polars as pl

from swellchart.data.frame import CANDLE_COLUMNS, CANDLE_SCHEMA, Candle, Instrument

ROLL_RULE = "v"  # Databento's volume roll: rank by the previous day's volume (TradingView's rule)
MONTH_CODES = "FGHJKMNQUVXZ"
CONTRACT_VENUE = "cme"


@dataclass(frozen=True, slots=True)
class CmeProduct:
    root: str  # CME product code and Databento continuous root
    history_start: datetime  # first data worth requesting (UTC)
    ranks: int = 2  # 0 = front month (the continuous series), 1 = next contract
    fill_from: CmeProduct | None = None  # the micro contract that fills its missing minutes

    @property
    def key(self) -> str:
        return f"{self.root}@cme-continuous"

    def continuous(self, rank: int) -> str:
        return f"{self.root}.{ROLL_RULE}.{rank}"

    @property
    def symbols(self) -> tuple[str, ...]:
        return tuple(self.continuous(r) for r in range(self.ranks))


# MBT launched 2021-05-03 (its session opens Sunday evening).
CME_MBT = CmeProduct("MBT", datetime(2021, 5, 2, tzinfo=UTC), ranks=1)
# MET launched 2021-12-06 (its session opens Sunday evening).
CME_MET = CmeProduct("MET", datetime(2021, 12, 5, tzinfo=UTC), ranks=1)
CME_PRODUCTS: tuple[CmeProduct, ...] = (
    # BTC's first session was the evening of 2017-12-17 (CT).
    CmeProduct("BTC", datetime(2017, 12, 17, tzinfo=UTC), fill_from=CME_MBT),
    CmeProduct("ES", datetime(2017, 12, 1, tzinfo=UTC)),
    CmeProduct("NQ", datetime(2017, 12, 1, tzinfo=UTC)),
    CmeProduct("GC", datetime(2017, 12, 1, tzinfo=UTC)),
    CmeProduct("CL", datetime(2017, 12, 1, tzinfo=UTC)),
    # Ether's first session was the evening of 2021-02-07 (CT). Last, so that a run of the active
    # products goes on with the others as before.
    CmeProduct("ETH", datetime(2021, 2, 7, tzinfo=UTC), fill_from=CME_MET),
)
# Filler key -> the product whose missing minutes it fills. A filler is not a product.
CME_FILLERS: Mapping[str, CmeProduct] = {
    p.fill_from.key: p for p in CME_PRODUCTS if p.fill_from is not None
}


def active_products(roots: Collection[str]) -> list[CmeProduct]:
    """The products of `data.cme_products`, in `CME_PRODUCTS` order."""
    return [p for p in CME_PRODUCTS if p.root in roots]


def inactive_keys(roots: Collection[str]) -> set[str]:
    """The instrument keys of the CME products that are not active."""
    active = {p.key for p in active_products(roots)}
    return {p.key for p in CME_PRODUCTS} - active


def product_for(key: str) -> CmeProduct:
    """A filler (MBT, MET) is not a product to backfill: it only fills another."""
    for product in CME_PRODUCTS:
        if product.key == key:
            return product
    raise KeyError(f"No CME product {key!r}")


@dataclass(frozen=True, slots=True)
class ContractInfo:
    root: str
    contract_symbol: str  # BTCZ2026
    raw_symbol: str  # BTCZ6
    databento_id: int
    expiration: datetime | None
    tick_size: float | None  # the definition's min_price_increment; None from symbology
    multiplier: float | None  # the definition's unit_of_measure_qty


def contract_symbol(root: str, year: int, month: int) -> str:
    if not 1 <= month <= 12:
        raise ValueError(f"month must be 1..12, got {month}")
    return f"{root}{MONTH_CODES[month - 1]}{year:04d}"


def contract_from_raw(root: str, raw: str, on: date) -> tuple[int, int]:
    """(year, month) of a raw symbol such as `ESZ7` or `ESZ27`, seen on the date `on`.

    A one-digit year is the smallest year that is not before `on`'s month and ends in that digit:
    a contract never trades after its maturity month (CL trades in the month before delivery;
    GC, ES and BTC expire within theirs)."""
    if not raw.startswith(root):
        raise ValueError(f"{raw!r} is not a {root} contract")
    rest = raw[len(root) :]
    if len(rest) not in (2, 3) or rest[0] not in MONTH_CODES or not rest[1:].isdigit():
        raise ValueError(f"{raw!r} is not a {root} contract symbol")
    month = MONTH_CODES.index(rest[0]) + 1
    if len(rest) == 3:
        return 2000 + int(rest[1:]), month
    digit = int(rest[1:])
    year = on.year - 1
    while year % 10 != digit or (year, month) < (on.year, on.month):
        year += 1
    return year, month


def contract_key(contract: str) -> str:
    return f"{contract}@{CONTRACT_VENUE}-future"


def equivalent_contract(contract: str, from_root: str, to_root: str) -> str:
    """`MBTZ2026` -> `BTCZ2026`."""
    if not contract.startswith(from_root):
        raise ValueError(f"{contract!r} does not start with {from_root!r}")
    return to_root + contract[len(from_root) :]


# Rolls -----------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ContractRoll:
    ts: datetime  # ts_open of the new contract's first bar in the continuous series
    from_contract: str
    to_contract: str
    last_price_from: float  # close of the old contract's last bar
    first_price_to: float  # open of the new contract's first bar


def detect_rolls(bars: pl.DataFrame, *, before: Candle | None) -> list[ContractRoll]:
    """The changes of `contract_symbol` along a continuous candle frame sorted by `ts_open`,
    against `before`, the stored bar just before it. Prices come from the adjacent bars, spikes
    included."""
    if bars.is_empty():
        return []
    if bars["contract_symbol"].null_count() > 0:
        raise ValueError("every continuous bar needs a contract_symbol")
    frame = bars.select("ts_open", "o", "c", "contract_symbol")
    if before is not None and before.contract_symbol is not None:
        head = pl.DataFrame(
            {
                "ts_open": [before.ts_open],
                "o": [before.o],
                "c": [before.c],
                "contract_symbol": [before.contract_symbol],
            },
            schema=frame.schema,
        )
        frame = pl.concat([head, frame])
    changed = (
        frame.with_columns(
            pl.col("contract_symbol").shift(1).alias("from_contract"),
            pl.col("c").shift(1).alias("last_price_from"),
        )
        .filter(
            pl.col("from_contract").is_not_null()
            & (pl.col("from_contract") != pl.col("contract_symbol"))
        )
        .sort("ts_open")
    )
    return [
        ContractRoll(
            row["ts_open"],
            row["from_contract"],
            row["contract_symbol"],
            row["last_price_from"],
            row["o"],
        )
        for row in changed.iter_rows(named=True)
    ]


# MBT fill-in -----------------------------------------------------------------------------------

FILL_COLUMNS = (*CANDLE_COLUMNS, "source_contract")
FILL_SCHEMA: dict[str, Any] = {**CANDLE_SCHEMA, "source_contract": pl.String}


def mbt_fill_in(
    btc: pl.DataFrame,
    mbt: pl.DataFrame,
    *,
    before: Candle | None,
    btc_root: str = "BTC",
    mbt_root: str = "MBT",
) -> pl.DataFrame:
    """The minutes MBT's front month can fill in BTC's continuous series: `CANDLE_COLUMNS` plus
    `source_contract`, one row per filled minute, with MBT's o/h/l/c and zero volume (BTC did not
    trade, and MBT volume counts another contract size).

    `mbt` has `ts_open`, `o`, `h`, `l`, `c` and `contract_symbol` (`MBTZ2026`). A minute BTC lacks
    is filled only when the BTC bar before it has MBT's equivalent contract (same expiry) and
    either the next BTC bar of the window has it too, or there is none and the minute is on the
    same UTC date as the bar before it: Databento's continuous mapping changes only between
    dates, so a minute at a window's edge is filled only when no roll can lie between."""
    empty = pl.DataFrame(schema=FILL_SCHEMA)
    if mbt.is_empty():
        return empty
    wanted = (
        mbt.filter(pl.col("contract_symbol").str.starts_with(mbt_root))
        .join(btc.select("ts_open"), on="ts_open", how="anti")
        .with_columns(
            (pl.lit(btc_root) + pl.col("contract_symbol").str.slice(len(mbt_root))).alias("equiv")
        )
        .sort("ts_open")
    )
    if wanted.is_empty():
        return empty
    previous = btc.select(
        pl.col("ts_open").alias("p_ts"), pl.col("contract_symbol").alias("p_contract")
    )
    if before is not None:
        head = pl.DataFrame(
            {"p_ts": [before.ts_open], "p_contract": [before.contract_symbol]},
            schema=previous.schema,
        )
        previous = pl.concat([head, previous])
    previous = previous.sort("p_ts")
    following = btc.select(
        pl.col("ts_open").alias("n_ts"), pl.col("contract_symbol").alias("n_contract")
    ).sort("n_ts")
    joined = (
        wanted.with_columns(pl.col("ts_open").alias("_m"))
        .join_asof(previous.with_columns(pl.col("p_ts").alias("_p")), left_on="_m", right_on="_p")
        .join_asof(
            following.with_columns(pl.col("n_ts").alias("_n")),
            left_on="_m",
            right_on="_n",
            strategy="forward",
        )
    )
    same_day = pl.col("ts_open").dt.date() == pl.col("p_ts").dt.date()
    kept = joined.filter(
        (pl.col("p_contract") == pl.col("equiv"))
        & ((pl.col("n_contract") == pl.col("equiv")) | (pl.col("n_contract").is_null() & same_day))
    )
    return kept.select(
        "ts_open",
        "o",
        "h",
        "l",
        "c",
        pl.lit(0.0).alias("v"),
        pl.col("equiv").alias("contract_symbol"),
        pl.lit(False).alias("is_spike"),
        pl.col("contract_symbol").alias("source_contract"),
    ).cast(FILL_SCHEMA)  # type: ignore[arg-type]


# Definition check ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DefinitionIssue:
    contract_symbol: str
    field: str  # "tick_size" | "multiplier"
    expected: float
    actual: float


def check_definition(product: Instrument, info: ContractInfo) -> list[DefinitionIssue]:
    """Compare a contract's definition with the product's instrument (None values are not
    checked)."""
    issues: list[DefinitionIssue] = []
    for name, expected, actual in (
        ("tick_size", product.tick_size, info.tick_size),
        ("multiplier", product.multiplier, info.multiplier),
    ):
        if actual is not None and not math.isclose(actual, expected, rel_tol=1e-9):
            issues.append(DefinitionIssue(info.contract_symbol, name, expected, actual))
    return issues
