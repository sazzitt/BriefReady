"""Regression tests verifying structural hardening across all recurring BriefReady root causes."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import asyncpg
import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import RateLimitExceededError
from app.db.context import tenant_transaction
from app.repositories import DbActor, GenerationJobRecord, ProjectRecord
from app.schemas.persistence import ProjectSummaryResponse, ProjectWorkspaceResponse
from app.services import analysis_service as analysis_service_module
from app.services import generation_job_service as gen_jobs_module
from app.services import rate_limiter as rate_limiter_module
from app.services.ai_deadline import (
    clamp_request_timeout,
    get_remaining_pipeline_budget,
    has_budget_for_retry,
    pipeline_deadline_scope,
)
from app.services.generation_job_service import GenerationJobManager
from app.services.judge_demo_service import JudgeDemoRateLimiter


def _make_workspace(user_id, project_id) -> ProjectWorkspaceResponse:
    now = datetime.now(timezone.utc)
    proj = ProjectRecord(
        id=project_id,
        user_id=user_id,
        claim_expires_at=None,
        title="ShopEase",
        original_text="Build ShopEase",
        project_context="E-Commerce",
        status="BRIEF_READY",
        approval_status="NONE",
        created_at=now,
        updated_at=now,
    )
    return ProjectWorkspaceResponse(
        project=ProjectSummaryResponse.from_record(proj),
        current_analysis_run=None,
        clarifications=[],
        current_brief=None,
        deliverables=[],
        documents=[],
    )


class TestPersistentGenerationJobsAndRestartRecovery:
    @pytest.mark.anyio
    async def test_recovers_completed_and_stale_jobs_from_database_after_restart(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(gen_jobs_module, "is_db_pool_ready", lambda: True)
        actor = DbActor.authenticated(uuid4())
        project_id = uuid4()
        completed_job_id = uuid4()
        stale_job_id = uuid4()
        now = datetime.now(timezone.utc)

        completed_record = GenerationJobRecord(
            id=completed_job_id,
            project_id=project_id,
            status="COMPLETED",
            stage="completed",
            error_code=None,
            error_message=None,
            started_at=now - timedelta(seconds=30),
            updated_at=now - timedelta(seconds=5),
            completed_at=now - timedelta(seconds=5),
        )
        stale_record = GenerationJobRecord(
            id=stale_job_id,
            project_id=project_id,
            status="RUNNING",
            stage="generating_brief",
            error_code=None,
            error_message=None,
            started_at=now - timedelta(minutes=10),
            updated_at=now - timedelta(minutes=10),
            completed_at=None,
        )
        marked_stale = GenerationJobRecord(
            id=stale_job_id,
            project_id=project_id,
            status="FAILED",
            stage="failed",
            error_code="SERVICE_UNAVAILABLE",
            error_message="The server restarted while running analysis.",
            started_at=stale_record.started_at,
            updated_at=now,
            completed_at=now,
        )

        repo = AsyncMock()
        repo.get_by_id.side_effect = [completed_record, stale_record]
        repo.mark_failed.return_value = marked_stale

        project_service = AsyncMock()
        project_service.get_workspace.return_value = _make_workspace(actor.user_id, project_id)

        # Fresh manager simulates empty memory right after Render restart/redeploy.
        manager = GenerationJobManager(max_job_duration_seconds=210.0, jobs_repo=repo)

        completed_status = await manager.get_job_status_async(
            actor=actor,
            project_id=project_id,
            job_id=completed_job_id,
            project_service=project_service,
        )
        assert completed_status.status == "COMPLETED"
        assert completed_status.workspace is not None
        assert completed_status.workspace.project.id == project_id
        project_service.get_workspace.assert_awaited_once_with(actor, project_id)

        stale_status = await manager.get_job_status_async(
            actor=actor,
            project_id=project_id,
            job_id=stale_job_id,
            project_service=project_service,
        )
        assert stale_status.status == "FAILED"
        assert stale_status.error_code == "SERVICE_UNAVAILABLE"
        repo.mark_failed.assert_awaited_once()

    @pytest.mark.anyio
    async def test_gracefully_falls_back_to_memory_when_table_missing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(gen_jobs_module, "is_db_pool_ready", lambda: True)
        actor = DbActor.authenticated(uuid4())
        project_id = uuid4()

        repo = AsyncMock()
        repo.get_active_for_project.side_effect = asyncpg.UndefinedTableError(
            'relation "public.generation_jobs" does not exist'
        )
        project_service = AsyncMock()
        project_service._projects_repo = AsyncMock()
        project_service._projects_repo.get_by_id.return_value = MagicMock(id=project_id)
        project_service.generate_for_existing_project.return_value = _make_workspace(
            actor.user_id, project_id
        )

        manager = GenerationJobManager(jobs_repo=repo)
        started = await manager.start_or_reuse_job(
            actor=actor,
            project_id=project_id,
            payload=None,
            project_service=project_service,
        )
        assert manager._persistent_table_missing is True
        assert started.status == "RUNNING"
        await asyncio.sleep(0.05)
        done = await manager.get_job_status_async(
            actor=actor,
            project_id=project_id,
            job_id=started.job_id,
            project_service=project_service,
        )
        assert done.status == "COMPLETED"


class TestDatabaseAndRateLimiterResilience:
    @pytest.mark.anyio
    async def test_tenant_transaction_retries_once_on_stale_socket_before_yield(self) -> None:
        attempts = 0

        class _FlakyConn:
            def __init__(self, fail_setup: bool) -> None:
                self._fail_setup = fail_setup

            @asynccontextmanager
            async def transaction(self):
                yield self

            async def execute(self, _sql: str, *_args: object) -> str:
                if self._fail_setup:
                    raise asyncpg.ConnectionDoesNotExistError("connection was closed")
                return "OK"

        class _FlakyPool:
            @asynccontextmanager
            async def acquire(self):
                nonlocal attempts
                attempts += 1
                yield _FlakyConn(fail_setup=(attempts == 1))

        pool = _FlakyPool()
        entered = False
        async with tenant_transaction(actor_user_id=uuid4(), pool=pool) as conn:
            entered = conn is not None

        assert entered is True
        assert attempts == 2

    @pytest.mark.anyio
    async def test_judge_demo_limiter_falls_back_locally_on_transient_db_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(rate_limiter_module, "is_db_pool_ready", lambda: True)

        @asynccontextmanager
        async def _broken_tx(**_kwargs):
            raise asyncpg.PostgresConnectionError("pooler temporarily unavailable")
            yield  # pragma: no cover

        monkeypatch.setattr(rate_limiter_module, "tenant_transaction", _broken_tx)

        limiter = JudgeDemoRateLimiter(max_requests=1, window_seconds=60)
        assert limiter._fail_closed_on_store_error is False
        # First attempt passes via local sliding window despite DB outage.
        await limiter.check_and_record_async("judge_demo_login:10.0.0.9")
        # Second attempt within the same window is still throttled locally.
        with pytest.raises(RateLimitExceededError):
            await limiter.check_and_record_async("judge_demo_login:10.0.0.9")


class TestDeadlineFailoverAndHealth:
    def test_pipeline_deadline_clamps_timeouts_and_prevents_retry_spiral(self) -> None:
        with pipeline_deadline_scope(4.0):
            rem = get_remaining_pipeline_budget()
            assert rem is not None and 0.0 < rem <= 4.0
            clamped = clamp_request_timeout(45.0)
            assert clamped is not None and clamped <= 4.0
            assert has_budget_for_retry(min_seconds=10.0) is False
            assert has_budget_for_retry(min_seconds=1.0) is True
            # Tighter nested scopes cannot extend an outer deadline.
            with pipeline_deadline_scope(120.0):
                inner_rem = get_remaining_pipeline_budget()
                assert inner_rem is not None and inner_rem <= 4.0

    def test_factory_falls_back_when_nvidia_model_missing_and_fallback_enabled(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        analysis_service_module.clear_cached_analyzers()
        monkeypatch.setattr(analysis_service_module.settings, "ai_primary_provider", "nvidia")
        monkeypatch.setattr(analysis_service_module.settings, "ai_fallback_enabled", True)
        monkeypatch.setattr(
            analysis_service_module.settings, "nvidia_api_key", SecretStr("nvapi_key")
        )
        monkeypatch.setattr(analysis_service_module.settings, "nvidia_model_id", None)
        monkeypatch.setattr(
            analysis_service_module.settings, "gemini_api_key", SecretStr("gem_key")
        )
        monkeypatch.setattr(analysis_service_module.settings, "groq_api_key", None)

        analyzer = analysis_service_module.get_configured_ai_analyzer()
        assert analyzer is not None
        assert "gemini" in type(analyzer).__name__.lower()
        analysis_service_module.clear_cached_analyzers()

    def test_health_exposes_only_safe_readiness_booleans(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from fastapi.testclient import TestClient
        from app.main import app

        secret_key = "super_secret_should_never_leak"
        monkeypatch.setattr(analysis_service_module.settings, "gemini_api_key", SecretStr(secret_key))
        monkeypatch.setattr(analysis_service_module.settings, "groq_api_key", None)
        monkeypatch.setattr(analysis_service_module.settings, "nvidia_api_key", None)

        client = TestClient(app)
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert isinstance(body["database_ready"], bool)
        assert body["ai_ready"] is True
        assert body["ai_fallback_configured"] is False
        assert secret_key not in resp.text
        assert httpx is not None
