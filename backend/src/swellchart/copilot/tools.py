"""The copilot's tools (spec: AI copilot): the API's own route functions, called in-process for
the asking member, so a tool returns exactly what that user's API call would.

All tools are read-only. No schema names a user: personal data comes from `ToolContext.member`
alone.
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Self

from fastapi import HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from swellchart.account.freshness import sync_is_stale
from swellchart.account.risk import risk_of
from swellchart.account.store import AccountReader
from swellchart.api.account import connection_out, figures_out
from swellchart.api.analysis import analysis_summary
from swellchart.api.gaps import StatsCache, gap_stats, list_gaps
from swellchart.api.plans import PlanOut, get_plan, list_plans, member_live, portfolio_out
from swellchart.api.scenarios import get_scenario, list_scenarios
from swellchart.api.sizing import SizingIn, get_funding_rate, get_perp_spec, sizing
from swellchart.calibration.serve import NO_CALIBRATION, Calibrator
from swellchart.contract import NO_LEVEL, has_level
from swellchart.data.health import delay_text
from swellchart.data.perps import PerpFacts
from swellchart.data.store import MarketReader
from swellchart.db import AnalysisSettingsStore, UserSettingsStore
from swellchart.domain import GapKind, GapStatus, InstrumentKind, PlanStatus, Side, Timeframe
from swellchart.gaps.read_store import GapReader
from swellchart.gaps.session_gaps import spot_key_for
from swellchart.planner.store import PlanStore
from swellchart.settings import AnalysisSettings
from swellchart.users import Member
from swellchart.waves.as_of import AsOfReader
from swellchart.waves.nest_store import NestReader
from swellchart.waves.store import ScenarioStore

logger = logging.getLogger(__name__)

MAX_RESULT_CHARS = 100_000
MAX_TURN_RESULT_CHARS = 400_000
CANDLE_READ_LIMIT = 5_000  # the candles endpoint's maximum page
GAP_LIST_LIMIT = 50
PLAN_LIST_LIMIT = 20
SCENARIO_HISTORY = 5
SCENARIO_EVENTS = 20


@dataclass(frozen=True)
class CopilotData:
    """What the tools read. Free of request state, so the worker can build it too."""

    market: MarketReader
    scenarios: ScenarioStore
    nest: NestReader
    gaps: GapReader
    analysis: AnalysisSettingsStore
    users: UserSettingsStore
    plans: PlanStore
    perp_facts: Callable[[], PerpFacts]  # lazy: only compute_sizing reads it
    stats_cache: StatsCache
    now: datetime
    as_of: AsOfReader  # the analysis summary takes one, for replays the copilot does not ask
    account: AccountReader
    calibrator: Calibrator = NO_CALIBRATION


@dataclass(frozen=True)
class ToolContext:
    member: Member  # the asker: the only source of a user id
    data: CopilotData
    settings: AnalysisSettings  # loaded once per turn


@dataclass(frozen=True)
class ToolOutcome:
    content: str  # compact JSON sent as the tool_result content
    is_error: bool
    data: object | None  # the JSON-ready value (None on error), for the number check


# Inputs -------------------------------------------------------------------------------------------


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class InstrumentIn(_In):
    instrument: str = Field(min_length=1, max_length=64)


class ScenarioIdIn(_In):
    id: str = Field(min_length=1, max_length=100)


class ListScenariosIn(InstrumentIn):
    timeframe: Literal["15m", "1h", "4h", "1d", "1w"]


class ListGapsIn(InstrumentIn):
    status: Literal["open", "partial", "filled", "unfilled"] | None = None


class GapStatsIn(InstrumentIn):
    kind: GapKind | None = None


class PlanIdIn(_In):
    id: int = Field(ge=1)


class NoIn(_In):
    pass


class ListPlansIn(_In):
    status: PlanStatus | None = None


class CandleRangeIn(_In):
    start: datetime | None = None
    end: datetime | None = None

    @field_validator("start", "end", mode="before")
    @classmethod
    def _iso(cls, value: object) -> object:
        """A date (midnight UTC) or a date-time; one without a zone is UTC."""
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("must be an ISO 8601 date or date-time")
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise ValueError("start must be before end")
        return self


class CandlesIn(InstrumentIn):
    timeframe: Timeframe
    range: CandleRangeIn | None = None


class SizingToolIn(_In):
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    equity: float | None = Field(default=None, gt=0)
    risk_pct: float | None = Field(default=None, gt=0, le=1)
    leverage_cap: float | None = Field(default=None, ge=1, le=1000)


# Schemas ------------------------------------------------------------------------------------------
# By hand: strict mode wants `additionalProperties: false` everywhere and no numeric bounds.

_STRING = {"type": "string"}
_NUMBER = {"type": "number"}


def _enum(*values: str) -> dict[str, Any]:
    return {"type": "string", "enum": list(values)}


def _object(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


_LATE = " data_delay, when present, says how late this market's data is: tell the user."
_LATE_GAPS = (
    " cme_data_delay, when present, says how late the CME data behind the CME gaps here is: tell "
    "the user."
)
_MOVING = (
    " A triangle thrust plan's entry follows the triangle's B-D line: entry.price is for the bar "
    "opening at entry.line.at, and entry.line.levels also holds the next bar's."
)


_BEYOND = (
    " distance_beyond_invalidation_pct of a gap in gaps_beyond is measured from the "
    "invalidation level, not from the latest price."
)


def _tool(
    name: str, description: str, properties: dict[str, Any], required: list[str]
) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": _object(properties, required),
    }


# Built once and never changed: the tool list is part of the cached prompt prefix.
TOOL_PARAMS: list[dict[str, Any]] = [
    _tool(
        "get_analysis_summary",
        "Every analysed timeframe of one instrument at once: the shown wave counts (the leading "
        "count and its alternatives) with score, relative confidence, invalidation and targets, "
        "how the timeframes nest, conflicts between timeframes, open gaps inside target zones "
        "and the invalidation ladder. Start here for questions about wave counts. instrument is "
        "a key such as BTCUSDT@binance-spot." + _BEYOND + _LATE + _LATE_GAPS,
        {"instrument": _STRING},
        ["instrument"],
    ),
    _tool(
        "get_scenario",
        "One wave count by id (such as btcusdt-binance-spot-1d-000123): its latest snapshot "
        "with waves, invalidation, targets and score breakdown, its last 5 snapshots, its last "
        "20 events and its place in the tree of nested counts." + _BEYOND + _LATE_GAPS,
        {"id": _STRING},
        ["id"],
    ),
    _tool(
        "list_scenarios",
        "The current wave counts of one instrument and timeframe, best first. Rank 1 is the "
        "leading count; the others are alternatives." + _BEYOND + _LATE_GAPS,
        {"instrument": _STRING, "timeframe": _enum("15m", "1h", "4h", "1d", "1w")},
        ["instrument", "timeframe"],
    ),
    _tool(
        "list_gaps",
        "Gaps of one instrument, newest first, at most 50, with zone, fill target, fill state, "
        "age and distance from the latest price. CME session gaps are on the watched CME futures, "
        "such as BTC@cme-continuous and ES@cme-continuous; fair value gaps and maintenance gaps "
        "are on the spot and perpetual instruments. status defaults to unfilled (open or "
        "partially filled)." + _LATE,
        {"instrument": _STRING, "status": _enum("open", "partial", "filled", "unfilled")},
        ["instrument"],
    ),
    _tool(
        "get_gap_stats",
        "How often an instrument's gaps have filled (Kaplan–Meier): fill rates at 24 hours, 7, "
        "30 and 90 days and to date, with sample sizes, split by kind, tier and timeframe, and "
        "the median time to fill." + _LATE,
        {"instrument": _STRING, "kind": _enum(*(k.value for k in GapKind))},
        ["instrument"],
    ),
    _tool(
        "get_trade_plan",
        "One of the asking user's own trade plans by id: entry, stop, targets, sizing, "
        "warnings, its scenario and journal. Other users' plans are never available."
        + _MOVING
        + _LATE_GAPS,
        {"id": {"type": "integer"}},
        ["id"],
    ),
    _tool(
        "list_plans",
        "The asking user's own trade plans, newest first, at most 20, with their portfolio "
        "risk. Optionally filtered by status." + _MOVING + _LATE_GAPS,
        {"status": _enum(*(s.value for s in PlanStatus))},
        [],
    ),
    _tool(
        "get_candles",
        "OHLCV bars of one instrument and timeframe, oldest first, as columns and rows. Long "
        "ranges are merged into rows of several bars (bars_per_row) so at most a few hundred "
        "rows come back. Without range: the latest bars. range.start and range.end are ISO 8601 "
        "UTC dates or date-times; end is exclusive. Bars flagged as bad prints are left out "
        "(spikes_excluded)." + _LATE,
        {
            "instrument": _STRING,
            "timeframe": _enum(*(t.value for t in Timeframe)),
            "range": _object({"start": _STRING, "end": _STRING}, []),
        },
        ["instrument", "timeframe"],
    ),
    _tool(
        "get_account_summary",
        "The asking user's own Bybit account as last synced, read-only: equity (the Bybit figure "
        "and their own), margin mode, fee tier, open positions with what each can lose, and the "
        "portfolio guard. Other users' accounts are never available. When old is true, say how "
        "old the figures are.",
        {},
        [],
    ),
    _tool(
        "compute_sizing",
        "Position size, leverage, liquidation price, fees and risk for a trade on "
        "BTCUSDT@bybit-perp, from the app's sizing service and the asking user's risk settings. "
        "Long when stop is below entry, short when above. equity (USD), risk_pct (a fraction of "
        "equity: 0.01 = 1%) and leverage_cap override the user's settings for this calculation "
        "only. fees_and_slippage_usd holds both fees and the slippage at the stop. Nothing is "
        "saved.",
        {
            "entry": _NUMBER,
            "stop": _NUMBER,
            "equity": _NUMBER,
            "risk_pct": _NUMBER,
            "leverage_cap": _NUMBER,
        },
        ["entry", "stop"],
    ),
]


# Tools --------------------------------------------------------------------------------------------


def _with_delay(ctx: ToolContext, key: str, result: object) -> object:
    """The result with `data_delay` when the instrument's data arrives an hour or more late."""
    market = ctx.data.market
    found = next((i for i in market.instruments() if i.key == key), None)
    feed = None if found is None else market.feed_states().get(found.id)
    late = delay_text(feed.source_delay) if feed else None
    if late is None:
        return result
    if isinstance(result, BaseModel):
        result = result.model_dump(mode="json", exclude_none=True)
    if not isinstance(result, dict):
        return result
    return {"data_delay": f"{late} late: the newest price and fill states are that old", **result}


_CME_GAP_KINDS = frozenset({GapKind.CME_SESSION.value, GapKind.MAINTENANCE.value})
_CME_GAP_NAME = "CME gap fill target"  # `waves.targets.gap_name`, in confluence and warnings


def _names_cme_gap(node: object) -> bool:
    if isinstance(node, str):
        return _CME_GAP_NAME in node
    if isinstance(node, dict):
        return node.get("kind") in _CME_GAP_KINDS or any(map(_names_cme_gap, node.values()))
    return isinstance(node, list | tuple) and any(map(_names_cme_gap, node))


def _instrument_keys(node: object) -> set[str]:
    """Every instrument a result names."""
    if isinstance(node, dict):
        own = {
            v
            for k, v in node.items()
            if k in ("instrument", "analysis_instrument") and isinstance(v, str)
        }
        return own.union(*map(_instrument_keys, node.values()))
    if isinstance(node, list | tuple):
        return set().union(*map(_instrument_keys, node))
    return set()


def _with_cme_delay(ctx: ToolContext, result: object, *keys: str) -> object:
    """The result with `cme_data_delay` when it holds CME gaps whose CME feed is an hour or more
    late. CME gaps reach the results of the spot series and its perpetual (zone gaps, gaps beyond
    an invalidation, confluence and warning names), whose own data is current. For results of the
    analysis, not for gap lists of a spot series: its maintenance gaps are the exchange's own."""
    if isinstance(result, BaseModel):
        result = result.model_dump(mode="json", exclude_none=True)
    if not isinstance(result, dict) or "data_delay" in result or not _names_cme_gap(result):
        return result
    wanted = {*keys, *_instrument_keys(result)}
    market = ctx.data.market
    states = market.feed_states()
    delays = [
        feed.source_delay or timedelta(0)
        for i in market.instruments()
        if i.kind is InstrumentKind.CONTINUOUS
        and (i.key in wanted or spot_key_for(i, ctx.settings) in wanted)
        and (feed := states.get(i.id)) is not None
    ]
    late = delay_text(max(delays, default=timedelta(0)))
    if late is None:
        return result
    note = f"{late} late: price may have reached one of these CME gaps since"
    return {"cme_data_delay": note, **result}


def _summary(ctx: ToolContext, i: InstrumentIn) -> object:
    d = ctx.data
    out = analysis_summary(
        _=ctx.member,
        reader=d.market,
        store=d.scenarios,
        nest=d.nest,
        gap_reader=d.gaps,
        analysis=d.analysis,
        as_of_reader=d.as_of,
        calibrator=d.calibrator,
        instrument=i.instrument,
    )
    return _with_cme_delay(ctx, _with_delay(ctx, i.instrument, out), i.instrument)


def _scenario(ctx: ToolContext, i: ScenarioIdIn) -> object:
    d = ctx.data
    out = get_scenario(
        _=ctx.member,
        store=d.scenarios,
        analysis=d.analysis,
        gaps=d.gaps,
        scenario_id=i.id,
        calibrator=d.calibrator,
        history_limit=SCENARIO_HISTORY,
    )
    out = out.model_copy(update={"events": out.events[-SCENARIO_EVENTS:]})  # oldest first
    return _with_cme_delay(ctx, out)


def _scenarios(ctx: ToolContext, i: ListScenariosIn) -> object:
    d = ctx.data
    out = list_scenarios(
        _=ctx.member,
        reader=d.market,
        store=d.scenarios,
        gaps=d.gaps,
        calibrator=d.calibrator,
        instrument=i.instrument,
        tf=Timeframe(i.timeframe),
    )
    return _with_cme_delay(ctx, out, i.instrument)


# Said instead of an empty result, which would read as "there are no gaps".
NO_GAP_DATA = "no data for this market yet"


def _hidden(ctx: ToolContext, key: str) -> bool:
    return any(x.key == key and not x.watched for x in ctx.data.market.instruments())


def _computed(ctx: ToolContext, key: str) -> bool:
    """Whether any gap fill state has been computed for this market."""
    marks = ctx.data.gaps.watermarks()
    return any(x.key == key and x.id in marks for x in ctx.data.market.instruments())


def _gaps(ctx: ToolContext, i: ListGapsIn) -> object:
    d = ctx.data
    if _hidden(ctx, i.instrument):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_GAP_DATA)
    wanted = (
        [GapStatus.OPEN, GapStatus.PARTIAL]
        if i.status in (None, "unfilled")
        else [GapStatus(i.status)]
    )
    out = list_gaps(
        _=ctx.member,
        reader=d.gaps,
        market=d.market,
        analysis=d.analysis,
        now=d.now,
        instrument=[i.instrument],
        status_=wanted,
        limit=GAP_LIST_LIMIT,
    ).model_dump(mode="json", exclude_none=True)
    if not out["total"] and not _computed(ctx, i.instrument):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_GAP_DATA)
    for gap in out["gaps"]:
        for name in ("age", "time_to_fill"):
            seconds = gap.pop(f"{name}_seconds", None)
            if seconds is not None:
                gap[name] = _duration(seconds)
    return _with_delay(ctx, i.instrument, out)


def _gap_stats(ctx: ToolContext, i: GapStatsIn) -> object:
    d = ctx.data
    if _hidden(ctx, i.instrument):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_GAP_DATA)
    out = gap_stats(
        _=ctx.member,
        reader=d.gaps,
        market=d.market,
        analysis=d.analysis,
        now=d.now,
        cache=d.stats_cache,
        instrument=[i.instrument],
        kind=[i.kind] if i.kind else None,
    ).model_dump(mode="json", exclude_none=True)
    if not out["groups"] and not out["untracked"] and not _computed(ctx, i.instrument):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_GAP_DATA)
    # Nothing here is grouped by size, and the size limits are percentages that would support
    # any made-up "1 in 10".
    del out["size_buckets"]
    # Times in words: a model handed seconds quotes seconds.
    for group in out["groups"]:
        median = group.pop("median_seconds", None)
        if median is not None:
            group["median_time_to_fill"] = _duration(median)
        for rate in group["rates"]:
            seconds = rate.pop("seconds", None)  # a fixed horizon is named by `horizon`
            if rate["horizon"] == "to_date" and seconds is not None:
                rate["longest_followed"] = _duration(seconds)
    return _with_delay(ctx, i.instrument, out)


def _duration(seconds: int) -> str:
    """ "45 minutes", "20 hours" or "16.7 days": one decimal when not whole."""
    if seconds < 90 * 60:
        value, unit = seconds / 60, "minute"
    elif seconds < 48 * 3600:
        value, unit = seconds / 3600, "hour"
    else:
        value, unit = seconds / 86_400, "day"
    text = f"{value:,.1f}".removesuffix(".0")
    return f"{text} {unit}" if text == "1" else f"{text} {unit}s"


def _near_levels(plan: PlanOut) -> PlanOut:
    """A moving entry with only the current and the next bar's level, to keep the result small."""
    line = plan.entry.line
    if line is None:
        return plan
    levels = [x for x in line.levels if x.at >= line.at][:2]
    entry = plan.entry.model_copy(update={"line": line.model_copy(update={"levels": levels})})
    return plan.model_copy(update={"entry": entry})


def _plan(ctx: ToolContext, i: PlanIdIn) -> object:
    d = ctx.data
    out = get_plan(
        member=ctx.member,
        plans=d.plans,
        users=d.users,
        accounts=d.account,
        now=d.now,
        calibrator=d.calibrator,
        plan_id=i.id,
    )
    return _with_cme_delay(ctx, _near_levels(out))


def _plans(ctx: ToolContext, i: ListPlansIn) -> object:
    d = ctx.data
    out = list_plans(
        member=ctx.member,
        plans=d.plans,
        users=d.users,
        accounts=d.account,
        market=d.market,
        now=d.now,
        calibrator=d.calibrator,
        status_=[i.status] if i.status else None,
        limit=PLAN_LIST_LIMIT,
    )
    out = out.model_copy(update={"plans": [_near_levels(p) for p in out.plans]})
    return _with_cme_delay(ctx, out)


def _candles(ctx: ToolContext, i: CandlesIn) -> object:
    market = ctx.data.market
    found = next((x for x in market.instruments() if x.key == i.instrument), None)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown instrument")
    cap = ctx.settings.copilot.max_candles_per_tool_call
    start = i.range.start if i.range else None
    end = i.range.end if i.range else None
    truncated = False
    if start is None and end is None:
        rows = market.read_candles(found.id, i.timeframe, start=None, end=None, limit=cap)
    else:
        rows = market.read_candles(
            found.id, i.timeframe, start=start, end=end, limit=CANDLE_READ_LIMIT + 1
        )
        truncated = rows.height > CANDLE_READ_LIMIT
        rows = rows.head(CANDLE_READ_LIMIT)
    bars = list(rows.reverse().iter_rows(named=True))  # oldest first
    good = [b for b in bars if not b["is_spike"]]
    n = len(good)
    k = max(1, math.ceil(n / cap))
    # Buckets are counted from the newest bar, so only the oldest row may be short.
    buckets = [good[max(0, stop - k) : stop] for stop in range(n, 0, -k)][::-1]
    out: dict[str, Any] = {
        "instrument": found.key,
        "timeframe": i.timeframe.value,
        "bars": n,
        "bars_per_row": k,
        "truncated": truncated,
        "spikes_excluded": len(bars) - n,
        "columns": ["t", "o", "h", "l", "c", "v"],
        "rows": [
            [
                b[0]["ts_open"].astimezone(UTC).isoformat().replace("+00:00", "Z"),
                b[0]["o"],
                max(x["h"] for x in b),
                min(x["l"] for x in b),
                b[-1]["c"],
                sum(x["v"] for x in b),
            ]
            for b in buckets
        ],
    }
    if truncated:
        out["note"] = (
            f"Only the newest {CANDLE_READ_LIMIT} bars of the range were read; use a longer "
            "timeframe for the rest."
        )
    return _with_delay(ctx, found.key, out)


def _sizing(ctx: ToolContext, i: SizingToolIn) -> object:
    if i.entry == i.stop:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "stop must differ from entry")
    body = SizingIn(
        side=Side.LONG if i.stop < i.entry else Side.SHORT,
        entry=i.entry,
        stop=i.stop,
        equity_usd=i.equity,
        risk_per_trade=i.risk_pct,
        max_leverage=i.leverage_cap,
    )
    facts = ctx.data.perp_facts()
    return sizing(
        member=ctx.member,
        body=body,
        store=ctx.data.users,
        accounts=ctx.data.account,
        spec=get_perp_spec(facts),
        live_funding=get_funding_rate(facts),
        now=ctx.data.now,
    )


def _account(ctx: ToolContext, i: NoIn) -> object:
    """What GET /account, GET /positions and the portfolio of GET /plans answer, without the key,
    its checks and label, the worker's addresses, ids and the coin list."""
    d = ctx.data
    user_id = ctx.member.user_id
    live = member_live(d.users, d.account, user_id, d.now)
    figs = figures_out(live)
    if live.connection is None:
        return {
            "connected": False,
            "equity": {
                "in_use": figs.equity_source,
                "in_use_usd": figs.equity_usd,
                "problem": figs.equity_message,
                "manual_usd": figs.manual_equity_usd,
            },
            "note": "No Bybit account is connected.",
        }
    found = connection_out(live.connection, d.now)
    portfolio = portfolio_out(d.plans, user_id, live)
    age = None
    if found.last_sync_at is not None:
        age = _duration(max(0, int((d.now - found.last_sync_at).total_seconds())))
    equity_age = None
    if figs.bybit_equity_read_at is not None:
        equity_age = _duration(max(0, int((d.now - figs.bybit_equity_read_at).total_seconds())))
    positions = []
    for p in live.positions:
        risk = risk_of(p, live)
        positions.append(
            {
                "symbol": p.symbol,
                "side": p.side.value,
                "qty": float(p.qty),
                "entry_price": float(p.entry_price),
                "mark_price": _float(p.mark_price),
                "liquidation_price": _float(p.liq_price),
                "leverage": _float(p.leverage),
                "margin_usd": _float(p.margin),
                "unrealised_pnl_usd": _float(p.unrealised_pnl),
                "stop": _float(p.stop),
                "stop_covers_all": p.stop_qty is not None and p.stop_qty >= p.qty,
                "take_profit": _float(p.take_profit),
                "trailing_stop_distance": _float(p.trailing_stop),
                "auto_add_margin": p.auto_add_margin,
                "risk_usd": risk.usd,
                "risk_basis": risk.basis.value,
            }
        )
    fees = found.fees
    return {
        "connected": True,
        "status": found.status.value,
        "old": sync_is_stale(found.status, found.last_sync_at, d.now) or portfolio.positions_old,
        "last_sync_at": None
        if found.last_sync_at is None
        else found.last_sync_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "last_sync_age": age,
        "equity": {
            "in_use": figs.equity_source,
            "in_use_usd": figs.equity_usd,
            "problem": figs.equity_message,
            "bybit_usd": figs.bybit_equity_usd,
            "manual_usd": figs.manual_equity_usd,
            "bybit_age": equity_age,
        },
        "margin_mode": None if found.margin_mode is None else found.margin_mode.value,
        "fees": {
            "maker_pct": None if fees is None else fees.maker,
            "taker_pct": None if fees is None else fees.taker,
            "in_use_pct": figs.fee_per_side,
        },
        "positions": positions,
        "portfolio": {
            "plans_risk_usd": portfolio.risk_usd,
            "positions_risk_usd": portfolio.positions_risk_usd,
            "total_risk_usd": portfolio.total_risk_usd,
            "total_risk_pct": portfolio.total_risk_pct,
            "limit_pct": portfolio.limit,
            "unlimited": portfolio.unlimited,
            "warning": portfolio.warning,
        },
    }


def _float(value: object) -> float | None:
    return None if value is None else float(str(value))


_TOOLS: dict[str, tuple[type[BaseModel], Callable[[ToolContext, Any], object]]] = {
    "get_analysis_summary": (InstrumentIn, _summary),
    "get_scenario": (ScenarioIdIn, _scenario),
    "list_scenarios": (ListScenariosIn, _scenarios),
    "list_gaps": (ListGapsIn, _gaps),
    "get_gap_stats": (GapStatsIn, _gap_stats),
    "get_trade_plan": (PlanIdIn, _plan),
    "list_plans": (ListPlansIn, _plans),
    "get_candles": (CandlesIn, _candles),
    "get_account_summary": (NoIn, _account),
    "compute_sizing": (SizingToolIn, _sizing),
}


def input_model(name: str) -> type[BaseModel]:
    return _TOOLS[name][0]


def tool_names() -> frozenset[str]:
    """The tools `ToolBox` can run."""
    return frozenset(_TOOLS)


def _round(value: object) -> object:
    """Floats to 10 significant digits: enough for any price, without binary noise."""
    if isinstance(value, float):
        return float(f"{value:.10g}") if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _round(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_round(v) for v in value]
    return value


def _no_level(invalidation: dict[str, Any]) -> dict[str, Any]:
    """An invalidation at or below zero, without the number that is no price."""
    kept = {k: v for k, v in invalidation.items() if k not in ("price", "gaps_beyond")}
    return {**kept, "level": f"{NO_LEVEL}: price cannot break this count"}


def _clear_names(value: object, *, beyond: bool = False) -> object:
    """Names that say what a figure is, where the API's short ones misled the model."""
    if isinstance(value, list | tuple):
        return [_clear_names(v, beyond=beyond) for v in value]
    if not isinstance(value, dict):
        return value
    level = value.get("invalidation")
    # A plan's stop also has an `invalidation`, a pair of prices that are never at or below zero.
    if isinstance(level, dict) and "price" in level and not has_level(level["price"]):
        value = {**value, "invalidation": _no_level(level)}
    names = {"fees_usd": "fees_and_slippage_usd"}
    if beyond:
        names["distance_pct"] = "distance_beyond_invalidation_pct"
    return {
        names.get(k, k): _clear_names(v, beyond=beyond or k == "gaps_beyond")
        for k, v in value.items()
    }


def _jsonable(result: object) -> object:
    if isinstance(result, BaseModel):
        result = result.model_dump(mode="json", exclude_none=True)
    return _round(_clear_names(result))


def _detail(detail: object) -> str:
    """An HTTPException's detail as text: a string, sizing's {code, message}, or field errors."""
    if isinstance(detail, str):
        return detail
    if isinstance(detail, dict):
        return str(detail.get("message", "The request was refused"))
    if isinstance(detail, list):
        return "; ".join(str(e.get("msg", e)) if isinstance(e, dict) else str(e) for e in detail)
    return "The request was refused"


def _error(message: str) -> ToolOutcome:
    return ToolOutcome(json.dumps({"error": message}), True, None)


class ToolBox:
    """One turn's tools: it keeps the turn's result budget."""

    def __init__(self, ctx: ToolContext) -> None:
        self._ctx = ctx
        self._spent = 0

    def run(self, name: str, raw_input: object) -> ToolOutcome:
        if self._spent >= MAX_TURN_RESULT_CHARS:
            return _budget_used()
        entry = _TOOLS.get(name)
        if entry is None:
            return _error("Unknown tool")
        model, call = entry
        try:
            parsed = model.model_validate(raw_input)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}"
                for e in exc.errors(include_url=False, include_input=False)
            )
            return _error(f"Invalid input: {problems}")
        try:
            value = _jsonable(call(self._ctx, parsed))
        except HTTPException as exc:
            return _error(_detail(exc.detail))
        except Exception:
            logger.exception("copilot tool %s failed", name)
            return _error("The tool failed")
        content = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
        if len(content) > MAX_RESULT_CHARS:
            return _error(
                "The result is too large. Narrow the request (a shorter range, a longer "
                "timeframe or a status filter)."
            )
        if self._spent + len(content) > MAX_TURN_RESULT_CHARS:
            self._spent = MAX_TURN_RESULT_CHARS
            return _budget_used()
        self._spent += len(content)
        return ToolOutcome(content, False, value)


def _budget_used() -> ToolOutcome:
    return _error("This turn's tool budget is used up. Answer from the results you have.")
