"""The archive file format: month arithmetic, paths, Parquet round trip and the rows checksum."""

from __future__ import annotations

import hashlib
import io
import math
import struct
from datetime import UTC, date, datetime, timedelta

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.data.archive import (
    ArchiveCorrupt,
    ArchiveError,
    content_digest,
    covers,
    decode_parquet,
    encode_parquet,
    merge_month,
    month_of,
    month_start,
    months_between,
    next_month,
    object_path,
    retention_cutoff,
    settled_before,
)
from swellchart.data.frame import CANDLE_SCHEMA, conform, empty_candles

SEP = date(2026, 9, 1)


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def frame(rows: list[dict[str, object]]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=CANDLE_SCHEMA)


def bar(
    ts: datetime,
    price: float = 100.0,
    *,
    contract: str | None = None,
    spike: bool = False,
) -> dict[str, object]:
    return {
        "ts_open": ts,
        "o": price,
        "h": price + 1,
        "l": price - 1,
        "c": price,
        "v": 2.0,
        "contract_symbol": contract,
        "is_spike": spike,
    }


def sample() -> pl.DataFrame:
    return frame(
        [
            bar(utc(2026, 9, 1, 0, 0), 100.0),
            bar(utc(2026, 9, 1, 0, 1), 0.1 + 0.2, contract="BTCU6", spike=True),
            bar(utc(2026, 9, 30, 23, 59), 1e308),
        ]
    )


# Month helpers ------------------------------------------------------------------------------


def test_month_helpers() -> None:
    assert month_start(datetime(2026, 8, 31, 23, 59, 59, 999999, tzinfo=UTC)) == utc(2026, 8, 1)
    assert next_month(utc(2026, 12, 1)) == utc(2027, 1, 1)
    assert next_month(utc(2026, 2, 1)) == utc(2026, 3, 1)
    assert month_of(date(2026, 9, 1)) == utc(2026, 9, 1)


def test_months_between() -> None:
    assert months_between(utc(2026, 8, 15), utc(2026, 10, 3)) == [
        utc(2026, 8, 1),
        utc(2026, 9, 1),
        utc(2026, 10, 1),
    ]
    # An end exactly on a month start excludes that month; a start on one includes it.
    assert months_between(utc(2026, 8, 1), utc(2026, 9, 1)) == [utc(2026, 8, 1)]
    assert months_between(utc(2026, 8, 31, 23, 59), utc(2026, 9, 1, 0, 1)) == [
        utc(2026, 8, 1),
        utc(2026, 9, 1),
    ]
    assert months_between(utc(2026, 8, 5), utc(2026, 8, 5)) == []


def test_cutoffs() -> None:
    # 90 days before Mon 2026-12-21 is Tue 2026-09-22: the cutoff is that week's Monday.
    assert retention_cutoff(utc(2026, 12, 21, 23, 59), 90) == utc(2026, 9, 21)
    assert retention_cutoff(utc(2026, 12, 21, 3, 30), 90) == utc(2026, 9, 21)
    assert retention_cutoff(utc(2026, 12, 20), 90) == utc(2026, 9, 21)  # 09-21 itself is a Monday
    assert retention_cutoff(utc(2026, 12, 28), 90).weekday() == 0
    assert settled_before(utc(2026, 12, 5), 7) == utc(2026, 11, 1)
    assert settled_before(utc(2026, 12, 21), 7) == utc(2026, 12, 1)


def test_naive_datetimes_are_refused() -> None:
    naive = datetime(2026, 9, 1)  # noqa: DTZ001
    for call in (month_start, next_month, lambda d: retention_cutoff(d, 90)):
        with pytest.raises(ValueError, match="naive"):
            call(naive)
    with pytest.raises(ValueError, match="naive"):
        months_between(naive, utc(2026, 10, 1))


def test_object_path() -> None:
    digest = "3f2a9c0d11e4b7a8" + "0" * 48
    path = object_path("BTCUSDT@binance-spot", SEP, digest)
    assert path == "1m/BTCUSDT@binance-spot/2026/2026-09.3f2a9c0d11e4b7a8.parquet"
    for key in ("a/b", "a b", "", "x\n"):
        with pytest.raises(ArchiveError):
            object_path(key, SEP, digest)


# Parquet --------------------------------------------------------------------------------------


def test_parquet_round_trip() -> None:
    data = sample()
    back = decode_parquet(encode_parquet(data), SEP)
    assert back.equals(conform(data))
    assert back.schema == pl.Schema(CANDLE_SCHEMA)
    assert 5e-324 > 0
    tiny = frame([bar(utc(2026, 9, 1), 5e-324)])
    assert decode_parquet(encode_parquet(tiny), SEP).equals(tiny)


def test_parquet_keeps_microseconds_and_all_null_contracts() -> None:
    odd = frame([bar(datetime(2026, 9, 1, 0, 0, 0, 123456, tzinfo=UTC))])
    back = decode_parquet(encode_parquet(odd), SEP)
    assert back["ts_open"].to_list() == odd["ts_open"].to_list()
    assert back.schema["contract_symbol"] == pl.String


def _parquet(df: pl.DataFrame) -> bytes:
    buf = io.BytesIO()
    df.write_parquet(buf)
    return buf.getvalue()


def test_decode_refuses_bad_files() -> None:
    good = sample()
    cases: dict[str, bytes] = {
        "garbage": b"not parquet at all",
        "empty": b"",
        "missing column": _parquet(good.drop("v")),
        "extra column": _parquet(good.with_columns(pl.lit(1).alias("x"))),
        "naive time": _parquet(good.with_columns(pl.col("ts_open").dt.replace_time_zone(None))),
        "ms time": _parquet(good.with_columns(pl.col("ts_open").dt.cast_time_unit("ms"))),
        "unsorted": _parquet(good.reverse()),
        "duplicates": _parquet(pl.concat([good, good]).sort("ts_open")),
        "outside the month": _parquet(frame([bar(utc(2026, 10, 1))])),
        "before the month": _parquet(frame([bar(utc(2026, 8, 31, 23, 59))])),
    }
    for name, data in cases.items():
        with pytest.raises(ArchiveCorrupt):
            decode_parquet(data, SEP)
        assert name


# Checksum ---------------------------------------------------------------------------------------


def test_content_digest_golden() -> None:
    three = frame(
        [
            bar(utc(2026, 9, 1, 0, 0), 100.0),
            bar(utc(2026, 9, 1, 0, 1), 100.5, contract="BTCU6"),
            bar(utc(2026, 9, 1, 0, 2), 101.25, spike=True),
        ]
    )
    golden = "89cb85e3d6b58adb6ab50de34f342402f11812e27f95752ae38b6b46d1c50065"
    assert content_digest(three) == golden
    # The same bytes, built by hand from the documented layout.
    h = hashlib.sha256(b"swellchart-1m-v1\n")
    rows = three.rows(named=True)
    h.update(b"".join(struct.pack("<q", int(r["ts_open"].timestamp()) * 10**6) for r in rows))
    for name in ("o", "h", "l", "c", "v"):
        h.update(b"".join(struct.pack("<d", r[name]) for r in rows))
    h.update(bytes(int(r["is_spike"]) for r in rows))
    h.update(b"\xff\xff\xff\xff" + (5).to_bytes(4, "little") + b"BTCU6" + b"\xff\xff\xff\xff")
    h.update((3).to_bytes(8, "little"))
    assert h.hexdigest() == golden


def test_content_digest_ignores_order_and_negative_zero() -> None:
    data = sample()
    assert content_digest(data.reverse()) == content_digest(data)
    again = pl.concat([data, data.head(1).with_columns(pl.col("o") + 5)])
    assert content_digest(again) != content_digest(data)  # duplicate minute: last row wins
    zero = frame([bar(utc(2026, 9, 1))]).with_columns(pl.lit(0.0).alias("v"))
    negative = zero.with_columns(pl.lit(-0.0).alias("v"))
    assert content_digest(zero) == content_digest(negative)


def test_content_digest_sees_every_change() -> None:
    base = sample()
    digest = content_digest(base)
    nudged = base.with_columns(
        pl.when(pl.col("ts_open") == utc(2026, 9, 1, 0, 0))
        .then(math.nextafter(100.0, 200.0))
        .otherwise(pl.col("c"))
        .alias("c")
    )
    flipped = base.with_columns(pl.col("is_spike").not_())
    digests = {content_digest(nudged), content_digest(flipped)}
    contracts = {
        content_digest(base.with_columns(pl.lit(value, dtype=pl.String).alias("contract_symbol")))
        for value in (None, "", "X")
    }
    assert digest not in digests | contracts
    assert len(digests) == 2
    assert len(contracts) == 3
    assert content_digest(base.head(2)) != digest


# Merge and covers -------------------------------------------------------------------------------


def test_merge_month() -> None:
    a = frame([bar(utc(2026, 9, 1, 0, 0), 1.0), bar(utc(2026, 9, 1, 0, 1), 2.0)])
    live = frame([bar(utc(2026, 9, 1, 0, 1), 20.0), bar(utc(2026, 9, 1, 0, 2), 30.0)])
    merged = merge_month(a, live)
    assert merged["o"].to_list() == [1.0, 20.0, 30.0]
    assert merge_month(None, live).equals(conform(live))
    assert merge_month(empty_candles(), live).equals(conform(live))


def test_covers() -> None:
    archive = sample()
    assert covers(archive, archive.head(2))
    assert covers(archive, empty_candles())
    assert not covers(archive.head(2), archive)  # missing row
    one_ulp = archive.with_columns(
        pl.when(pl.col("ts_open") == utc(2026, 9, 1, 0, 0))
        .then(math.nextafter(100.0, 200.0))
        .otherwise(pl.col("o"))
        .alias("o")
    )
    assert not covers(archive, one_ulp)
    nulled = archive.with_columns(pl.lit(None, dtype=pl.String).alias("contract_symbol"))
    assert not covers(archive, nulled)
    assert covers(nulled, nulled)
    assert not covers(archive, archive.with_columns(pl.col("is_spike").not_()))


# Hypothesis ------------------------------------------------------------------------------------

_rows = st.lists(
    st.tuples(
        st.integers(0, 40 * 24 * 60 - 1),
        st.floats(0.001, 1e6, allow_nan=False),
        st.sampled_from([None, "BTCU6", "BTCZ6"]),
        st.booleans(),
    ),
    max_size=30,
)


def _frame_from(rows: list[tuple[int, float, str | None, bool]]) -> pl.DataFrame:
    start = utc(2026, 9, 1)
    return conform(
        frame(
            [
                bar(start + timedelta(minutes=m % (30 * 24 * 60)), p, contract=c, spike=s)
                for m, p, c, s in rows
            ]
        )
    )


@settings(max_examples=50, deadline=None)
@given(rows=_rows)
def test_round_trip_random(rows: list[tuple[int, float, str | None, bool]]) -> None:
    data = _frame_from(rows)
    if data.is_empty():
        return
    back = decode_parquet(encode_parquet(data), SEP)
    assert back.equals(data)
    assert content_digest(back) == content_digest(data)


@settings(max_examples=50, deadline=None)
@given(old=_rows, new=_rows)
def test_merge_properties(
    old: list[tuple[int, float, str | None, bool]], new: list[tuple[int, float, str | None, bool]]
) -> None:
    a, p = _frame_from(old), _frame_from(new)
    merged = merge_month(a, p)
    assert merge_month(merged, p).equals(merged)
    assert covers(merged, p)
    assert merged.height >= p.height
