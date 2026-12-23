"""The read-only client (M9·1): what it may call, what it signs, and what it never says."""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import timedelta
from typing import Any

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from swellchart.account import client as client_module
from swellchart.account import hosts
from swellchart.account.client import (
    PUBLIC_PATHS,
    SIGNED_PATHS,
    BybitReader,
    CallGate,
    ForbiddenCall,
    ReadOnlyTransport,
    check_allowed,
)
from swellchart.account.errors import BybitError
from swellchart.account.route import DirectRoute
from swellchart.account.seal import ApiKey
from tests.bybit_fakes import KEY, NOW, SECRET, FakeBybit, FakeRoute, Sleeps, error, ok, reader

INFO = "/v5/account/info"
HOST = "bybit.invalid"  # what `no_real_bybit` sets

REFUSED = [
    "/v5/order/create",
    "/v5/order/create-batch",
    "/v5/order/amend",
    "/v5/order/cancel",
    "/v5/order/cancel-all",
    "/v5/position/trading-stop",
    "/v5/position/set-leverage",
    "/v5/position/switch-isolated",
    "/v5/position/set-auto-add-margin",
    "/v5/account/set-margin-mode",
    "/v5/asset/transfer/inter-transfer",
    "/v5/asset/withdraw/create",
    "/v5/user/create-sub-api",
    "/v5/user/update-api",
    "/v5/user/delete-api",
    "/v5/position/../order/create",
    "/v5/position%2Flist",
    "//v5/position/list",
    "/v5/position/list/",
    "/V5/position/list",
    "/v5/Position/list",
    "/v5/market/time",  # public: never signed
    "",
    "@evil.example/v5/position/list",
    ":8443/v5/position/list",
    ".evil.example/v5/position/list",
]


class Recorder:
    """Stands in for `ApiKey.headers`: whether the key was touched."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.queries: list[str] = []
        real = ApiKey.headers

        def headers(key: ApiKey, timestamp: int, window: int, query: str) -> dict[str, str]:
            self.queries.append(query)
            return real(key, timestamp, window, query)

        monkeypatch.setattr(ApiKey, "headers", headers)


def test_the_allowlist_is_these_seven_reads() -> None:
    assert {
        b"/v5/user/query-api",
        b"/v5/account/info",
        b"/v5/account/wallet-balance",
        b"/v5/account/fee-rate",
        b"/v5/position/list",
        b"/v5/order/realtime",
        b"/v5/execution/list",
    } == SIGNED_PATHS
    assert {b"/v5/market/time"} == PUBLIC_PATHS
    assert hosts.Host(rest="api.bybit.com", stream="stream.bybit.com") == hosts.BYBIT


def test_the_client_has_no_other_way_out() -> None:
    bybit = reader(FakeBybit())
    http = bybit._http
    assert http.follow_redirects is False
    assert http.trust_env is False
    assert isinstance(http._transport, ReadOnlyTransport)
    assert http._mounts == {}
    real = BybitReader(ApiKey(KEY, SECRET), CallGate(), clock=lambda: NOW, route=DirectRoute())
    assert real._http._mounts == {}
    assert isinstance(real._http._transport, ReadOnlyTransport)


def test_a_route_that_is_not_up_signs_sends_and_takes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder, fake = Recorder(monkeypatch), FakeBybit()
    route = FakeRoute(fake)
    route.up = False
    waits: list[float] = []
    gate = CallGate(spacing=5, clock=lambda: 0.0, sleep=waits.append)
    bybit = reader(fake, gate=gate, route=route)
    for _ in range(2):
        with pytest.raises(BybitError) as caught:
            bybit.wallet()
        assert caught.value.kind == "relay"
    assert (recorder.queries, fake.requests, waits) == ([], [], [])


@pytest.mark.parametrize("path", REFUSED)
def test_every_other_path_is_refused_before_signing(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder, fake = Recorder(monkeypatch), FakeBybit()
    with pytest.raises(ForbiddenCall):
        reader(fake)._get(path)
    assert recorder.queries == []
    assert fake.requests == []


@settings(max_examples=300, deadline=None)
@given(
    st.lists(
        st.sampled_from(
            ["v5", "order", "create", "position", "list", "account", "info", "..", ".", "%2F", ""]
        )
        | st.text(st.characters(min_codepoint=33, max_codepoint=126), max_size=8),
        max_size=6,
    ).map(lambda parts: "/" + "/".join(parts))
)
def test_no_path_outside_the_list_is_signed(path: str) -> None:
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(client_module, "HOST", hosts.Host(rest=HOST, stream=HOST))
        recorder, fake = Recorder(monkeypatch), FakeBybit()
        bybit = reader(fake)
        try:
            bybit._get(path)
        except (ForbiddenCall, BybitError, httpx.InvalidURL, KeyError):
            pass
        finally:
            bybit.close()
    for request in fake.requests:
        assert request.url.host == HOST
        assert request.url.raw_path.split(b"?")[0] in SIGNED_PATHS
    assert len(recorder.queries) == len(fake.requests)


def request(
    method: str = "GET", url: str = f"https://{HOST}{INFO}", **kwargs: Any
) -> httpx.Request:
    return httpx.Request(method, url, **kwargs)


@pytest.mark.parametrize(
    "refused",
    [
        request("POST"),
        request("PUT"),
        request("DELETE"),
        request("HEAD"),
        request(content=b"x"),
        request(json={}),
        request(url=f"http://{HOST}{INFO}"),
        request(url=f"https://api.bybit.com{INFO}"),  # not the host in use
        request(url=f"https://{HOST}:8443{INFO}"),
        request(url=f"https://user@{HOST}{INFO}"),
        request(headers={"Host": "evil.example"}),
        request(url=f"https://{HOST}/v5/order/create"),
    ],
)
def test_the_transport_refuses_whoever_built_the_request(refused: httpx.Request) -> None:
    fake = FakeBybit()
    with pytest.raises(ForbiddenCall):
        ReadOnlyTransport(httpx.MockTransport(fake)).handle_request(refused)
    assert fake.requests == []


def test_the_allowed_request_passes_and_a_public_one_is_never_signed() -> None:
    check_allowed(request(), SIGNED_PATHS)
    fake = FakeBybit()
    transport = ReadOnlyTransport(httpx.MockTransport(fake))
    signed_public = request(
        url=f"https://{HOST}/v5/market/time", headers={"X-BAPI-API-KEY": "anything"}
    )
    with pytest.raises(ForbiddenCall):
        transport.handle_request(signed_public)
    assert fake.requests == []


def test_the_signature_covers_exactly_what_is_sent() -> None:
    fake = FakeBybit()
    reader(fake)._get(INFO, (("category", "linear"),), "132766%3A2%2C2")
    [sent] = fake.requests
    assert sent.url.query == b"category=linear&cursor=132766%3A2%2C2"  # not encoded again
    timestamp = str(int(NOW.timestamp() * 1000))
    expected = hmac.new(
        SECRET.encode(),
        f"{timestamp}{KEY}10000category=linear&cursor=132766%3A2%2C2".encode(),
        hashlib.sha256,
    ).hexdigest()
    assert sent.headers["X-BAPI-TIMESTAMP"] == timestamp
    assert sent.headers["X-BAPI-RECV-WINDOW"] == "10000"
    assert sent.headers["X-BAPI-SIGN"] == expected
    assert str(sent.url) == f"https://{HOST}{INFO}?category=linear&cursor=132766%3A2%2C2"


def test_a_redirect_is_not_followed() -> None:
    fake = FakeBybit()
    fake.script[INFO] = [httpx.Response(302, headers={"Location": "https://evil.example/"})]
    with pytest.raises(BybitError) as failed:
        reader(fake)._get(INFO)
    assert failed.value.kind == "unexpected"
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    ("code", "kind"),
    [
        (10003, "rejected"),
        (10004, "rejected"),
        (10007, "rejected"),
        (33004, "expired"),
        (-2015, "expired"),
        (10010, "ip"),
        (10005, "permission"),
        (10028, "not_unified"),
        (10008, "restricted"),
        (10009, "restricted"),
        (10024, "restricted"),
        (10027, "restricted"),
        (170213, "unexpected"),
    ],
)
def test_each_code_has_its_kind(code: int, kind: str) -> None:
    fake = FakeBybit()
    fake.script[INFO] = [error(code)]
    with pytest.raises(BybitError) as failed:
        reader(fake)._get(INFO)
    assert (failed.value.kind, failed.value.code) == (kind, code)
    assert str(failed.value) == f"{kind} ({INFO}, code {code})"
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    ("answer", "kind"),
    [
        (error(10006), "busy"),
        (error(10429), "busy"),
        (error(429), "busy"),
        (httpx.Response(429), "busy"),
        (error(10000), "unavailable"),
        (error(10016), "unavailable"),
        (httpx.Response(503, text="maintenance"), "unavailable"),
        (httpx.ConnectError("refused"), "unavailable"),
        (httpx.ReadTimeout("slow"), "unavailable"),
    ],
)
def test_a_passing_problem_is_tried_once_more(
    answer: httpx.Response | Exception, kind: str
) -> None:
    fake, sleeps = FakeBybit(), Sleeps()
    bybit = reader(fake, gate=CallGate(spacing=0, sleep=sleeps))
    fake.script[INFO] = [answer]
    assert bybit._get(INFO)["marginMode"] == "ISOLATED_MARGIN"
    assert len(fake.requests) == 2
    assert [2 <= s <= 4 for s in sleeps] == [True]

    fake.script[INFO] = [answer, answer]
    with pytest.raises(BybitError) as failed:
        bybit._get(INFO)
    assert failed.value.kind == kind
    assert len(fake.requests) == 4


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"retCode": "0", "result": {}}),
        httpx.Response(200, json={"retCode": False, "result": {}}),
        httpx.Response(200, json={"retCode": 0}),
        httpx.Response(200, json={"retCode": 0, "result": []}),
        httpx.Response(404),
        httpx.Response(201, json={"retCode": 0, "result": {}}),
    ],
)
def test_an_odd_answer_is_unexpected(answer: httpx.Response) -> None:
    fake = FakeBybit()
    fake.script[INFO] = [answer]
    with pytest.raises(BybitError) as failed:
        reader(fake)._get(INFO)
    assert failed.value.kind == "unexpected"


@pytest.mark.parametrize(
    "answer",
    [httpx.Response(401), httpx.Response(401, json={"retCode": 10003, "result": {}})],
)
def test_http_401_is_a_refused_key(answer: httpx.Response) -> None:
    fake = FakeBybit()
    fake.script[INFO] = [answer]
    with pytest.raises(BybitError) as failed:
        reader(fake)._get(INFO)
    assert (failed.value.kind, failed.value.code) == ("rejected", None)
    assert len(fake.requests) == 1


@pytest.mark.parametrize("code", [10002, -1])
def test_the_clock_is_corrected_once(code: int) -> None:
    fake = FakeBybit(server_time=NOW + timedelta(seconds=30))
    bybit = reader(fake)
    fake.script[INFO] = [error(code)]
    bybit._get(INFO)
    assert fake.paths == [INFO, "/v5/market/time", INFO]
    assert "X-BAPI-SIGN" not in fake.requests[1].headers
    assert "X-BAPI-API-KEY" not in fake.requests[1].headers
    sent = [int(r.headers["X-BAPI-TIMESTAMP"]) for r in (fake.requests[0], fake.requests[2])]
    assert sent[1] - sent[0] == 30_000

    fake.script[INFO] = [error(code), error(code)]
    with pytest.raises(BybitError) as failed:
        bybit._get(INFO)
    assert failed.value.kind == "clock"


@pytest.mark.parametrize("answer", [httpx.Response(403), error(10018)])
def test_a_ban_pauses_every_account(answer: httpx.Response) -> None:
    now = [1000.0]
    gate = CallGate(spacing=0, clock=lambda: now[0], sleep=Sleeps())
    banned, other = FakeBybit(), FakeBybit()
    banned.script[INFO] = [answer]
    with pytest.raises(BybitError) as failed:
        reader(banned, gate=gate)._get(INFO)
    assert failed.value.kind == "banned"
    assert len(banned.requests) == 1  # no retry
    now[0] += 599
    with pytest.raises(BybitError) as paused:
        reader(other, gate=gate)._get(INFO)
    assert paused.value.kind == "banned"
    assert other.requests == []
    now[0] += 2
    reader(other, gate=gate)._get(INFO)
    assert len(other.requests) == 1


def test_calls_are_spaced() -> None:
    now, sleeps = [0.0], Sleeps()
    gate = CallGate(spacing=0.1, clock=lambda: now[0], sleep=sleeps)
    for _ in range(3):
        gate.wait()
    assert sleeps == pytest.approx([0.1, 0.2])


def test_a_ban_during_the_wait_stops_the_call() -> None:
    gate: CallGate

    def sleep(_: float) -> None:
        gate.pause(600)

    gate = CallGate(spacing=1, clock=lambda: 0.0, sleep=sleep)
    gate.wait()
    with pytest.raises(BybitError):
        gate.wait()


@pytest.mark.parametrize(
    "cursor", ["a b", "a&category=spot", "a#b", "é", "x" * 1025, 5, ["a"]], ids=repr
)
def test_an_odd_cursor_is_refused(cursor: object) -> None:
    fake = FakeBybit()
    fake.script["/v5/position/list"] = [ok({"list": [], "nextPageCursor": cursor})]
    with pytest.raises(BybitError) as failed:
        reader(fake)._rows("/v5/position/list", (), 50)
    assert failed.value.kind == "unexpected"
    assert len(fake.requests) == 1


def test_paging_ends() -> None:
    fake = FakeBybit()
    fake.pages["/v5/position/list"] = {"": [[{"n": n}] for n in range(5)]}
    bybit = reader(fake)
    assert bybit._rows("/v5/position/list", (), 50) == [{"n": n} for n in range(5)]
    assert bybit._rows("/v5/position/list", (), 4) is None
    again = ok({"list": [], "nextPageCursor": "same"})
    fake.script["/v5/position/list"] = [again, again]
    with pytest.raises(BybitError):
        bybit._rows("/v5/position/list", (), 50)


def chain_text(failure: BaseException | None) -> str:
    seen: list[str] = []
    while failure is not None:
        seen += [str(failure), repr(failure), repr(failure.args), repr(vars(failure))]
        failure = failure.__cause__ or failure.__context__
    return " ".join(seen)


@pytest.mark.parametrize(
    "answers",
    [
        [error(10004, f"sign for {KEY} is wrong, origin string {KEY}{SECRET}")],
        [httpx.ConnectError(f"{KEY} {SECRET}")] * 2,
        [RuntimeError(f"Illegal header value {KEY}")] * 2,
        [httpx.Response(500, text=f"{KEY} {SECRET}")] * 2,
        [httpx.Response(200, text=f"{KEY} {SECRET}")],
        [error(10002), error(10002)],
        [error(10006), error(10004, KEY)],
        [httpx.Response(403, text=KEY)],
    ],
)
def test_nothing_secret_is_logged_or_raised(
    answers: list[httpx.Response | Exception], caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeBybit()
    fake.script[INFO] = list(answers)
    with caplog.at_level(logging.DEBUG), pytest.raises(BybitError) as failed:
        reader(fake)._get(INFO)
    signatures = [r.headers.get("X-BAPI-SIGN") for r in fake.requests]
    text = caplog.text + chain_text(failed.value) + " ".join(str(r.args) for r in caplog.records)
    for secret in (KEY, SECRET, *filter(None, signatures)):
        assert secret not in text
    # No error keeps the one it replaced, which may hold the request with its headers.
    assert failed.value.__cause__ is None
    assert failed.value.__context__ is None
    assert all(r.exc_info is None for r in caplog.records)


def test_the_http_libraries_log_no_request() -> None:
    reader(FakeBybit()).close()
    for name in ("httpx", "httpcore"):
        assert logging.getLogger(name).getEffectiveLevel() >= logging.WARNING
