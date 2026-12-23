"""Why a read from Bybit failed. Apart from `client`, which raises it, so that `parse` can too."""

from __future__ import annotations

from typing import Literal

ErrorKind = Literal[
    "rejected",
    "expired",
    "ip",
    "permission",
    "not_unified",
    "restricted",
    "clock",
    "busy",
    "banned",
    "unavailable",
    "relay",  # the tunnel to the relay is down (`account.relay`)
    "unexpected",
]


class BybitError(Exception):
    """`where` is a path or a field name written in this code, never anything Bybit sent."""

    def __init__(self, kind: ErrorKind, where: str, code: int | None = None) -> None:
        super().__init__(f"{kind} ({where}, code {code})")
        self.kind: ErrorKind = kind
        self.code = code
