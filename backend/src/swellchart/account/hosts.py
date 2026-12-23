"""Where a member's key may go. Code, not settings: nobody can redirect one by changing a
variable. Bybit's other sites (the EU's among them) have other hosts and are not supported."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Host:
    rest: str
    stream: str


BYBIT = Host(rest="api.bybit.com", stream="stream.bybit.com")
