import re
from pathlib import Path

import pytest

from swellchart.alerts import messages
from swellchart.alerts.messages import instrument_name
from swellchart.data.frame import Instrument
from swellchart.domain import InstrumentKind

SPOT, PERP, FUT = InstrumentKind.SPOT, InstrumentKind.PERP, InstrumentKind.CONTINUOUS


@pytest.mark.parametrize(
    ("symbol", "venue", "kind", "name"),
    [
        ("ETHUSDT", "binance", SPOT, "Ether, spot (Binance)"),
        ("ETHUSDT", "bybit", PERP, "Ether, perpetual (Bybit)"),
        ("ETH", "cme", FUT, "Ether futures (CME)"),
        ("ES", "cme", FUT, "S&P 500 futures"),
        ("BTCUSDT", "bybit", PERP, "BTCUSDT · Bybit perp"),
        ("BTC", "cme", FUT, "BTC · CME continuous"),
    ],
)
def test_a_market_is_named_as_in_the_web_app(
    symbol: str, venue: str, kind: InstrumentKind, name: str
) -> None:
    market = Instrument(1, f"{symbol}@{venue}", symbol, venue, kind, 0.01, 1.0, None, True)
    assert instrument_name(market) == name


def test_the_plain_names_are_the_web_apps() -> None:
    source = Path(__file__).parents[2] / "web/src/features/instruments/instruments.ts"
    listed = re.search(r"PLAIN_NAMES[^{]*\{(.*?)\n\}", source.read_text(), re.S)
    assert listed is not None
    web = dict(re.findall(r"(\w+): '([^']+)'", listed.group(1)))
    # Bitcoin goes by its symbol.
    assert {k: v for k, v in web.items() if v != "Bitcoin"} == messages._PLAIN_NAMES


def test_a_stored_gap_summary_is_shown_with_the_markets_name() -> None:
    key = "ETHUSDT@bybit-perp"
    market = Instrument(1, key, "ETHUSDT", "bybit", PERP, 0.01, 1.0, None, True)
    text = messages.gap_event(market, "Gap opened", f"{key}: gap up at 1,000")
    assert text.body.endswith("\nEther, perpetual (Bybit): gap up at 1,000")
