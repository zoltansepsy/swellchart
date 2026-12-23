"""The member's Bybit key: sealed by the API, opened only by the worker (spec: Key and permissions).

The API holds the public half of a libsodium sealed box, so it can seal a key and never read it
back; the worker holds the private half. The sealed text names its member, so a copy in another
member's row does not open.

Nothing here puts a value, a ciphertext or a cause into an error. Python cannot wipe memory: a key
that is "dropped" is only released, and may stay in the process's memory until it is reused.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
from dataclasses import dataclass, field
from typing import NoReturn
from uuid import UUID

from nacl.exceptions import CryptoError
from nacl.public import PrivateKey, PublicKey, SealedBox

from swellchart.account.model import SealedKey

PUBLIC_PREFIX = "swellchart-seal-public:"  # so that the two cannot be swapped unnoticed
PRIVATE_PREFIX = "swellchart-seal-private:"

# A system-generated (HMAC) Bybit key and secret. Also what keeps an opened key safe to put into a
# header: an HTTP library quotes a header value it refuses in its error.
API_KEY_PATTERN = re.compile(r"[A-Za-z0-9]{10,64}")
API_SECRET_PATTERN = re.compile(r"[A-Za-z0-9]{20,128}")


class SealError(Exception):
    """Fixed texts only: never a value, a ciphertext or a cause."""


@dataclass(frozen=True, slots=True)
class SealKeyPair:
    public: str
    private: str = field(repr=False)


def generate_seal_keys() -> SealKeyPair:
    private = PrivateKey.generate()
    return SealKeyPair(
        public=PUBLIC_PREFIX + _encode(bytes(private.public_key)),
        private=PRIVATE_PREFIX + _encode(bytes(private)),
    )


def _encode(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _decode(value: str, prefix: str, what: str) -> bytes:
    raw = b""
    if value.startswith(prefix):
        try:
            raw = base64.b64decode(value.removeprefix(prefix).strip(), validate=True)
        except (binascii.Error, ValueError):
            raw = b""
    if len(raw) != 32:
        raise SealError(f"not a Swellchart {what} sealing key")
    return raw


def _key_id(public: PublicKey) -> str:
    return hashlib.sha256(bytes(public)).hexdigest()[:16]


class KeySealer:
    """The API's half: seals, and cannot open."""

    def __init__(self, public_key: str) -> None:
        self._public = PublicKey(_decode(public_key.strip(), PUBLIC_PREFIX, "public"))
        self.key_id = _key_id(self._public)

    def seal(self, user_id: UUID, api_key: str, api_secret: str) -> SealedKey:
        if not (API_KEY_PATTERN.fullmatch(api_key) and API_SECRET_PATTERN.fullmatch(api_secret)):
            raise SealError("not a Bybit API key and secret")
        text = json.dumps(
            {"v": 1, "user_id": str(user_id), "api_key": api_key, "api_secret": api_secret}
        )
        ciphertext = bytes(SealedBox(self._public).encrypt(text.encode("ascii")))
        return SealedKey(ciphertext, self.key_id)


class KeyOpener:
    """The worker's half."""

    def __init__(self, private_key: str) -> None:
        private = PrivateKey(_decode(private_key.strip(), PRIVATE_PREFIX, "private"))
        self._box = SealedBox(private)
        self.key_id = _key_id(private.public_key)

    def open(self, user_id: UUID, sealed: SealedKey) -> ApiKey:
        if sealed.seal_key_id != self.key_id:
            raise SealError("sealed for another sealing key")
        opened = self._read(sealed.ciphertext)
        if opened is None:
            raise SealError("cannot be opened")
        owner, key, secret = opened
        if owner != str(user_id):
            raise SealError("sealed for another member")
        return ApiKey(key, secret)

    def _read(self, ciphertext: bytes) -> tuple[str, str, str] | None:
        """None for anything wrong: the error is raised by the caller, outside every `except`, so
        that nothing of the opened text hangs on it."""
        try:
            data = json.loads(self._box.decrypt(ciphertext).decode("ascii"))
        except (CryptoError, ValueError, RecursionError):
            return None
        if not isinstance(data, dict) or type(data.get("v")) is not int or data["v"] != 1:
            return None
        owner, key, secret = (data.get(n) for n in ("user_id", "api_key", "api_secret"))
        if not (isinstance(owner, str) and isinstance(key, str) and isinstance(secret, str)):
            return None
        if not (API_KEY_PATTERN.fullmatch(key) and API_SECRET_PATTERN.fullmatch(secret)):
            return None
        return owner, key, secret


class ApiKey:
    """An opened key. Signs, and never shows itself."""

    __slots__ = ("_key", "_secret")

    def __init__(self, key: str, secret: str) -> None:
        self._key = key
        self._secret = secret.encode("ascii")

    def __repr__(self) -> str:
        return "ApiKey(<hidden>)"

    __str__ = __repr__

    def __reduce__(self) -> NoReturn:
        raise TypeError("an ApiKey is never pickled")

    def headers(self, timestamp_ms: int, recv_window_ms: int, query: str) -> dict[str, str]:
        """The headers of one signed GET; `query` is exactly what will be sent."""
        signed = f"{timestamp_ms}{self._key}{recv_window_ms}{query}"
        return {
            "X-BAPI-API-KEY": self._key,
            "X-BAPI-TIMESTAMP": str(timestamp_ms),
            "X-BAPI-RECV-WINDOW": str(recv_window_ms),
            "X-BAPI-SIGN": self._sign(signed),
        }

    def stream_auth(self, expires_ms: int) -> str:
        """The private stream's auth message."""
        signature = self._sign(f"GET/realtime{expires_ms}")
        return json.dumps({"op": "auth", "args": [self._key, expires_ms, signature]})

    def _sign(self, text: str) -> str:
        return hmac.new(self._secret, text.encode("ascii"), hashlib.sha256).hexdigest()
