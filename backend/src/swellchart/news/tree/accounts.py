"""The accounts on X whose posts are shown, when a word of `news/topics.py` matches. Code, not
settings: a change is a release. Each has a role and a reason anyone can check.

Left out on purpose: accounts that mostly report large transfers, famous people whose posts are
mostly about other things, and accounts of outlets whose terms do not allow this use. Handles
change: `news tree-check` lists the accounts that are really seen, and the worker notes a listed
account without a post for 30 days."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    OFFICIAL = "official body"
    DESK = "headline desk"
    EXCHANGE = "exchange"
    SECURITY = "security researcher"
    REPORTER = "crypto reporter"


# On a post of these, a hack with a sum or a word of crypto's machinery counts as crypto news, as on
# a crypto news site.
CRYPTO_ROLES = frozenset({Role.SECURITY, Role.REPORTER})


@dataclass(frozen=True, slots=True)
class Account:
    handle: str  # as in the link to a post; compared without case
    role: Role
    why: str
    own: str = ""  # a pattern for its own name, left out before the word lists are asked


_O, _D, _E, _S, _R = Role.OFFICIAL, Role.DESK, Role.EXCHANGE, Role.SECURITY, Role.REPORTER

ACCOUNTS: tuple[Account, ...] = (
    Account("SECGov", _O, "The US securities regulator's own account", "SEC"),
    Account("SECPaulSAtkins", _O, "The SEC chairman's official account", "SEC"),
    Account("CFTC", _O, "The US derivatives regulator's own account", "CFTC"),
    Account(
        "federalreserve",
        _O,
        "The Federal Reserve Board's own account",
        "Federal Reserve(?: Board)?",
    ),
    Account("USTreasury", _O, "The US Treasury's own account"),
    Account("WhiteHouse", _O, "The White House's own account"),
    Account("DeItaone", _D, "Widely followed relay of market headlines"),
    Account("FirstSquawk", _D, "Market headline desk"),
    Account("financialjuice", _D, "Market headline desk"),
    Account("LiveSquawk", _D, "Market headline desk"),
    Account("tier10k", _D, "Fast relay of crypto headlines"),
    Account("WatcherGuru", _D, "Widely followed relay of crypto headlines"),
    Account("binance", _E, "Binance's own account", "(?i:binance)"),
    Account("coinbase", _E, "Coinbase's own account", "(?i:coinbase(?: assets)?)"),
    Account(
        "CoinbaseAssets", _E, "Coinbase's account for listing news", "(?i:coinbase(?: assets)?)"
    ),
    Account("krakenfx", _E, "Kraken's own account", "(?i:kraken)"),
    Account("Bybit_Official", _E, "Bybit's own account", "(?i:bybit)"),
    Account("okx", _E, "OKX's own account", "(?i:okx)"),
    Account("DeribitExchange", _E, "Deribit's own account", "(?i:deribit)"),
    Account("zachxbt", _S, "Independent investigator of thefts and frauds"),
    Account("PeckShieldAlert", _S, "A security firm's alerts on hacks"),
    Account("CertiKAlert", _S, "A security firm's alerts on hacks"),
    Account("SlowMist_Team", _S, "A blockchain security firm"),
    Account("CyversAlerts", _S, "A security firm's alerts on hacks"),
    Account(
        "WuBlockchain", _R, "Crypto news, often first on news from Asia", "(?i:wu ?blockchain)"
    ),
    Account("EleanorTerrett", _R, "Reporter on US crypto law and regulation"),
    Account("EricBalchunas", _R, "Bloomberg's analyst of exchange-traded funds"),
    Account("JSeyff", _R, "Bloomberg's analyst of exchange-traded funds"),
    Account("NickTimiraos", _R, "The Wall Street Journal's reporter on the Federal Reserve"),
)

_BY_HANDLE = {a.handle.lower(): a for a in ACCOUNTS}


def account_of(handle: str | None) -> Account | None:
    return None if handle is None else _BY_HANDLE.get(handle.lower())
