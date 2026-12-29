"""Dedicated Judge Demo login and idempotent ShopEase sample project orchestration."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path
import time
from typing import Protocol
from uuid import UUID

import httpx
from fastapi import Depends

from app.api.dependencies import AuthenticatedCaller, get_verifier_dependency
from app.core.auth import SupabaseJWTVerifier
from app.core.config import Settings, settings
from app.core.exceptions import ServiceUnavailableError, UnauthorizedError
from app.db.context import tenant_transaction
from app.db.pool import get_pool_epoch
from app.repositories import (
    DocumentsRepository,
    ProjectDocumentRecord,
    ProjectRecord,
    ProjectsRepository,
    UsersRepository,
)
from app.schemas.persistence import (
    JudgeDemoLoginResponse,
    JudgeSampleProjectResponse,
    ProjectWorkspaceResponse,
)
from app.services.document_service import (
    DocumentIntelligenceService,
    get_document_intelligence_service,
)
from app.services.project_service import (
    ProjectPersistenceService,
    get_project_persistence_service,
)
from app.services.rate_limiter import SlidingWindowRateLimiter

logger = logging.getLogger(__name__)

SHOPEASE_SAMPLE_TITLE = "ShopEase E-Commerce Platform"
SHOPEASE_SAMPLE_PROMPT = (
    "Build an e-commerce website called ShopEase.\n\n"
    "Users should be able to register, log in, browse products, search products by name, "
    "and view product categories.\n\n"
    "The website must have a responsive design for mobile and desktop.\n\n"
    "Create a modern, professional interface."
)
SHOPEASE_SAMPLE_CONTEXT = "ShopEase responsive e-commerce web application"
SHOPEASE_SAMPLE_PDF_FILENAME = "ShopEase_Project_Requirements.pdf"
DEFAULT_SHOPEASE_PDF_PATH = (
    Path(__file__).resolve().parent.parent / "assets" / SHOPEASE_SAMPLE_PDF_FILENAME
)

_MAX_DEMO_SESSION_CACHE_TTL_SECONDS = 2700.0
_MIN_REMAINING_TOKEN_SECONDS = 120.0
_SAMPLE_PDF_CACHE: dict[Path, tuple[bytes, str]] = {}
_JUDGE_SESSION_CACHE: dict[tuple[str, str, int], tuple[JudgeDemoLoginResponse, float]] = {}
_JUDGE_REFRESH_LOCKS: dict[tuple[int, str, str, int], asyncio.Lock] = {}
_SAMPLE_LOAD_LOCKS: dict[tuple[int, UUID], asyncio.Lock] = {}
_JUDGE_HTTP_CLIENTS: dict[tuple[int, float], httpx.AsyncClient] = {}


def clear_judge_demo_caches() -> None:
    """Clear in-memory ShopEase asset and verified demo session caches (used in tests)."""
    _SAMPLE_PDF_CACHE.clear()
    _JUDGE_SESSION_CACHE.clear()
    _JUDGE_REFRESH_LOCKS.clear()
    _SAMPLE_LOAD_LOCKS.clear()


def _get_sample_load_lock(user_id: UUID) -> asyncio.Lock:
    loop_id = id(asyncio.get_running_loop())
    lock_key = (loop_id, user_id)
    lock = _SAMPLE_LOAD_LOCKS.get(lock_key)
    if lock is None:
        if len(_SAMPLE_LOAD_LOCKS) > 512:
            _SAMPLE_LOAD_LOCKS.clear()
        lock = asyncio.Lock()
        _SAMPLE_LOAD_LOCKS[lock_key] = lock
    return lock


def _get_judge_http_client(timeout_seconds: float = 15.0) -> httpx.AsyncClient:
    """Reuse a loop-scoped keep-alive HTTP client for Supabase Auth password grants."""
    loop = asyncio.get_running_loop()
    key = (id(loop), timeout_seconds)
    client = _JUDGE_HTTP_CLIENTS.get(key)
    if client is None or client.is_closed:
        for existing_key, existing_client in list(_JUDGE_HTTP_CLIENTS.items()):
            if existing_client.is_closed:
                _JUDGE_HTTP_CLIENTS.pop(existing_key, None)
        client = httpx.AsyncClient(
            timeout=timeout_seconds,
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
        )
        _JUDGE_HTTP_CLIENTS[key] = client
    return client


def _get_refresh_lock(cache_key: tuple[str, str, int]) -> asyncio.Lock:
    loop_id = id(asyncio.get_running_loop())
    lock_key = (loop_id, cache_key[0], cache_key[1], cache_key[2])
    lock = _JUDGE_REFRESH_LOCKS.get(lock_key)
    if lock is None:
        lock = asyncio.Lock()
        _JUDGE_REFRESH_LOCKS[lock_key] = lock
    return lock


class _InMemoryPdfUpload:
    """Minimal AsyncReadableUpload adapter for bundled sample PDF bytes."""

    def __init__(self, *, filename: str, raw_bytes: bytes) -> None:
        self.filename = filename
        self.content_type = "application/pdf"
        self._bytes = raw_bytes
        self._offset = 0

    async def read(self, size: int = -1) -> bytes:
        if self._offset >= len(self._bytes):
            return b""
        if size is None or size < 0:
            chunk = self._bytes[self._offset :]
            self._offset = len(self._bytes)
            return chunk
        chunk = self._bytes[self._offset : self._offset + size]
        self._offset += len(chunk)
        return chunk


class AuthVerifierProtocol(Protocol):
    """Minimal verifier protocol satisfied by SupabaseJWTVerifier."""

    async def verify_token(self, token: str): ...


def _norm_text(value: str) -> str:
    return " ".join(value.split())


def _is_verified_sample_document(
    doc: ProjectDocumentRecord,
    *,
    expected_sha256: str,
) -> bool:
    """Verify source integrity before reusing an existing extracted sample document."""
    extracted = (doc.extracted_text or "").strip()
    return (
        doc.filename == SHOPEASE_SAMPLE_PDF_FILENAME
        and doc.file_format == "PDF"
        and doc.extraction_status == "COMPLETED"
        and doc.content_sha256 == expected_sha256
        and doc.page_count == 1
        and bool(extracted)
        and doc.extracted_char_count == len(doc.extracted_text or "")
        and bool(doc.page_segments)
    )


class JudgeDemoRateLimiter(SlidingWindowRateLimiter):
    """Per-IP sliding-window limiter for judge demo authentication requests."""

    def __init__(
        self,
        *,
        max_requests: int,
        window_seconds: int,
        use_shared_store: bool = True,
        fail_closed_on_store_error: bool = False,
    ) -> None:
        # Reuse existing DB-allowed 'public_review' scope with disjoint 'judge_demo_login:' actor prefix.
        super().__init__(
            scope="public_review",
            max_requests=max_requests,
            window_seconds=window_seconds,
            exceeded_message="Too many judge demo login attempts. Please wait a moment and retry.",
            use_shared_store=use_shared_store,
            fail_closed_on_store_error=fail_closed_on_store_error,
        )


_default_demo_limiter = JudgeDemoRateLimiter(
    max_requests=settings.judge_demo_rate_limit_count,
    window_seconds=settings.judge_demo_rate_limit_window_seconds,
)


class JudgeDemoService:
    """Authenticates dedicated demo judge accounts cleanly and loads ShopEase deterministically."""

    def __init__(
        self,
        *,
        app_settings: Settings | None = None,
        jwt_verifier: AuthVerifierProtocol | None = None,
        users_repo: UsersRepository | None = None,
        projects_repo: ProjectsRepository | None = None,
        documents_repo: DocumentsRepository | None = None,
        document_service: DocumentIntelligenceService | None = None,
        project_service: ProjectPersistenceService | None = None,
        http_client: httpx.AsyncClient | None = None,
        rate_limiter: SlidingWindowRateLimiter | None = None,
        sample_pdf_path: Path | None = None,
        use_session_cache: bool | None = None,
    ) -> None:
        self._settings = app_settings or settings
        self._jwt_verifier = jwt_verifier or get_verifier_dependency()
        self._users_repo = users_repo or UsersRepository()
        self._projects_repo = projects_repo or ProjectsRepository()
        self._documents_repo = documents_repo or DocumentsRepository()
        self._document_service = document_service
        self._project_service = project_service
        self._http_client = http_client
        self._rate_limiter = rate_limiter or _default_demo_limiter
        self._sample_pdf_path = sample_pdf_path or DEFAULT_SHOPEASE_PDF_PATH
        self._use_session_cache = (
            use_session_cache
            if use_session_cache is not None
            else (http_client is None and jwt_verifier is None)
        )

    def _resolve_supabase_apikey(self) -> str | None:
        if self._settings.supabase_anon_key is not None:
            val = self._settings.supabase_anon_key.get_secret_value().strip()
            if val:
                return val
        if self._settings.supabase_service_role_key is not None:
            val = self._settings.supabase_service_role_key.get_secret_value().strip()
            if val:
                return val
        return None

    async def authenticate_judge_demo(self, *, client_ip: str) -> JudgeDemoLoginResponse:
        """Sign into the configured isolated demo account via Supabase Auth password grant."""
        supabase_url = (self._settings.supabase_url or "").strip().rstrip("/")
        demo_email = (self._settings.judge_demo_email or "").strip()
        demo_password = (
            self._settings.judge_demo_password.get_secret_value().strip()
            if self._settings.judge_demo_password is not None
            else ""
        )
        supabase_apikey = self._resolve_supabase_apikey() or ""

        if not (supabase_url and demo_email and demo_password and supabase_apikey):
            raise ServiceUnavailableError(
                message=(
                    "Judge demo login is not configured on this server. "
                    "Sign in manually or configure JUDGE_DEMO_EMAIL and JUDGE_DEMO_PASSWORD."
                ),
            )

        actor_rate_key = f"judge_demo_login:{client_ip}"
        cache_key = (supabase_url, demo_email.lower(), get_pool_epoch())
        if self._use_session_cache:
            cached = _JUDGE_SESSION_CACHE.get(cache_key)
            if cached is not None and cached[1] > time.monotonic():
                # Keep sliding-window per-IP throttle active in-memory on verified cache hits
                # without adding a ~1.3s remote PostgreSQL transaction per repeat click.
                self._rate_limiter.check_local(actor_rate_key)
                return cached[0]

        await self._rate_limiter.check_and_record_async(actor_rate_key)

        lock = _get_refresh_lock(cache_key)
        async with lock:
            if self._use_session_cache:
                cached = _JUDGE_SESSION_CACHE.get(cache_key)
                if cached is not None and cached[1] > time.monotonic():
                    return cached[0]

            token_url = f"{supabase_url}/auth/v1/token?grant_type=password"
            headers = {
                "apikey": supabase_apikey,
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
            payload = {"email": demo_email, "password": demo_password}

            client = self._http_client or _get_judge_http_client(timeout_seconds=15.0)
            response: httpx.Response | None = None
            for attempt in range(1, 3):
                try:
                    response = await client.post(
                        token_url, headers=headers, json=payload, timeout=15.0
                    )
                except httpx.HTTPError as exc:
                    logger.warning(
                        "Judge demo Supabase token exchange error: type=%s attempt=%d/2",
                        type(exc).__name__,
                        attempt,
                    )
                    if attempt == 1:
                        await asyncio.sleep(0.4)
                        continue
                    raise ServiceUnavailableError(
                        message="Authentication service is temporarily unavailable.",
                    ) from exc

                if response.status_code in {500, 502, 503, 504} and attempt == 1:
                    logger.warning(
                        "Judge demo Supabase token exchange transient status=%d; retrying",
                        response.status_code,
                    )
                    await asyncio.sleep(0.4)
                    continue
                break

            assert response is not None

            if response.status_code != 200:
                logger.warning(
                    "Judge demo Supabase token exchange rejected: status=%d",
                    response.status_code,
                )
                if response.status_code in {400, 401, 403}:
                    raise UnauthorizedError(
                        message="Configured judge demo account could not be authenticated.",
                    )
                raise ServiceUnavailableError(
                    message="Authentication service is temporarily unavailable.",
                )

            try:
                body = response.json()
            except ValueError as exc:
                raise ServiceUnavailableError(
                    message="Authentication service returned an invalid response.",
                ) from exc

            access_token = body.get("access_token") if isinstance(body, dict) else None
            refresh_token = body.get("refresh_token") if isinstance(body, dict) else None
            expires_in = body.get("expires_in") if isinstance(body, dict) else None
            if not isinstance(access_token, str) or not access_token.strip():
                raise ServiceUnavailableError(
                    message="Authentication service did not return a valid session token.",
                )
            if not isinstance(refresh_token, str) or not refresh_token.strip():
                raise ServiceUnavailableError(
                    message="Authentication service did not return a valid refresh token.",
                )

            claims = await self._jwt_verifier.verify_token(access_token)
            user = await self._users_repo.sync_authenticated_user(
                user_id=claims.user_id,
                email=claims.email,
                full_name=claims.full_name,
            )

            expires_in_int = int(expires_in) if isinstance(expires_in, int) else None
            result = JudgeDemoLoginResponse(
                access_token=access_token,
                refresh_token=refresh_token,
                token_type="bearer",
                expires_in=expires_in_int,
                user_id=user.id,
                email=user.email,
                full_name=user.full_name,
                is_demo=True,
            )
            if (
                self._use_session_cache
                and expires_in_int is not None
                and expires_in_int > int(_MIN_REMAINING_TOKEN_SECONDS + 30)
            ):
                ttl = min(
                    float(expires_in_int) - _MIN_REMAINING_TOKEN_SECONDS,
                    _MAX_DEMO_SESSION_CACHE_TTL_SECONDS,
                )
                if ttl > 0:
                    _JUDGE_SESSION_CACHE[cache_key] = (result, time.monotonic() + ttl)
            return result

    def _read_sample_pdf_bytes(self) -> tuple[bytes, str]:
        cached = _SAMPLE_PDF_CACHE.get(self._sample_pdf_path)
        if cached is not None:
            return cached
        if not self._sample_pdf_path.is_file():
            raise ServiceUnavailableError(
                message="Bundled ShopEase sample PDF asset is missing on the server.",
            )
        pdf_bytes = self._sample_pdf_path.read_bytes()
        entry = (pdf_bytes, hashlib.sha256(pdf_bytes).hexdigest())
        _SAMPLE_PDF_CACHE[self._sample_pdf_path] = entry
        return entry

    async def load_shopease_sample_project(
        self, caller: AuthenticatedCaller
    ) -> JudgeSampleProjectResponse:
        """Create or reuse the isolated ShopEase sample project and verified PDF document."""
        assert self._document_service is not None
        assert self._project_service is not None

        async with _get_sample_load_lock(caller.user.id):
            return await self._load_shopease_sample_project_locked(caller)

    async def _load_shopease_sample_project_locked(
        self, caller: AuthenticatedCaller
    ) -> JudgeSampleProjectResponse:
        assert self._document_service is not None
        assert self._project_service is not None

        pdf_bytes, expected_sha256 = self._read_sample_pdf_bytes()
        actor = caller.actor
        normalized_prompt = _norm_text(SHOPEASE_SAMPLE_PROMPT)

        project: ProjectRecord | None = None
        existing_docs: list[ProjectDocumentRecord] = []
        reused_project = False
        reused_document = False
        workspace: ProjectWorkspaceResponse | None = None
        supports_inline_load = isinstance(self._project_service, ProjectPersistenceService)

        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            owned_projects = await self._projects_repo.list_for_actor(
                actor, limit=50, connection=conn
            )
            for candidate in owned_projects:
                if candidate.status == "ARCHIVED":
                    continue
                if (
                    candidate.title == SHOPEASE_SAMPLE_TITLE
                    or _norm_text(candidate.original_text) == normalized_prompt
                ):
                    project = candidate
                    reused_project = True
                    break

            if project is None:
                project = await self._projects_repo.create_authenticated(
                    user_id=caller.user.id,
                    title=SHOPEASE_SAMPLE_TITLE,
                    original_text=SHOPEASE_SAMPLE_PROMPT,
                    project_context=SHOPEASE_SAMPLE_CONTEXT,
                    status="DRAFT",
                    connection=conn,
                )
            elif _norm_text(project.original_text) != normalized_prompt and project.status == "DRAFT":
                refreshed = await self._projects_repo.update_fields(
                    actor,
                    project.id,
                    title=SHOPEASE_SAMPLE_TITLE,
                    original_text=SHOPEASE_SAMPLE_PROMPT,
                    project_context=SHOPEASE_SAMPLE_CONTEXT,
                    connection=conn,
                )
                if refreshed is not None:
                    project = refreshed

            existing_docs = await self._documents_repo.list_for_project(
                actor, project.id, connection=conn
            )
            for doc in existing_docs:
                if _is_verified_sample_document(doc, expected_sha256=expected_sha256):
                    reused_document = True
                    break

            if reused_document and supports_inline_load:
                assert isinstance(self._project_service, ProjectPersistenceService)
                workspace = await self._project_service._load_workspace_on_connection(
                    actor,
                    project.id,
                    connection=conn,
                    prefetched_project=project,
                    prefetched_documents=existing_docs,
                )

        if not reused_document:
            upload = _InMemoryPdfUpload(
                filename=SHOPEASE_SAMPLE_PDF_FILENAME,
                raw_bytes=pdf_bytes,
            )
            await self._document_service.upload_and_extract(
                actor,
                project_id=project.id,
                upload=upload,
            )

        if workspace is None:
            workspace = await self._project_service.get_workspace(actor, project.id)

        return JudgeSampleProjectResponse(
            workspace=workspace,
            reused_project=reused_project,
            reused_document=reused_document,
            sample_pdf_filename=SHOPEASE_SAMPLE_PDF_FILENAME,
        )


def get_judge_demo_service(
    jwt_verifier: SupabaseJWTVerifier = Depends(get_verifier_dependency),
    document_service: DocumentIntelligenceService = Depends(get_document_intelligence_service),
    project_service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> JudgeDemoService:
    """FastAPI dependency provider for JudgeDemoService."""
    return JudgeDemoService(
        jwt_verifier=jwt_verifier,
        document_service=document_service,
        project_service=project_service,
    )
