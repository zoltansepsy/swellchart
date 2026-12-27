"""Alert texts: Telegram HTML (only <b> and <a>, everything dynamic escaped), plain-text
summaries, links to the screens and the joining of several alerts into one message."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from html import escape
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from swellchart.alerts.model import (
    FEED_STALE_GRACE,
    LATE_AFTER,
    TELEGRAM_TEXT_LIMIT,
    ClaimedAlert,
)
from swellchart.alerts.sources import PlanBrief, ScenarioBrief
from swellchart.data.frame import Instrument
from swellchart.data.health import delay_text
from swellchart.domain import (
    AccountReason,
    AccountStatus,
    AlertType,
    Direction,
    InstrumentKind,
    MarginMode,
    Pattern,
    PlanStatus,
    SetupType,
    Side,
)
from swellchart.trend.model import VOTES
from swellchart.trend.text import percent

_VENUES = {"binance": "Binance", "bybit": "Bybit", "bitstamp": "Bitstamp", "cme": "CME"}

SETUP_LABELS = {
    SetupType.WAVE_3: "Wave 3 after wave 2",
    SetupType.WAVE_5: "Wave 5 after wave 4",
    SetupType.WAVE_C: "Wave C after wave B",
    SetupType.END_OF_CORRECTION: "End of a correction",
    SetupType.TRIANGLE_THRUST: "Thrust out of a triangle",
}


@dataclass(frozen=True, slots=True)
class Text:
    summary: str  # plain text, the message's title
    body: str  # HTML, without the link


# The markets that go by a plain name: their symbols do not tell them apart (ether spot and
# perpetual share one). Bitcoin goes by its symbol. Mirrors web `features/instruments`.
_PLAIN_NAMES = {
    "MBT": "Micro Bitcoin",
    "ETH": "Ether",
    "ETHUSD": "Ether",
    "ETHUSDT": "Ether",
    "MET": "Micro Ether",
    "ES": "S&P 500",
    "NQ": "Nasdaq",
    "GC": "Gold",
    "CL": "Oil",
}


def instrument_name(i: Instrument) -> str:
    """ "BTCUSDT · Bybit perp", "Ether, perpetual (Bybit)", as the web app shows it."""
    venue = _VENUES.get(i.venue, i.venue[:1].upper() + i.venue[1:])
    name = _PLAIN_NAMES.get(i.symbol)
    if name is None:
        return f"{i.symbol} · {venue} {i.kind.value}"
    if i.venue == "cme":
        return f"{name} futures (CME)" if name.endswith("Ether") else f"{name} futures"
    kind = "perpetual" if i.kind is InstrumentKind.PERP else i.kind.value
    return f"{name}, {kind} ({venue})"


def format_price(x: float, tick: float) -> str:
    """Thousands separators and as many decimals as the tick size has (0.1 -> 1, 5 -> 0)."""
    exponent = Decimal(str(tick)).normalize().as_tuple().exponent
    decimals = max(0, -exponent) if isinstance(exponent, int) else 2
    return f"{x:,.{decimals}f}"


def price_text(price: float, tick: float) -> str:
    """As many decimals as the tick has, without trailing zeros: 31,000 and 126,199.63."""
    text = format_price(price, tick)
    return text.rstrip("0").rstrip(".") if "." in text else text


def zone_text(low: float | None, high: float | None, tick: float) -> str:
    """A road map's zone; one end may be open."""
    if low is not None and high is not None:
        return f"{price_text(low, tick)}–{price_text(high, tick)}"
    if low is not None:
        return f"above {price_text(low, tick)}"
    assert high is not None  # noqa: S101 - a zone has its near edge
    return f"below {price_text(high, tick)}"


def stage_heading(direction: str, low: float | None, high: float | None, tick: float) -> str:
    """ "down to 31,000–33,000"; an open-ended zone is "up, above 126,199.63"."""
    joined = ", " if low is None or high is None else " to "
    return f"{direction}{joined}{zone_text(low, high, tick)}"


def local_time(at: datetime, tz: ZoneInfo) -> str:
    return at.astimezone(tz).strftime("%H:%M %Z")


def stamp(at: datetime, tz: ZoneInfo, now: datetime) -> str:
    """When an alert happened: the time, with the date if that was not today for the member."""
    local = at.astimezone(tz)
    if local.date() == now.astimezone(tz).date():
        return local_time(at, tz)
    return f"{local.day} {local:%b} {local_time(at, tz)}"


def with_line(text: Text, line: str) -> Text:
    """The text with one more (escaped) line in its body."""
    return Text(text.summary, f"{text.body}\n{escape(line)}")


def happened(verb: str, at: datetime, found: datetime, tz: ZoneInfo, now: datetime) -> str:
    """ "Filled 02:11 CET." and, when it was found an hour or more later,
    "Filled 02:11 CET, found about 8 h later: the data arrived late."."""
    late = delay_text(found - at)
    when = f"{verb} {stamp(at, tz, now)}"
    return f"{when}, found {late} later: the data arrived late." if late else f"{when}."


def screen_link(web_url: str | None, path: str, **params: str) -> str | None:
    if not web_url:
        return None
    query = f"?{urlencode(params)}" if params else ""
    return f"{web_url.rstrip('/')}{path}{query}"


def with_link(body: str, link: str | None) -> str:
    if link is None:
        return body
    return f'{body}\n<a href="{escape(link, quote=True)}">Open in Swellchart</a>'


def _text(title: str, *lines: str) -> Text:
    body = "\n".join([f"<b>{escape(title)}</b>", *(escape(line) for line in lines if line)])
    return Text(title, body)


def _plan_title(head: str, market: Instrument, p: PlanBrief) -> str:
    side = "Long" if p.side is Side.LONG else "Short"
    return f"{head} · {instrument_name(market)} · {p.timeframe.value} · {side}"


def _levels(market: Instrument, p: PlanBrief) -> list[str]:
    parts = [f"Stop {format_price(p.stop, market.tick_size)}"]
    if p.target is not None:
        parts.append(f"T1 {format_price(p.target, market.tick_size)}")
    return parts


def new_plan(market: Instrument, p: PlanBrief, tz: ZoneInfo, now: datetime) -> Text:
    moves = p.moving and p.status is PlanStatus.PROPOSED
    # The end of the bar the level is for, as a time: the alert can be read hours later.
    until = f" until {stamp(p.until, tz, now)}" if moves and p.until is not None else ""
    levels = [
        f"Entry {format_price(p.entry, market.tick_size)}{until}",
        *_levels(market, p),
        f"R:R {p.rr:.1f}",
        f"Risk ${p.risk_usd:,.0f} ({p.risk_pct:.1%})",
        f"{p.leverage:g}×",
    ]
    return _text(
        _plan_title("New plan", market, p),
        f"{SETUP_LABELS[p.setup_type]} ({p.entry_kind.value}). " + " · ".join(levels),
        "The entry follows the triangle's B–D line, so the level moves with every bar: move the "
        "order at each bar close. Size and stop stay the same."
        if moves
        else "",
        "Entry already reached." if p.armed_on_creation else "",
        "Counter-trend." if p.counter_trend else "",
        p.old_equity or "",
    )


def plan_entry_zone(market: Instrument, p: PlanBrief, tz: ZoneInfo, now: datetime) -> Text:
    at = local_time(p.armed_at or now, tz)
    where = " (the B–D line at that bar)" if p.moving else ""
    return _text(
        _plan_title("Entry reached", market, p),
        f"Entry {format_price(p.entry, market.tick_size)}{where} reached at {at}. "
        + " · ".join(_levels(market, p))
        + ".",
    )


def _pattern(pattern: Pattern, direction: Direction) -> str:
    return f"{pattern.value.replace('_', ' ').capitalize()} {direction.value}"


def scenario_invalidated(
    market: Instrument,
    s: ScenarioBrief,
    *,
    rank: int,
    price: float,
    rule: str,
    top: ScenarioBrief | None,
) -> Text:
    after = (
        f"New top count: {_pattern(top.pattern, top.direction)}, {top.position}, "
        f"relative likelihood {top.relative_confidence:.2f}."
        if top is not None
        else "No count is left on this timeframe."
    )
    return _text(
        f"Count invalidated · {instrument_name(market)} · {s.timeframe.value}",
        f"#{rank} {_pattern(s.pattern, s.direction)} ({s.position}) ended at "
        f"{format_price(price, market.tick_size)}: {rule}.",
        after,
    )


def target_reached(
    market: Instrument,
    s: ScenarioBrief,
    *,
    rank: int,
    zone: int,
    low: float,
    high: float,
    basis: Sequence[str],
) -> Text:
    span = f"{format_price(low, market.tick_size)}–{format_price(high, market.tick_size)}"
    why = f" ({', '.join(basis)})" if basis else ""
    return _text(
        f"Target reached · {instrument_name(market)} · {s.timeframe.value}",
        f"#{rank} {_pattern(s.pattern, s.direction)}: T{zone + 1} {span}{why}.",
    )


def gap_event(market: Instrument, title: str, summary: str) -> Text:
    name = instrument_name(market)
    # A stored summary begins with the market's key, which is for the machine.
    if summary.startswith(f"{market.key}: "):
        summary = f"{name}: {summary.removeprefix(f'{market.key}: ')}"
    return _text(f"{title} · {name}", summary)


def gap_proximity(
    market: Instrument,
    *,
    price: float,
    distance: float,
    kind_label: str,
    formed_at: datetime,
    fill_target: float,
    contract_symbol: str | None,
    at: str | None = None,
    delay: str | None = None,
) -> Text:
    """`delay` ("about 8 h") says the data is late; the price is then given with its time."""
    contract = f", {contract_symbol}" if contract_symbol else ""
    shown = format_price(price, market.tick_size)
    when, verb = (f" at {at}", "was") if delay and at else ("", "is")
    return _text(
        f"Near a CME gap · {market.symbol} · CME {market.kind.value}",
        f"Price {shown}{when} {verb} {distance:.1%} from the open "
        f"{kind_label} gap of {formed_at:%Y-%m-%d} (fill target "
        f"{format_price(fill_target, market.tick_size)}{contract}).",
        f"This data arrives {delay} late." if delay else "",
    )


def feed_stale(
    market: Instrument,
    last_bar_close: datetime | None,
    tz: ZoneInfo,
    now: datetime,
    delay: str | None = None,
) -> Text:
    since = f"No bar since {stamp(last_bar_close, tz, now)}. " if last_bar_close else ""
    normal = f"This data normally arrives {delay} late. " if delay else ""
    return _text(
        f"Feed stale · {instrument_name(market)}",
        f"{since}{normal}Alerts that depend on it are paused.",
    )


def feed_recovered(market: Instrument) -> Text:
    return _text(f"Feed live again · {instrument_name(market)}", "Paused alerts resume.")


# The member's Bybit account ----------------------------------------------------------------------

_DELETED = "Swellchart deleted it and stopped the sync."
_STEPS = "the steps in Settings › Bybit connection"
_NEW_KEY = (
    "Make a new read-only key, bound to the addresses in Settings › Bybit connection, and "
    "connect it."
)
# A key that can move money still works at Bybit: only our copy is gone.
_DANGEROUS = (
    "Swellchart removed its copy and stopped the sync. Delete this key at Bybit now. "
    "Then make a new read-only key, bound to the addresses in Settings › Bybit connection, and "
    "connect it."
)

# What happened and what to do, for each reason.
ACCOUNT_REASONS: dict[AccountReason, str] = {
    AccountReason.NOT_READ_ONLY: f"This key can trade. {_DANGEROUS}",
    AccountReason.THIRD_PARTY_KEY: f"This key belongs to a third-party app. {_DELETED} "
    "Make a new system-generated key, keep “API Transaction” as its use, not "
    "“Connect to Third-Party Applications”, and connect it.",
    AccountReason.CAN_WITHDRAW: f"This key can withdraw funds. {_DANGEROUS}",
    AccountReason.IP_NOT_BOUND: f"This key is not bound to an IP address. {_DELETED} {_NEW_KEY}",
    AccountReason.SEALING_KEY_CHANGED: "The server can no longer open the stored key, so it was "
    "deleted. Connect your key again. If you no longer have the secret, make a new key by "
    f"{_STEPS}.",
    AccountReason.KEY_REJECTED: f"Bybit does not accept this key. {_DELETED} Only accounts at "
    "bybit.com can be connected, not accounts on Bybit’s regional sites. If the key still exists "
    "at Bybit, connect it again. If you no longer have the secret, make a new key by "
    f"{_STEPS}.",
    AccountReason.KEY_EXPIRED: f"This key has expired. {_DELETED} {_NEW_KEY}",
    AccountReason.IP_MISMATCH: "Bybit refused the server's address. Bind every address shown in "
    "Settings to the key at Bybit.",
    AccountReason.MISSING_PERMISSION: "The key may not read something Swellchart needs. At Bybit, "
    "give it read access to orders and positions of the unified trading account. If it has that "
    "already, tell your admin: the worker’s log names what is missing.",
    AccountReason.NOT_UNIFIED: "Only a unified trading account can be synced. Upgrade the "
    "account at Bybit.",
    AccountReason.RESTRICTED: "Bybit restricts this account or key. Check the account at Bybit.",
    AccountReason.RATE_LIMITED: "Bybit is refusing requests because there are too many. "
    "Swellchart keeps trying.",
    AccountReason.UNAVAILABLE: "Bybit cannot be reached. Swellchart keeps trying.",
    AccountReason.RELAY_DOWN: "Swellchart's fixed connection to Bybit is down. Nothing is "
    "wrong with your key. Swellchart keeps trying.",
    AccountReason.CLOCK: "Bybit refuses the server's time. Swellchart keeps trying.",
    AccountReason.UNEXPECTED_ANSWER: "Bybit's answer could not be read. Swellchart keeps trying.",
}

_MARGIN_MODES = {
    MarginMode.ISOLATED: "isolated margin",
    MarginMode.CROSS: "cross margin",
    MarginMode.PORTFOLIO: "portfolio margin",
}


def account_key(status: AccountStatus, reason: AccountReason) -> Text:
    title = "Bybit key refused" if status is AccountStatus.STOPPED else "Bybit sync blocked"
    return _text(title, ACCOUNT_REASONS[reason])


def key_expiry(expires_at: datetime, tz: ZoneInfo, now: datetime) -> Text:
    local = expires_at.astimezone(tz)
    days = max(0, (local.date() - now.astimezone(tz).date()).days)
    left = "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"
    return _text(
        "Bybit key expires soon",
        f"Your key expires {left}, on {local.day} {local:%B}. Renew it at Bybit, or connect a new "
        "one, to keep the sync running.",
    )


def margin_mode(mode: MarginMode) -> Text:
    return _text(
        "Margin mode is not isolated",
        f"Your Bybit account is in {_MARGIN_MODES[mode]}. Plans assume isolated margin.",
    )


def sync_failing(since: datetime, reason: AccountReason, tz: ZoneInfo, now: datetime) -> Text:
    return _text(
        "Bybit sync failing",
        f"No complete sync since {stamp(since, tz, now)}. {ACCOUNT_REASONS[reason]}",
        "Position alerts are paused until it recovers.",
    )


def _side(side: Side) -> str:
    return "long" if side is Side.LONG else "short"


def no_stop(symbol: str, side: Side, *, trailing: bool) -> Text:
    # A trailing stop may be active already: only a fixed one is surely missing.
    stop = "fixed stop" if trailing else "stop"
    return _text(
        f"Position without a {stop} · {symbol}",
        f"Your {_side(side)} {symbol} position has no {stop}.",
        "Its trailing stop may not be active yet." if trailing else "",
    )


def near_liquidation(symbol: str, side: Side, *, mark: str, liq: str, tick: float | None) -> Text:
    def price(raw: str) -> str:
        return raw if tick is None else format_price(float(raw), tick)

    away = abs(Decimal(mark) - Decimal(liq)) / Decimal(liq)
    return _text(
        f"Near liquidation · {symbol}",
        f"Your {_side(side)} {symbol} position: mark price {price(mark)} is {away:.1%} from the "
        f"liquidation price {price(liq)}.",
    )


# Road maps ---------------------------------------------------------------------------------------


def road_map(kind: str, p: Mapping[str, Any], market: Instrument) -> Text:
    """A road map's transition, from its event's payload alone."""
    tick = market.tick_size

    def price(value: object) -> str:
        return price_text(float(str(value)), tick)

    def zone(stage: Mapping[str, Any]) -> str:
        return stage_heading(str(stage["direction"]), stage["low"], stage["high"], tick)

    stage, stages = int(p["stage"]), int(p["stages"])
    where = f"“{p['name']}”, stage {stage} of {stages}"
    at = instrument_name(market)
    if kind == "entered":
        return _text(
            f"Road map: zone reached · {at}",
            f"{where}: {zone(p)}.",
            f"Price reached {price(p['price'])}.",
        )
    if kind in ("stage_done", "completed"):
        turned = f"Price turned back from {price(p['extreme'])} and closed at {price(p['price'])}."
        if kind == "completed":
            return _text(
                f"Road map: all stages done · {at}",
                f"{where} is done, and so is the road map. {turned}",
            )
        following = p["next"]
        return _text(
            f"Road map: stage done · {at}",
            f"{where} is done. {turned}",
            f"Now stage {stage + 1}: {zone(following)}." if following else "",
        )
    way = "above" if float(p["price"]) > float(p["level"]) else "below"
    whose = "your level" if p["own"] else "from the stage before"
    return _text(
        f"Road map cancelled · {at}",
        f"{where}: price went {way} {price(p['level'])} ({whose}), to {price(p['price'])}.",
        "It is not followed until you choose Follow again.",
    )


# Trend filter ------------------------------------------------------------------------------------


def trend_filter(p: Mapping[str, Any]) -> Text:
    """A changed size limit, from its event's payload alone. Risk control: nothing to trade."""
    now, was = percent(float(p["size_limit"])), percent(float(p["previous_limit"]))
    votes = int(p["votes_up"])
    closing = (
        f"Volatility {percent(float(p['volatility']))} a year. "
        "Risk control only: your plans and sizes are unchanged."
    )
    if p["kind"] == "flat":
        title, line = "flat", f"Stand aside on the long side. Size limit 0%, was {was}."
    elif p["kind"] == "up":
        title, line = f"up ({votes} of {VOTES})", f"Size limit for longs {now}, was {was}."
    else:
        title = f"size limit {now}"
        line = f"Was {was}. The trend is up on {votes} of {VOTES} look-backs."
    return _text(f"Trend filter: {title}", line, closing)


def test_message() -> Text:
    return _text("Test alert", "Your chat is linked to Swellchart.")


def render_batch(
    alerts: Sequence[ClaimedAlert], tz: ZoneInfo, now: datetime
) -> list[tuple[str, tuple[int, ...]]]:
    """A user's due alerts as messages (text, alert ids), separated by blank lines and split at
    alert boundaries to fit Telegram's limit. A late alert starts with its creation time."""
    out: list[tuple[str, tuple[int, ...]]] = []
    text = ""
    ids: list[int] = []
    for a in alerts:
        block = a.message
        late_after = LATE_AFTER
        if a.type is AlertType.FEED_STALE:  # it is held back on purpose
            late_after += FEED_STALE_GRACE
        if now - a.created_at > late_after:
            block = f"{stamp(a.created_at, tz, now)}\n{block}"
        if len(block) > TELEGRAM_TEXT_LIMIT:  # cutting HTML would break its tags
            block = escape(a.summary[: TELEGRAM_TEXT_LIMIT // 6])
        joined = f"{text}\n\n{block}" if text else block
        if len(joined) > TELEGRAM_TEXT_LIMIT:
            out.append((text, tuple(ids)))
            joined, ids = block, []
        text = joined
        ids.append(a.id)
    if ids:
        out.append((text, tuple(ids)))
    return out
