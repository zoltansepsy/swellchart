"""Storage access: local files, and Supabase Storage's REST API against a mock transport."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from swellchart.data.storage import (
    PARQUET_CONTENT_TYPE,
    DirectoryStorage,
    ObjectExists,
    ObjectNotFound,
    StorageError,
    SupabaseStorage,
    check_path,
    supabase_storage_from_env,
)
from swellchart.env import Env

PATH = "1m/BTCUSDT@binance-spot/2026/2026-09.0123456789abcdef.parquet"
KEY = "service-role-key-123"


# Directory ------------------------------------------------------------------------------------


def test_directory_storage(tmp_path: Path) -> None:
    storage = DirectoryStorage(tmp_path / "bucket")
    storage.check_bucket()
    storage.put(PATH, b"one", content_type=PARQUET_CONTENT_TYPE)
    assert storage.get(PATH) == b"one"
    with pytest.raises(ObjectExists):
        storage.put(PATH, b"two", content_type=PARQUET_CONTENT_TYPE)
    assert storage.get(PATH) == b"one"
    assert not [p for p in (tmp_path / "bucket").rglob("*") if ".tmp-" in p.name]
    with pytest.raises(ObjectNotFound):
        storage.get("1m/missing/2026/2026-09.0123456789abcdef.parquet")
    storage.delete(["1m/missing/2026/2026-09.0123456789abcdef.parquet"])
    storage.delete([PATH])
    with pytest.raises(ObjectNotFound):
        storage.get(PATH)


@pytest.mark.parametrize("bad", ["../x", "/abs", "a//b", "a b", "", "a/./b", "a/..", "x\n"])
def test_check_path_refuses(bad: str) -> None:
    with pytest.raises(ValueError, match="not a valid object path"):
        check_path(bad)


def test_check_path_accepts_archive_paths() -> None:
    assert check_path(PATH) == PATH


# Supabase -------------------------------------------------------------------------------------


class Server:
    """A scripted Storage API: answers are popped per request, every request is recorded."""

    def __init__(self, *answers: httpx.Response | Exception) -> None:
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def storage(server: Server, sleeps: list[float] | None = None) -> SupabaseStorage:
    log = sleeps if sleeps is not None else []
    return SupabaseStorage(
        "http://stor.test/",
        KEY,
        transport=httpx.MockTransport(server),
        sleep=log.append,
    )


def test_put_sends_headers_and_quotes_the_path() -> None:
    server = Server(httpx.Response(200, json={"Key": "ok"}))
    storage(server).put(PATH, b"data", content_type=PARQUET_CONTENT_TYPE)
    (request,) = server.requests
    assert request.method == "POST"
    assert request.url.path == f"/storage/v1/object/candles-archive/{PATH}"
    assert "%40" in str(request.url)  # "@" is quoted on the wire
    assert request.headers["apikey"] == KEY
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.headers["x-upsert"] == "false"
    assert request.headers["content-type"] == PARQUET_CONTENT_TYPE
    assert request.content == b"data"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(409, json={"error": "Duplicate"}),
        httpx.Response(400, json={"statusCode": "409", "error": "Duplicate"}),
    ],
)
def test_conflict_is_object_exists(response: httpx.Response) -> None:
    with pytest.raises(ObjectExists):
        storage(Server(response)).put(PATH, b"x", content_type=PARQUET_CONTENT_TYPE)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, json={"error": "not_found"}),
        httpx.Response(400, json={"statusCode": "404", "error": "not_found"}),
    ],
)
def test_missing_is_object_not_found(response: httpx.Response) -> None:
    with pytest.raises(ObjectNotFound):
        storage(Server(response)).get(PATH)


def test_get_returns_the_bytes() -> None:
    server = Server(httpx.Response(200, content=b"parquet"))
    assert storage(server).get(PATH) == b"parquet"
    assert server.requests[0].method == "GET"


def test_delete_sends_prefixes() -> None:
    server = Server(httpx.Response(200, json=[]))
    storage(server).delete([PATH, "1m/x/2026/2026-01.0123456789abcdef.parquet"])
    (request,) = server.requests
    assert request.method == "DELETE"
    assert request.url.path == "/storage/v1/object/candles-archive"
    assert json.loads(request.content) == {
        "prefixes": [PATH, "1m/x/2026/2026-01.0123456789abcdef.parquet"]
    }


def test_delete_of_nothing_sends_nothing() -> None:
    server = Server()
    storage(server).delete([])
    assert server.requests == []


def test_retries_5xx_and_network_errors_with_backoff() -> None:
    sleeps: list[float] = []
    server = Server(
        httpx.Response(503), httpx.ConnectError("down"), httpx.Response(200, content=b"x")
    )
    assert storage(server, sleeps).get(PATH) == b"x"
    assert sleeps == [1.0, 2.0]
    assert len(server.requests) == 3


def test_gives_up_after_three_attempts() -> None:
    server = Server(httpx.Response(503), httpx.Response(503), httpx.Response(503))
    with pytest.raises(StorageError, match="HTTP 503"):
        storage(server).get(PATH)
    assert len(server.requests) == 3
    server = Server(httpx.ConnectError("a"), httpx.ConnectError("b"), httpx.ConnectError("c"))
    with pytest.raises(StorageError, match="unreachable"):
        storage(server).get(PATH)


def test_forbidden_is_not_retried_and_hides_the_key() -> None:
    server = Server(httpx.Response(403, json={"message": "no"}))
    with pytest.raises(StorageError) as caught:
        storage(server).put(PATH, b"x", content_type=PARQUET_CONTENT_TYPE)
    assert len(server.requests) == 1
    assert "binance" not in str(caught.value)
    assert KEY not in str(caught.value)


def test_check_bucket_refuses_a_public_bucket() -> None:
    server = Server(httpx.Response(200, json={"id": "candles-archive", "public": True}))
    with pytest.raises(StorageError, match="public"):
        storage(server).check_bucket()


def test_check_bucket_accepts_a_private_bucket() -> None:
    server = Server(httpx.Response(200, json={"id": "candles-archive", "public": False}))
    storage(server).check_bucket()
    assert [r.method for r in server.requests] == ["GET"]


@pytest.mark.parametrize(
    "missing",
    [
        httpx.Response(404, json={"error": "Bucket not found"}),
        httpx.Response(400, json={"statusCode": "404", "error": "Bucket not found"}),
    ],
)
def test_check_bucket_creates_a_private_bucket(missing: httpx.Response) -> None:
    server = Server(
        missing,
        httpx.Response(200, json={"name": "candles-archive"}),
        httpx.Response(200, json={"id": "candles-archive", "public": False}),
    )
    storage(server).check_bucket()
    post = server.requests[1]
    assert post.method == "POST"
    assert post.url.path == "/storage/v1/bucket"
    body = json.loads(post.content)
    assert body["public"] is False
    assert body["id"] == "candles-archive"


def test_check_bucket_survives_a_concurrent_create() -> None:
    server = Server(
        httpx.Response(404, json={}),
        httpx.Response(409, json={"error": "Duplicate"}),
        httpx.Response(200, json={"id": "candles-archive", "public": True}),
    )
    with pytest.raises(StorageError, match="public"):
        storage(server).check_bucket()


def test_from_env_needs_url_and_key() -> None:
    blank = Env(
        _env_file=None,
        supabase_url=None,
        supabase_service_role_key=None,
    )
    with pytest.raises(StorageError):
        supabase_storage_from_env(blank)
    only_url = Env(
        _env_file=None,
        supabase_url="http://x.test",
        supabase_service_role_key=None,
    )
    with pytest.raises(StorageError):
        supabase_storage_from_env(only_url)
    full = Env(
        _env_file=None,
        supabase_url="http://x.test",
        supabase_service_role_key=KEY,
    )
    supabase_storage_from_env(full).close()
