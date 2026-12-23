"""Object storage for the 1m archive (spec: Stack; Data layer › Storage).

`SupabaseStorage` talks to Supabase Storage's REST API with the service-role key, from the server
side only (the browser never reaches this bucket). `DirectoryStorage` keeps the same objects as
local files, for tests and tools.
"""

from __future__ import annotations

import os
import re
import time
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from swellchart.data.archive import ARCHIVE_BUCKET
from swellchart.env import Env

PARQUET_CONTENT_TYPE = "application/vnd.apache.parquet"
_SEGMENT = re.compile(r"[A-Za-z0-9._@-]+")
_RETRY_STATUS = {429, 500, 502, 503, 504}
_FILE_SIZE_LIMIT = 52428800


class StorageError(Exception):
    """Storage is unreachable, misconfigured or refused a request."""


class ObjectNotFound(StorageError):  # noqa: N818
    pass


class ObjectExists(StorageError):  # noqa: N818
    pass


def check_path(path: str) -> str:
    """Segments of [A-Za-z0-9._@-] joined by "/": no "..", no leading "/", no empty segment."""
    segments = path.split("/")
    if not path or any(s in ("", ".", "..") or not _SEGMENT.fullmatch(s) for s in segments):
        raise ValueError(f"not a valid object path: {path!r}")
    return path


class ObjectStorage(Protocol):
    def check_bucket(self) -> None:
        """Ready to use and private; raises StorageError otherwise."""
        ...

    def put(self, path: str, data: bytes, *, content_type: str) -> None:
        """Never overwrites: ObjectExists when the path is taken."""
        ...

    def get(self, path: str) -> bytes:
        """ObjectNotFound when there is no such object."""
        ...

    def delete(self, paths: Sequence[str]) -> None:
        """Missing paths are ignored."""
        ...


class SupabaseStorage:
    def __init__(
        self,
        url: str,
        key: str,
        bucket: str = ARCHIVE_BUCKET,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 60.0,
        attempts: int = 3,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._bucket = bucket
        self._attempts = attempts
        self._sleep = sleep
        self._client = httpx.Client(
            base_url=f"{url.rstrip('/')}/storage/v1",
            headers={"apikey": key, "Authorization": f"Bearer {key}"},
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    # Requests ---------------------------------------------------------------------------------

    def _object_url(self, path: str) -> str:
        return f"/object/{self._bucket}/{quote(check_path(path), safe='/')}"

    def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """One request, retried on network errors, 429 and 5xx. Errors never carry the URL."""
        for attempt in range(1, self._attempts + 1):
            last = attempt == self._attempts
            try:
                response = self._client.request(method, url, **kwargs)
            except httpx.TransportError as exc:
                if last:
                    raise StorageError(f"storage unreachable: {type(exc).__name__}") from None
            else:
                if response.status_code not in _RETRY_STATUS or last:
                    return response
            self._sleep(float(2 ** (attempt - 1)))
        raise AssertionError("unreachable")  # pragma: no cover

    @staticmethod
    def _status(response: httpx.Response) -> int:
        """Older storage-api versions answer 404 and 409 as 400 with a JSON statusCode."""
        status = response.status_code
        if status == 400:
            try:
                return int(response.json()["statusCode"])
            except (ValueError, KeyError, TypeError):
                return status
        return status

    def _raise_for(self, response: httpx.Response, what: str) -> None:
        status = self._status(response)
        if status == 404:
            raise ObjectNotFound(f"{what}: not found")
        if status == 409:
            raise ObjectExists(f"{what}: already exists")
        if response.status_code >= 400:
            raise StorageError(f"{what}: storage answered HTTP {response.status_code}")

    # ObjectStorage ----------------------------------------------------------------------------

    def check_bucket(self) -> None:
        response = self._send("GET", f"/bucket/{self._bucket}")
        if self._status(response) == 404:
            created = self._send(
                "POST",
                "/bucket",
                json={
                    "id": self._bucket,
                    "name": self._bucket,
                    "public": False,
                    "file_size_limit": _FILE_SIZE_LIMIT,
                },
            )
            if created.status_code >= 400 and "Duplicate" not in created.text:
                self._raise_for(created, f"creating bucket {self._bucket}")
            response = self._send("GET", f"/bucket/{self._bucket}")
        self._raise_for(response, f"reading bucket {self._bucket}")
        if response.json().get("public") is True:
            raise StorageError(f"bucket {self._bucket} is public: make it private before archiving")

    def put(self, path: str, data: bytes, *, content_type: str) -> None:
        response = self._send(
            "POST",
            self._object_url(path),
            content=data,
            headers={"Content-Type": content_type, "x-upsert": "false"},
        )
        self._raise_for(response, "uploading an object")

    def get(self, path: str) -> bytes:
        response = self._send("GET", self._object_url(path))
        self._raise_for(response, "downloading an object")
        return response.content

    def delete(self, paths: Sequence[str]) -> None:
        for path in paths:
            check_path(path)
        if not paths:
            return
        response = self._send("DELETE", f"/object/{self._bucket}", json={"prefixes": list(paths)})
        if response.status_code >= 400 and self._status(response) != 404:
            raise StorageError(f"deleting objects: storage answered HTTP {response.status_code}")


def supabase_storage_from_env(env: Env, bucket: str = ARCHIVE_BUCKET) -> SupabaseStorage:
    if not env.supabase_url or env.supabase_service_role_key is None:
        raise StorageError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set")
    key = env.supabase_service_role_key.get_secret_value()
    return SupabaseStorage(env.supabase_url, key, bucket)


class DirectoryStorage:
    """Objects as files under `root`, with the same rules as the real thing."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def check_bucket(self) -> None:
        self._root.mkdir(parents=True, exist_ok=True)

    def _file(self, path: str) -> Path:
        return self._root / check_path(path)

    def put(self, path: str, data: bytes, *, content_type: str) -> None:
        target = self._file(path)
        if target.exists():
            raise ObjectExists(f"{path}: already exists")
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(f"{target.name}.tmp-{uuid.uuid4().hex}")
        temp.write_bytes(data)
        os.replace(temp, target)

    def get(self, path: str) -> bytes:
        try:
            return self._file(path).read_bytes()
        except FileNotFoundError:
            raise ObjectNotFound(f"{path}: not found") from None

    def delete(self, paths: Sequence[str]) -> None:
        for path in paths:
            self._file(path).unlink(missing_ok=True)
