"""Sealing members' Bybit keys (M9·1). The keys here are obviously fake."""

from __future__ import annotations

import base64
import copy
import json
import pickle
from uuid import UUID

import pytest
from nacl.public import PublicKey, SealedBox

from swellchart.account.model import SealedKey
from swellchart.account.seal import (
    PRIVATE_PREFIX,
    PUBLIC_PREFIX,
    ApiKey,
    KeyOpener,
    KeySealer,
    SealError,
    generate_seal_keys,
)

USER = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
OTHER = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
KEY = "TESTKEY0000000001"
SECRET = "TESTSECRET000000000000000000000001"

PAIR = generate_seal_keys()


def chain_text(error: BaseException | None) -> str:
    """Everything an error and its causes would print."""
    seen: list[str] = []
    while error is not None:
        seen += [str(error), repr(error), repr(error.args)]
        error = error.__cause__ or error.__context__
    return " ".join(seen)


def assert_clean(error: SealError) -> None:
    assert error.__cause__ is None
    assert error.__context__ is None
    text = chain_text(error)
    assert KEY not in text
    assert SECRET not in text


def raw_sealed(payload: bytes) -> SealedKey:
    """What someone with the public key could put in a row."""
    public = PublicKey(base64.b64decode(PAIR.public.removeprefix(PUBLIC_PREFIX)))
    return SealedKey(bytes(SealedBox(public).encrypt(payload)), KeySealer(PAIR.public).key_id)


def test_round_trip() -> None:
    sealed = KeySealer(PAIR.public).seal(USER, KEY, SECRET)
    assert KEY.encode() not in sealed.ciphertext
    assert SECRET.encode() not in sealed.ciphertext
    opened = KeyOpener(PAIR.private).open(USER, sealed)
    assert opened.headers(1, 10_000, "")["X-BAPI-API-KEY"] == KEY


def test_only_the_private_key_of_the_pair_opens_it() -> None:
    sealed = KeySealer(PAIR.public).seal(USER, KEY, SECRET)
    other = KeyOpener(generate_seal_keys().private)
    with pytest.raises(SealError) as wrong:
        other.open(USER, sealed)
    assert_clean(wrong.value)
    # Even when the row claims to be for that key.
    with pytest.raises(SealError) as claimed:
        other.open(USER, SealedKey(sealed.ciphertext, other.key_id))
    assert_clean(claimed.value)


def test_another_member_cannot_use_a_copied_row() -> None:
    sealed = KeySealer(PAIR.public).seal(USER, KEY, SECRET)
    with pytest.raises(SealError) as refused:
        KeyOpener(PAIR.private).open(OTHER, sealed)
    assert_clean(refused.value)


def test_an_altered_byte_does_not_open() -> None:
    sealed = KeySealer(PAIR.public).seal(USER, KEY, SECRET)
    opener = KeyOpener(PAIR.private)
    for index in (0, len(sealed.ciphertext) // 2, -1):
        broken = bytearray(sealed.ciphertext)
        broken[index] ^= 1
        with pytest.raises(SealError) as refused:
            opener.open(USER, SealedKey(bytes(broken), sealed.seal_key_id))
        assert_clean(refused.value)


@pytest.mark.parametrize("ciphertext", [b"", b"x", b"x" * 47, b"x" * 100])
def test_noise_does_not_open(ciphertext: bytes) -> None:
    opener = KeyOpener(PAIR.private)
    with pytest.raises(SealError) as refused:
        opener.open(USER, SealedKey(ciphertext, opener.key_id))
    assert_clean(refused.value)


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        b"[]",
        b"\xff\xfe",
        json.dumps({"v": 2, "user_id": str(USER), "api_key": KEY, "api_secret": SECRET}).encode(),
        json.dumps(
            {"v": True, "user_id": str(USER), "api_key": KEY, "api_secret": SECRET}
        ).encode(),
        json.dumps({"v": 1, "user_id": str(USER), "api_key": KEY}).encode(),
        json.dumps({"v": 1, "user_id": str(USER), "api_key": 5, "api_secret": SECRET}).encode(),
        # A header an HTTP library would refuse, quoting it.
        json.dumps(
            {"v": 1, "user_id": str(USER), "api_key": KEY + "\n", "api_secret": SECRET}
        ).encode(),
    ],
)
def test_a_wrong_content_is_refused(payload: bytes) -> None:
    with pytest.raises(SealError) as refused:
        KeyOpener(PAIR.private).open(USER, raw_sealed(payload))
    assert_clean(refused.value)


def test_the_two_halves_cannot_be_swapped() -> None:
    with pytest.raises(SealError) as sealer:
        KeySealer(PAIR.private)
    with pytest.raises(SealError) as opener:
        KeyOpener(PAIR.public)
    for refused in (sealer, opener):
        assert_clean(refused.value)
        assert PAIR.private.removeprefix(PRIVATE_PREFIX) not in chain_text(refused.value)


@pytest.mark.parametrize(
    "value", ["", PUBLIC_PREFIX, PUBLIC_PREFIX + "%%%", PUBLIC_PREFIX + "YWJj"]
)
def test_a_malformed_sealing_key_is_refused_without_its_value(value: str) -> None:
    with pytest.raises(SealError) as refused:
        KeySealer(value)
    assert_clean(refused.value)
    assert str(refused.value) == "not a Swellchart public sealing key"


@pytest.mark.parametrize(
    ("key", "secret"),
    [("short", SECRET), (KEY, "short"), (KEY + " ", SECRET), (KEY, SECRET + "\n"), ("é" * 20, KEY)],
)
def test_only_a_well_formed_key_is_sealed(key: str, secret: str) -> None:
    with pytest.raises(SealError) as refused:
        KeySealer(PAIR.public).seal(USER, key, secret)
    assert str(refused.value) == "not a Bybit API key and secret"
    assert refused.value.__context__ is None


def test_an_opened_key_never_shows_itself() -> None:
    api_key = ApiKey(KEY, SECRET)
    sealed = KeySealer(PAIR.public).seal(USER, KEY, SECRET)
    for text in (repr(api_key), str(api_key), f"{api_key}", f"{api_key!r}", repr(sealed)):
        assert KEY not in text
        assert SECRET not in text
    assert str(sealed.ciphertext) not in repr(sealed)
    with pytest.raises(TypeError):
        vars(api_key)
    for copier in (pickle.dumps, copy.copy, copy.deepcopy):
        with pytest.raises(TypeError) as refused:
            copier(api_key)
        assert SECRET not in chain_text(refused.value)
    assert PAIR.private not in repr(PAIR)
