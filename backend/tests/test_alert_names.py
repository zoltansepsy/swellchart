import pytest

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
