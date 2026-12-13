"""Focused tests for Judge Demo Mode auth, isolation, ShopEase idempotency, and integrity checks."""

from __future__ import annotations

import hashlib
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import AuthenticatedCaller
from app.core.auth import VerifiedJWTClaims
from app.core.config import Settings
from app.core.exceptions import RateLimitExceededError, ServiceUnavailableError, UnauthorizedError
from app.main import app
from app.repositories import (
    DocumentPageSegmentRecord,
    ProjectDocumentRecord,
    ProjectRecord,
    UserRecord,
)
from app.schemas.persistence import (
    DocumentSummaryResponse,
    ProjectSummaryResponse,
    ProjectWorkspaceResponse,
)
from app.services import judge_demo_service as judge_demo_module
from app.services.judge_demo_service import (
    DEFAULT_SHOPEASE_PDF_PATH,
    SHOPEASE_SAMPLE_CONTEXT,
    SHOPEASE_SAMPLE_PDF_FILENAME,
    SHOPEASE_SAMPLE_PROMPT,
    SHOPEASE_SAMPLE_TITLE,
    JudgeDemoRateLimiter,
    JudgeDemoService,
)


def _make_user(user_id=None, email="judge@demo.example"):
    uid = user_id or uuid4()
    now = datetime.now(timezone.utc)
    return UserRecord(
        id=uid,
        email=email,
        full_name="Hackathon Judge",
        created_at=now,
        updated_at=now,
    )


def _make_project(user_id, *, project_id=None, status="DRAFT", original_text=SHOPEASE_SAMPLE_PROMPT):
    now = datetime.now(timezone.utc)
    return ProjectRecord(
        id=project_id or uuid4(),
        user_id=user_id,
        claim_expires_at=None,
        title=SHOPEASE_SAMPLE_TITLE,
        original_text=original_text,
        project_context=SHOPEASE_SAMPLE_CONTEXT,
        status=status,
        approval_status="NONE",
        created_at=now,
        updated_at=now,
    )


def _make_doc(
    project_id,
    *,
    sha256: str,
    status: str = "COMPLETED",
    text: str | None = "ShopEase\nProject Requirements",
    page_count: int = 1,
):
    now = datetime.now(timezone.utc)
    raw = text or ""
    return ProjectDocumentRecord(
        id=uuid4(),
        project_id=project_id,
        analysis_run_id=None,
        filename=SHOPEASE_SAMPLE_PDF_FILENAME,
        mime_type="application/pdf",
        file_format="PDF",
        file_size_bytes=512,
        page_count=page_count,
        extracted_char_count=len(raw),
        extraction_status=status,  # type: ignore[arg-type]
        storage_key=f"projects/{project_id}/docs/sample.pdf",
        content_sha256=sha256,
        extracted_text=text,
        page_segments=[DocumentPageSegmentRecord(page=1, label="Page 1", text=raw, char_count=len(raw))] if raw else [],
        error_code=None,
        error_message=None,
        processed_at=now,
        created_at=now,
        updated_at=now,
    )


class TestJudgeDemoRoutes:
    def test_sample_endpoint_requires_authentication(self) -> None:
        client = TestClient(app)
        response = client.post("/api/v1/projects/judge-sample")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "UNAUTHORIZED"

    def test_demo_login_fails_cleanly_when_unconfigured(self) -> None:
        client = TestClient(app)
        original_dep = app.dependency_overrides.get(judge_demo_module.get_judge_demo_service)
        unconfigured = JudgeDemoService(
            app_settings=Settings(_env_file=None),
            rate_limiter=JudgeDemoRateLimiter(
                max_requests=20, window_seconds=60, use_shared_store=False
            ),
        )
        app.dependency_overrides[judge_demo_module.get_judge_demo_service] = lambda: unconfigured
        try:
            response = client.post("/api/v1/auth/judge-demo")
            assert response.status_code == 503
            assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
        finally:
            if original_dep is not None:
                app.dependency_overrides[judge_demo_module.get_judge_demo_service] = original_dep
            else:
                app.dependency_overrides.pop(judge_demo_module.get_judge_demo_service, None)


class TestJudgeDemoService:
    @pytest.mark.anyio
    async def test_authenticate_judge_demo_exchanges_password_and_verifies_jwt(self) -> None:
        demo_uid = uuid4()
        user_record = _make_user(demo_uid, email="judge-demo@briefready.test")
        demo_settings = Settings(
            _env_file=None,
            supabase_url="https://example.supabase.co",
            supabase_anon_key="anon-public-key",
            judge_demo_email="judge-demo@briefready.test",
            judge_demo_password="very-secret-demo-password",
        )

        mock_http = AsyncMock(spec=httpx.AsyncClient)
        mock_http.post.return_value = httpx.Response(
            200,
            json={
                "access_token": "header.payload.sig",
                "refresh_token": "refresh-token-123",
                "token_type": "bearer",
                "expires_in": 3600,
            },
        )
        verifier = AsyncMock()
        verifier.verify_token.return_value = VerifiedJWTClaims(
            user_id=demo_uid,
            email="judge-demo@briefready.test",
            full_name="Hackathon Judge",
        )
        users_repo = AsyncMock()
        users_repo.sync_authenticated_user.return_value = user_record

        service = JudgeDemoService(
            app_settings=demo_settings,
            jwt_verifier=verifier,
            users_repo=users_repo,
            http_client=mock_http,
            rate_limiter=JudgeDemoRateLimiter(
                max_requests=10, window_seconds=60, use_shared_store=False
            ),
        )

        res = await service.authenticate_judge_demo(client_ip="127.0.0.1")
        assert res.access_token == "header.payload.sig"
        assert res.refresh_token == "refresh-token-123"
        assert res.user_id == demo_uid
        assert res.is_demo is True
        assert "very-secret-demo-password" not in res.model_dump_json()
        verifier.verify_token.assert_awaited_once_with("header.payload.sig")
        users_repo.sync_authenticated_user.assert_awaited_once()

    @pytest.mark.anyio
    async def test_authenticate_judge_demo_rate_limits_excessive_attempts(self) -> None:
        limiter = JudgeDemoRateLimiter(max_requests=1, window_seconds=60, use_shared_store=False)
        assert limiter._scope == "public_review"
        demo_settings = Settings(
            _env_file=None,
            supabase_url="https://example.supabase.co",
            supabase_anon_key="anon-key",
            judge_demo_email="judge@example.com",
            judge_demo_password="secret",
        )
        mock_http = AsyncMock(spec=httpx.AsyncClient)
        mock_http.post.return_value = httpx.Response(401, json={"error": "invalid_grant"})
        service = JudgeDemoService(
            app_settings=demo_settings,
            http_client=mock_http,
            rate_limiter=limiter,
        )
        with pytest.raises(UnauthorizedError):
            await service.authenticate_judge_demo(client_ip="10.0.0.1")
        with pytest.raises(RateLimitExceededError):
            await service.authenticate_judge_demo(client_ip="10.0.0.1")

    @pytest.mark.anyio
    async def test_rate_limiter_uses_isolated_judge_prefix_and_skips_when_unconfigured(self) -> None:
        spy_limiter = AsyncMock(spec=JudgeDemoRateLimiter)
        unconfigured = JudgeDemoService(
            app_settings=Settings(_env_file=None),
            rate_limiter=spy_limiter,
        )
        with pytest.raises(ServiceUnavailableError):
            await unconfigured.authenticate_judge_demo(client_ip="203.0.113.5")
        spy_limiter.check_and_record_async.assert_not_called()

        demo_settings = Settings(
            _env_file=None,
            supabase_url="https://example.supabase.co",
            supabase_anon_key="anon-key",
            judge_demo_email="judge@example.com",
            judge_demo_password="secret",
        )
        mock_http = AsyncMock(spec=httpx.AsyncClient)
        mock_http.post.return_value = httpx.Response(401, json={"error": "invalid_grant"})
        configured = JudgeDemoService(
            app_settings=demo_settings,
            http_client=mock_http,
            rate_limiter=spy_limiter,
        )
        with pytest.raises(UnauthorizedError):
            await configured.authenticate_judge_demo(client_ip="203.0.113.5")
        spy_limiter.check_and_record_async.assert_awaited_once_with(
            "judge_demo_login:203.0.113.5"
        )

        # Verify default instance carries allowed PostgreSQL scope
        real_limiter = JudgeDemoRateLimiter(
            max_requests=5, window_seconds=60, use_shared_store=False
        )
        assert real_limiter._scope == "public_review"

    @pytest.mark.anyio
    async def test_load_shopease_sample_is_idempotent_and_verifies_pdf_integrity(self, monkeypatch) -> None:
        @asynccontextmanager
        async def _fake_tx(**_kwargs):
            yield MagicMock()

        monkeypatch.setattr(judge_demo_module, "tenant_transaction", _fake_tx)

        pdf_bytes = DEFAULT_SHOPEASE_PDF_PATH.read_bytes()
        expected_sha256 = hashlib.sha256(pdf_bytes).hexdigest()

        demo_uid = uuid4()
        caller = AuthenticatedCaller(
            claims=VerifiedJWTClaims(user_id=demo_uid, email="judge@demo.test", full_name="Judge"),
            user=_make_user(demo_uid, email="judge@demo.test"),
        )
        project = _make_project(demo_uid)
        verified_doc = _make_doc(project.id, sha256=expected_sha256)

        projects_repo = AsyncMock()
        projects_repo.list_for_actor.side_effect = [[], [project]]
        projects_repo.create_authenticated.return_value = project

        documents_repo = AsyncMock()
        documents_repo.list_for_project.side_effect = [[], [verified_doc]]

        document_service = AsyncMock()
        document_service.upload_and_extract.return_value = DocumentSummaryResponse.from_record(verified_doc)

        project_service = AsyncMock()
        workspace = ProjectWorkspaceResponse(
            project=ProjectSummaryResponse.from_record(project),
            documents=[DocumentSummaryResponse.from_record(verified_doc)],
        )
        project_service.get_workspace.return_value = workspace

        service = JudgeDemoService(
            projects_repo=projects_repo,
            documents_repo=documents_repo,
            document_service=document_service,
            project_service=project_service,
        )

        # First load: creates project and uploads/extracts ShopEase PDF
        first = await service.load_shopease_sample_project(caller)
        assert first.reused_project is False
        assert first.reused_document is False
        assert first.sample_pdf_filename == SHOPEASE_SAMPLE_PDF_FILENAME
        projects_repo.create_authenticated.assert_awaited_once()
        document_service.upload_and_extract.assert_awaited_once()

        # Second load: reuses both existing project and verified PDF (zero duplicates)
        second = await service.load_shopease_sample_project(caller)
        assert second.reused_project is True
        assert second.reused_document is True
        assert projects_repo.create_authenticated.await_count == 1
        assert document_service.upload_and_extract.await_count == 1

    @pytest.mark.anyio
    async def test_load_shopease_reprocesses_if_existing_doc_hash_fails_integrity(self, monkeypatch) -> None:
        @asynccontextmanager
        async def _fake_tx(**_kwargs):
            yield MagicMock()

        monkeypatch.setattr(judge_demo_module, "tenant_transaction", _fake_tx)

        demo_uid = uuid4()
        caller = AuthenticatedCaller(
            claims=VerifiedJWTClaims(user_id=demo_uid, email="judge@demo.test", full_name="Judge"),
            user=_make_user(demo_uid, email="judge@demo.test"),
        )
        project = _make_project(demo_uid)
        tampered_doc = _make_doc(project.id, sha256="0" * 64, status="COMPLETED")

        projects_repo = AsyncMock()
        projects_repo.list_for_actor.return_value = [project]

        documents_repo = AsyncMock()
        documents_repo.list_for_project.return_value = [tampered_doc]

        document_service = AsyncMock()
        project_service = AsyncMock()
        project_service.get_workspace.return_value = ProjectWorkspaceResponse(
            project=ProjectSummaryResponse.from_record(project),
            documents=[],
        )

        service = JudgeDemoService(
            projects_repo=projects_repo,
            documents_repo=documents_repo,
            document_service=document_service,
            project_service=project_service,
        )

        res = await service.load_shopease_sample_project(caller)
        assert res.reused_project is True
        assert res.reused_document is False
        document_service.upload_and_extract.assert_awaited_once()
