"""Shared vocabulary: the enums used by the database, engines, API and UI."""

from enum import StrEnum


class Timeframe(StrEnum):
    # 1m is the stored base series; analysis runs on 15m and above.
    M1 = "1m"
    M15 = "15m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"
    W1 = "1w"


class InstrumentKind(StrEnum):
    SPOT = "spot"
    PERP = "perp"
    FUTURE = "future"
    CONTINUOUS = "continuous"


class Direction(StrEnum):
    UP = "up"
    DOWN = "down"


class Side(StrEnum):
    LONG = "long"
    SHORT = "short"


class BreakKind(StrEnum):
    WEEKEND = "weekend"
    DAILY_MAINT = "daily_maint"
    SAT_MAINT = "sat_maint"
    HOLIDAY = "holiday"
    UNSCHEDULED = "unscheduled"


class HolidayVerification(StrEnum):  # session_holiday.verification
    CME = "cme"
    BROKER = "broker"
    LEAN = "lean"
    INFERRED = "inferred"
    PROVISIONAL = "provisional"


class GapKind(StrEnum):
    CME_SESSION = "cme_session"
    MAINTENANCE = "maintenance"
    FVG = "fvg"


class GapTier(StrEnum):
    PRIMARY = "primary"
    MINOR = "minor"


class GapStatus(StrEnum):
    OPEN = "open"
    PARTIAL = "partial"
    FILLED = "filled"


class GapSource(StrEnum):
    COMPUTED = "computed"
    SEED = "seed"


class PivotKind(StrEnum):
    HIGH = "H"
    LOW = "L"


class Sensitivity(StrEnum):
    # A ZigZag reversal threshold per timeframe (spec: Sensitivity levels per timeframe). The
    # definition order is the order of the tuples in `SwingSettings.sensitivity`.
    COARSE = "coarse"
    MEDIUM = "medium"
    FINE = "fine"


class Degree(StrEnum):
    CYCLE = "Cycle"
    PRIMARY = "Primary"
    INTERMEDIATE = "Intermediate"
    MINOR = "Minor"
    MINUTE = "Minute"
    MINUETTE = "Minuette"


class Pattern(StrEnum):
    IMPULSE = "impulse"
    ZIGZAG = "zigzag"
    FLAT = "flat"
    LEADING_DIAGONAL = "leading_diagonal"
    ENDING_DIAGONAL = "ending_diagonal"
    CONTRACTING_TRIANGLE = "contracting_triangle"
    COMBINATION = "combination"


class ScenarioStatus(StrEnum):
    CANDIDATE = "candidate"
    ACTIVE = "active"
    TARGET_HIT = "target_hit"
    INVALIDATED = "invalidated"
    COMPLETED = "completed"
    SUPERSEDED = "superseded"


class ScenarioEventType(StrEnum):
    CREATED = "created"
    RESCORED = "rescored"
    TARGET_HIT = "target_hit"
    INVALIDATED = "invalidated"
    COMPLETED = "completed"
    SUPERSEDED = "superseded"


class InvalidationTrigger(StrEnum):
    TRADE_THROUGH = "trade_through"
    CLOSE_BEYOND = "close_beyond"


class SetupType(StrEnum):
    WAVE_3 = "wave_3"
    WAVE_5 = "wave_5"
    WAVE_C = "wave_c"
    END_OF_CORRECTION = "end_of_correction"
    TRIANGLE_THRUST = "triangle_thrust"


class PlanStatus(StrEnum):
    PROPOSED = "proposed"
    ARMED = "armed"
    TAKEN = "taken"
    DISMISSED = "dismissed"
    EXPIRED = "expired"
    CLOSED = "closed"


class EntryKind(StrEnum):
    LIMIT = "limit"
    STOP = "stop"


class ChatRole(StrEnum):  # copilot_message.role
    USER = "user"
    ASSISTANT = "assistant"


class TurnStatus(StrEnum):  # copilot_message.status: how an assistant turn ended
    ANSWERED = "answered"
    REFUSED = "refused"
    INCOMPLETE = "incomplete"


class BriefLeadStatus(StrEnum):  # brief_section.lead_status
    WRITTEN = "written"
    REJECTED = "rejected"  # failed the check twice
    FAILED = "failed"  # the model did not answer
    SKIPPED = "skipped"  # no key, or no counts to describe


class EventType(StrEnum):
    SCENARIO = "scenario"
    GAP = "gap"
    PLAN = "plan"
    ALERT = "alert"
    HEALTH = "health"
    BACKTEST = "backtest"
    ACCOUNT = "account"  # the member's Bybit account (M9)
    ROAD_MAP = "road_map"  # a member's road map changed or reached something (#105)
    TREND_FILTER = "trend_filter"  # the published size limit changed (#112); shared


class RoadMapStatus(StrEnum):  # road_map.status
    ACTIVE = "active"
    DONE = "done"
    CANCELLED = "cancelled"


class RoadMapDoneBy(StrEnum):  # road_map_stage.done_by
    PRICE = "price"
    MANUAL = "manual"


class BacktestStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ChunkStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class TradeOutcome(StrEnum):
    TARGET = "target"
    STOP = "stop"
    OPEN = "open"
    EXPIRED = "expired"
    MISSED = "missed"
    UNKNOWN = "unknown"  # the data does not say: still waiting at its end, or no bars


class ScenarioEnd(StrEnum):
    INVALIDATED = "invalidated"
    SUPERSEDED = "superseded"
    DROPPED = "dropped"


class FeedState(StrEnum):
    LIVE = "live"
    STALE = "stale"


class DatabentoSchema(StrEnum):
    OHLCV_1M = "ohlcv-1m"
    DEFINITION = "definition"


class DatabentoSType(StrEnum):
    CONTINUOUS = "continuous"
    INSTRUMENT_ID = "instrument_id"


class CostPurpose(StrEnum):
    BACKFILL = "backfill"
    LIVE = "live"
    CHECK = "check"


class CostOutcome(StrEnum):
    ESTIMATED = "estimated"  # a whole-range estimate before a backfill; nothing requested
    REFUSED = "refused"  # over budget; nothing requested
    PENDING = "pending"  # requested, not finished
    FETCHED = "fetched"
    FAILED = "failed"


class Guideline(StrEnum):
    # Spec: Elliott Wave engine > Guideline scores. Keys of a scenario's `score_breakdown` and of
    # `WaveSettings.guideline_weights`. #22 adds fit_with_parent and gap_confluence, #23 the
    # triangle, diagonal and combination ones. Definition order is the order scores are summed
    # and shown.
    W2_RETRACE = "w2_retrace"
    W3_EXTENSION = "w3_extension"
    W4_RETRACE = "w4_retrace"
    W5_LENGTH = "w5_length"
    ALTERNATION = "alternation"
    CHANNEL = "channel"
    MOMENTUM = "momentum"
    VOLUME = "volume"
    ZIGZAG_B_RETRACE = "zigzag_b_retrace"
    ZIGZAG_C_VS_A = "zigzag_c_vs_a"
    FLAT_B_RETRACE = "flat_b_retrace"
    FLAT_C_VS_A = "flat_c_vs_a"
    SUBDIVISION = "subdivision"
    FIT_WITH_PARENT = "fit_with_parent"  # #22
    GAP_CONFLUENCE = "gap_confluence"  # #22
    TRIANGLE_LEGS = "triangle_legs"  # #23
    DIAGONAL_RETRACE = "diagonal_retrace"  # #23
    COMBINATION_LEGS = "combination_legs"  # #23


class AlertType(StrEnum):  # alert.type
    NEW_PLAN = "new_plan"
    PLAN_ENTRY_ZONE = "plan_entry_zone"
    SCENARIO_INVALIDATED = "scenario_invalidated"
    TARGET_REACHED = "target_reached"
    GAP_FILLED = "gap_filled"  # partial or full fill
    NEW_GAP = "new_gap"
    GAP_PROXIMITY = "gap_proximity"
    FEED_STALE = "feed_stale"
    FEED_RECOVERED = "feed_recovered"
    TEST = "test"
    DAILY_BRIEF = "daily_brief"
    ACCOUNT_KEY = "account_key"
    ACCOUNT_KEY_EXPIRY = "account_key_expiry"
    ACCOUNT_SYNC_FAILING = "account_sync_failing"
    ACCOUNT_MARGIN_MODE = "account_margin_mode"
    POSITION_NO_STOP = "position_no_stop"
    POSITION_NEAR_LIQUIDATION = "position_near_liquidation"
    ROAD_MAP_ZONE = "road_map_zone"  # a stage's zone was reached (#105)
    ROAD_MAP_STAGE_DONE = "road_map_stage_done"  # the last one says the whole map is done
    ROAD_MAP_CANCELLED = "road_map_cancelled"
    TREND_FILTER = "trend_filter"  # the trend filter's size limit changed (#112)
    RELEASE_HEADS_UP = "release_heads_up"  # a scheduled US release is near (#113)
    NEWS = "news"  # a headline on a topic the member asked for (#114)
    PRICE_MOVE = "price_move"  # a sudden move of Bitcoin (#140)


class ReleaseEvent(StrEnum):  # release_event.event
    FOMC_STATEMENT = "fomc_statement"
    CPI = "cpi"
    JOBS_REPORT = "jobs_report"


# One per transition and member: the unique index alert_road_map_once_idx.
ROAD_MAP_ALERTS = (
    AlertType.ROAD_MAP_ZONE,
    AlertType.ROAD_MAP_STAGE_DONE,
    AlertType.ROAD_MAP_CANCELLED,
)


class AlertStatus(StrEnum):  # alert.status
    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    SUPPRESSED = "suppressed"
    FAILED = "failed"
    EXPIRED = "expired"


class AlertReason(StrEnum):  # alert.reason
    QUIET_HOURS = "quiet_hours"
    RETRY = "retry"
    DUPLICATE = "duplicate"
    CHAT_BLOCKED = "chat_blocked"
    NOT_LINKED = "not_linked"
    REJECTED = "rejected"
    TOO_MANY_ATTEMPTS = "too_many_attempts"
    FEED_STALE = "feed_stale"
    OUTDATED = "outdated"
    TOO_OLD = "too_old"


class FitStatus(StrEnum):  # calibration_fit.status
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class CalibrationKind(StrEnum):  # calibration.kind
    APPLIED = "applied"
    REVERTED = "reverted"


class CalibrationMethod(StrEnum):  # calibration.method
    REPLAYED = "replayed"  # the curves of the run as replayed
    RESCORED = "rescored"  # of its stored sets, scored again with tuned weights


class CountResolution(StrEnum):  # backtest_scenario.resolution
    """What price decided about a count first, after it was shown: its first target, or breaking
    the count (its hard or superseding level). Followed on after it left the stored set."""

    TARGET = "target"
    BROKEN = "broken"
    UNRESOLVED = "unresolved"  # neither before the replay ended


class CalibrationBasis(StrEnum):
    COUNTS = "counts"  # what became of the counts that were shown
    PLANS = "plans"  # of the plans that closed


class AccountStatus(StrEnum):  # exchange_account.status
    CHECKING = "checking"  # a new key, not checked yet
    OK = "ok"
    FAILING = "failing"  # temporary, not the member's doing; the key is kept
    BLOCKED = "blocked"  # to be changed at Bybit; the key is kept
    STOPPED = "stopped"  # a new key is needed; none is stored


class AccountReason(StrEnum):  # exchange_account.reason
    NOT_READ_ONLY = "not_read_only"
    THIRD_PARTY_KEY = "third_party_key"
    CAN_WITHDRAW = "can_withdraw"
    IP_NOT_BOUND = "ip_not_bound"
    SEALING_KEY_CHANGED = "sealing_key_changed"
    KEY_REJECTED = "key_rejected"
    KEY_EXPIRED = "key_expired"
    IP_MISMATCH = "ip_mismatch"
    MISSING_PERMISSION = "missing_permission"
    NOT_UNIFIED = "not_unified"
    RESTRICTED = "restricted"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    RELAY_DOWN = "relay_down"
    CLOCK = "clock"
    UNEXPECTED_ANSWER = "unexpected_answer"


class MarginMode(StrEnum):  # exchange_account.margin_mode
    ISOLATED = "isolated"
    CROSS = "cross"
    PORTFOLIO = "portfolio"


class FillSide(StrEnum):  # execution.side
    BUY = "buy"
    SELL = "sell"


class FillKind(StrEnum):  # execution.kind
    TRADE = "trade"
    ADL = "adl"
    LIQUIDATION = "liquidation"
    SETTLEMENT = "settlement"
    BLOCK = "block"
    OTHER = "other"


class NewsSource(StrEnum):  # news_source.source, news_headline.source
    COINDESK = "coindesk"
    DEFIANT = "defiant"
    FED = "fed"
    BEA = "bea"
    SEC = "sec"
    CFTC = "cftc"
    COINBASE_STATUS = "coinbase_status"
    TREE = "tree"  # Tree News; not connected yet


class NewsAbout(StrEnum):  # news_headline.about; none: not relevant here
    BITCOIN = "bitcoin"
    ETHER = "ether"
    CRYPTO = "crypto"
    US_MACRO = "us_macro"


class NewsTopic(StrEnum):  # news_headline.topic
    HACK_OUTAGE = "hack_outage"
    ETF = "etf"
    REGULATION = "regulation"
    MACRO = "macro"
    EXCHANGE = "exchange"
    OTHER = "other"


class NewsKind(StrEnum):  # news_headline.kind, `tree` only
    POST = "post"
    ARTICLE = "article"
    NOTICE = "notice"
    GOVERNMENT = "government"
    UNKNOWN = "unknown"


class NewsHeldBack(StrEnum):  # news_headline.held_back, `tree` only: why it is not shown
    ACCOUNT = "account"
    REPLY = "reply"
    REPOST = "repost"
    THREAD = "thread"
    REPEAT = "repeat"
    WORDS = "words"
    OUTLET = "outlet"
    KIND = "kind"


class ContextMetric(StrEnum):  # market_metric.metric
    LONG_SHORT = "long_short"  # accounts long for each account short, BTCUSDT perpetual
    IMPLIED_VOLATILITY = "implied_volatility"  # Deribit's BTC volatility index


class ContextSource(StrEnum):  # market_metric.source
    BINANCE = "binance"
    BYBIT = "bybit"
    DERIBIT = "deribit"


class ContextSourceError(StrEnum):  # release_source.error, market_metric_source.error
    REFUSED = "refused"  # the site does not let this client in
    UNREACHABLE = "unreachable"  # network, timeout, too many requests, server error
    CHANGED = "changed"  # the page moved or cannot be read any more


class MarketCapSource(StrEnum):  # market_cap_sample.source, market_cap_source.source
    COINMARKETCAP = "coinmarketcap"
    COINLORE = "coinlore"


class MarketCapError(StrEnum):  # market_cap_source.error
    REFUSED = "refused"  # the site does not let this client in
    UNREACHABLE = "unreachable"  # network, timeout, too many requests, server error
    CHANGED = "changed"  # the answer cannot be read any more
    ABSURD = "absurd"  # the answer reads, but its numbers cannot be right
