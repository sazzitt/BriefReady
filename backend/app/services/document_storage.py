"""Private server-side file storage abstraction with Supabase Storage & local dual-read."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import quote
from uuid import UUID

import httpx
from pydantic import SecretStr

from app.core.config import Settings, settings
from app.core.exceptions import DocumentValidationError, ServiceUnavailableError

logger = logging.getLogger(__name__)

_SAFE_KEY_PATTERN = re.compile(r"^[A-Za-z0-9/_.-]+$")
_SAFE_BUCKET_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,61}[a-z0-9]$")


def validate_storage_key(storage_key: str) -> str:
    """Strictly validate an internal object storage key and reject traversal segments."""
    if (
        not storage_key
        or len(storage_key) > 255
        or storage_key.startswith("/")
        or "\\" in storage_key
        or ".." in storage_key
        or not _SAFE_KEY_PATTERN.fullmatch(storage_key)
    ):
        raise DocumentValidationError(message="Invalid internal document storage key.")
    return storage_key


def _is_supabase_not_found(response: httpx.Response) -> bool:
    """Detect Supabase Storage missing-object responses across HTTP 404 and HTTP 400 JSON."""
    if response.status_code == 404:
        return True
    if response.status_code != 400:
        return False
    try:
        payload = response.json()
    except ValueError:
        return False
    if not isinstance(payload, dict):
        return False
    status_code = str(payload.get("statusCode", "")).strip()
    error = str(payload.get("error", "")).lower()
    message = str(payload.get("message", "")).lower()
    return status_code == "404" or "not_found" in error or "not found" in message


_STORAGE_HTTP_CLIENTS_BY_LOOP: dict[tuple[int, float], httpx.AsyncClient] = {}


def _get_shared_storage_http_client(timeout_seconds: float) -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    key = (id(loop), timeout_seconds)
    client = _STORAGE_HTTP_CLIENTS_BY_LOOP.get(key)
    if client is not None and not client.is_closed:
        return client
    if len(_STORAGE_HTTP_CLIENTS_BY_LOOP) > 8:
        _STORAGE_HTTP_CLIENTS_BY_LOOP.clear()
    client = httpx.AsyncClient(timeout=timeout_seconds)
    _STORAGE_HTTP_CLIENTS_BY_LOOP[key] = client
    return client


class SupabasePrivateStorageBackend:
    """Async private object adapter for Supabase Storage REST API using service-role auth."""

    def __init__(
        self,
        *,
        supabase_url: str,
        service_role_key: SecretStr | str,
        bucket_name: str = "briefready-documents",
        timeout_seconds: float = 20.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        normalized_url = supabase_url.strip().rstrip("/")
        if not normalized_url.startswith(("http://", "https://")):
            raise ValueError("supabase_url must be a valid HTTP(S) URL.")
        normalized_bucket = bucket_name.strip()
        if not _SAFE_BUCKET_PATTERN.fullmatch(normalized_bucket):
            raise ValueError("bucket_name is not a valid Supabase Storage bucket name.")
        secret = (
            service_role_key
            if isinstance(service_role_key, SecretStr)
            else SecretStr(service_role_key.strip())
        )
        if not secret.get_secret_value().strip():
            raise ValueError("service_role_key must be non-empty.")

        self._supabase_url = normalized_url
        self._service_role_key = secret
        self._bucket = normalized_bucket
        self._timeout_seconds = max(1.0, timeout_seconds)
        self._external_client = http_client

    def __repr__(self) -> str:
        return (
            f"SupabasePrivateStorageBackend(supabase_url={self._supabase_url!r}, "
            f"bucket={self._bucket!r}, service_role_key=SecretStr('***'))"
        )

    @property
    def bucket(self) -> str:
        return self._bucket

    def _object_url(self, storage_key: str) -> str:
        safe_key = validate_storage_key(storage_key)
        encoded_bucket = quote(self._bucket, safe="")
        encoded_key = quote(safe_key, safe="/")
        return f"{self._supabase_url}/storage/v1/object/{encoded_bucket}/{encoded_key}"

    def _auth_headers(self) -> dict[str, str]:
        token = self._service_role_key.get_secret_value().strip()
        return {
            "Authorization": f"Bearer {token}",
            "apikey": token,
        }

    async def _request(
        self,
        method: str,
        storage_key: str,
        *,
        content: bytes | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        url = self._object_url(storage_key)
        headers = self._auth_headers()
        if extra_headers:
            headers.update(extra_headers)
        if self._external_client is not None:
            return await self._external_client.request(
                method,
                url,
                headers=headers,
                content=content,
                timeout=self._timeout_seconds,
            )
        client = _get_shared_storage_http_client(self._timeout_seconds)
        return await client.request(method, url, headers=headers, content=content)

    async def _request_with_retry(
        self,
        method: str,
        storage_key: str,
        *,
        content: bytes | None = None,
        extra_headers: dict[str, str] | None = None,
        operation: str,
    ) -> httpx.Response:
        last_exc: httpx.HTTPError | None = None
        response: httpx.Response | None = None
        for attempt in range(1, 3):
            try:
                response = await self._request(
                    method,
                    storage_key,
                    content=content,
                    extra_headers=extra_headers,
                )
            except httpx.HTTPError as exc:
                last_exc = exc
                logger.warning(
                    "Private Supabase Storage %s failed: bucket=%s error_type=%s attempt=%d/2",
                    operation,
                    self._bucket,
                    type(exc).__name__,
                    attempt,
                )
                if attempt == 1:
                    await asyncio.sleep(0.4)
                    continue
                raise ServiceUnavailableError(
                    message="Private document object storage is temporarily unavailable."
                ) from exc

            if response.status_code in {500, 502, 503, 504} and attempt == 1:
                logger.warning(
                    "Private Supabase Storage %s transient error: bucket=%s status=%d; retrying",
                    operation,
                    self._bucket,
                    response.status_code,
                )
                await asyncio.sleep(0.4)
                continue
            return response

        assert last_exc is not None
        raise ServiceUnavailableError(
            message="Private document object storage is temporarily unavailable."
        ) from last_exc

    async def save_bytes(self, storage_key: str, content: bytes) -> None:
        """Upload raw document bytes privately with octet-stream isolation."""
        response = await self._request_with_retry(
            "POST",
            storage_key,
            content=content,
            extra_headers={
                "Content-Type": "application/octet-stream",
                "x-upsert": "true",
            },
            operation="upload",
        )

        if response.status_code not in {200, 201}:
            logger.warning(
                "Private Supabase Storage upload rejected: bucket=%s status=%d",
                self._bucket,
                response.status_code,
            )
            raise ServiceUnavailableError(
                message="Unable to persist uploaded document to private storage."
            )

    async def read_bytes(self, storage_key: str) -> bytes:
        """Fetch raw document bytes privately from Supabase Storage."""
        response = await self._request_with_retry(
            "GET",
            storage_key,
            operation="read",
        )

        if _is_supabase_not_found(response):
            raise FileNotFoundError("Stored document file could not be located.")

        if response.status_code != 200:
            logger.warning(
                "Private Supabase Storage read error: bucket=%s status=%d",
                self._bucket,
                response.status_code,
            )
            raise ServiceUnavailableError(
                message="Unable to retrieve document binary from private storage."
            )
        return response.content

    async def delete_object(self, storage_key: str) -> None:
        """Best-effort delete of an object inside the private Supabase Storage bucket."""
        try:
            response = await self._request("DELETE", storage_key)
        except httpx.HTTPError as exc:
            logger.warning(
                "Private Supabase Storage delete failed: bucket=%s error_type=%s",
                self._bucket,
                type(exc).__name__,
            )
            return

        if response.status_code in {200, 204} or _is_supabase_not_found(response):
            return

        logger.warning(
            "Private Supabase Storage delete unexpected status: bucket=%s status=%d",
            self._bucket,
            response.status_code,
        )


class PrivateDocumentStorage:
    """Stores raw uploaded binaries privately using remote Supabase Storage or local disk.

    When ``SUPABASE_URL``, ``SUPABASE_SERVICE_ROLE_KEY``, and ``DOCUMENT_STORAGE_BUCKET``
    are configured (and no explicit test ``root_dir`` overrides local-only mode), new
    writes target the private Supabase Storage bucket while reads support safe dual-read
    fallback to legacy local disk objects.
    """

    def __init__(
        self,
        root_dir: str | Path | None = None,
        *,
        remote_backend: SupabasePrivateStorageBackend | None = None,
        app_settings: Settings | None = None,
    ) -> None:
        resolved_settings = app_settings or settings
        configured = root_dir if root_dir is not None else resolved_settings.document_storage_dir
        base = (
            Path(configured)
            if configured
            else Path(tempfile.gettempdir()) / "briefready_private_documents"
        )
        self._root_dir = base.resolve()

        if remote_backend is not None:
            self._remote: SupabasePrivateStorageBackend | None = remote_backend
        elif (
            root_dir is None
            and resolved_settings.supabase_url
            and resolved_settings.supabase_service_role_key is not None
            and resolved_settings.supabase_service_role_key.get_secret_value().strip()
        ):
            self._remote = SupabasePrivateStorageBackend(
                supabase_url=resolved_settings.supabase_url,
                service_role_key=resolved_settings.supabase_service_role_key,
                bucket_name=resolved_settings.document_storage_bucket,
                timeout_seconds=resolved_settings.document_storage_timeout_seconds,
            )
        else:
            self._remote = None

    @property
    def root_dir(self) -> Path:
        return self._root_dir

    @property
    def storage_mode(self) -> str:
        return "supabase_private" if self._remote is not None else "local_private"

    @staticmethod
    def build_storage_key(project_id: UUID, document_id: UUID, file_format: str) -> str:
        """Generate a safe opaque server-side storage key using UUIDs only."""
        ext = "pdf" if file_format.upper() == "PDF" else "docx"
        return f"projects/{project_id}/{document_id}.{ext}"

    def resolve_safe_path(self, storage_key: str) -> Path:
        """Resolve storage_key inside root_dir while strictly preventing path traversal."""
        safe_key = validate_storage_key(storage_key)
        candidate = (self._root_dir / safe_key).resolve()
        if not candidate.is_relative_to(self._root_dir):
            raise DocumentValidationError(message="Invalid internal document storage path.")
        return candidate

    def _write_sync(self, path: Path, content: bytes) -> None:
        self._root_dir.mkdir(parents=True, exist_ok=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self._root_dir, 0o700)
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
        path.write_bytes(content)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    def _read_sync(self, path: Path) -> bytes:
        if not path.is_file():
            raise FileNotFoundError("Stored document file could not be located.")
        return path.read_bytes()

    def _delete_sync(self, path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            if path.parent != self._root_dir and path.parent.is_dir():
                next(path.parent.iterdir(), None) is None and path.parent.rmdir()
        except OSError:
            pass

    async def save_bytes(self, storage_key: str, content: bytes) -> None:
        """Persist document binary privately without exposing any public object path."""
        target = self.resolve_safe_path(storage_key)
        if self._remote is not None:
            await self._remote.save_bytes(storage_key, content)
            return
        await asyncio.to_thread(self._write_sync, target, content)

    async def read_bytes(self, storage_key: str) -> bytes:
        """Read private document bytes with dual-read fallback for pre-migration local files."""
        target = self.resolve_safe_path(storage_key)
        if self._remote is not None:
            try:
                return await self._remote.read_bytes(storage_key)
            except FileNotFoundError:
                return await asyncio.to_thread(self._read_sync, target)
        return await asyncio.to_thread(self._read_sync, target)

    async def delete_object(self, storage_key: str | None) -> None:
        """Delete private document object from remote bucket and/or legacy local store."""
        if not storage_key:
            return
        try:
            target = self.resolve_safe_path(storage_key)
        except DocumentValidationError:
            return
        if self._remote is not None:
            await self._remote.delete_object(storage_key)
        await asyncio.to_thread(self._delete_sync, target)
