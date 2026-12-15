"""Tests for timeout-safe generation jobs, pipeline overlap, and Groq retry bounds."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import asyncpg
import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import ActorContext, get_actor_context
from app.core.auth import VerifiedJWTClaims
from app.core.exceptions import AIProviderError, AIProviderTimeoutError, ServiceUnavailableError
from app.main import app
from app.repositories import DbActor, ProjectRecord, UserRecord
from app.schemas.analysis import AnalysisResponse
from app.schemas.generation import (
    ClarificationsResponse,
    DeliverablesResponse,
)
from app.schemas.output_models import (
    ClarificationQuestion,
    DeliverableItem,
    ProjectBrief,
)
from app.schemas.persistence import ProjectSummaryResponse, ProjectWorkspaceResponse
from app.schemas.requirement import (
    ClientRequest,
    Requirement,
)
from app.services import groq_analyzer as groq_module
from app.services.ai_provider import FailoverAIAnalyzer
from app.services.analysis_service import AnalysisService
from app.services.brief_service import BriefService
from app.services.clarification_service import ClarificationService
from app.services.deliverables_service import DeliverablesService
from app.services.generation_job_service import (
    GenerationJobManager,
    GenerationJobService,
    get_generation_job_service,
)
from app.services.groq_analyzer import GroqAIAnalyzer
from app.services.pipeline_service import PipelineService


def _make_sample_analysis(submitted_text: str) -> AnalysisResponse:
    return AnalysisResponse(
        original_request=submitted_text,
        requirements=[
            Requirement(
                id="REQ-001",
                title="User Authentication",
                description="Support sign-up and sign-in with email.",
                status="CONFIRMED",
                source_text="Support email sign-up and login.",
                clarification_needed=False,
                category="Authentication & Roles",
                priority="HIGH",
                source_type="USER_INPUT",
                is_inferred=False,
            ),
            Requirement(
                id="REQ-002",
                title="Payment Provider Selection",
                description="Target payment gateway is unspecified.",
                status="MISSING",
                source_text=None,
                clarification_needed=True,
                category="API Integrations",
                priority="HIGH",
                source_type="AI_INFERRED",
                is_inferred=True,
            ),
        ],
        total_requirements=2,
        confirmed_count=1,
        unclear_count=0,
        missing_count=1,
    )


def _make_sample_clarifications() -> ClarificationsResponse:
    return ClarificationsResponse(
        questions=[
            ClarificationQuestion(
                id="CLR-001",
                question="Which payment gateway should be integrated at launch?",
                priority="HIGH",
                reason="Needed before checkout implementation.",
                related_requirement_ids=["REQ-002"],
                answered=False,
                answer=None,
            )
        ],
        total_questions=1,
        high_priority_count=1,
        medium_priority_count=0,
        low_priority_count=0,
    )


def _make_sample_brief() -> ProjectBrief:
    return ProjectBrief(
        title="ShopEase Commerce Platform",
        summary="Launch the ShopEase storefront with account sign-in.",
        objectives=["Enable customer authentication"],
        scope_in=["User Authentication"],
        scope_out=[],
        target_users=["Shoppers"],
        constraints=[],
        assumptions=["[AI-Recommended] Payment gateway selection pending"],
    )


def _make_sample_deliverables() -> DeliverablesResponse:
    return DeliverablesResponse(
        deliverables=[
            DeliverableItem(
                id="DEL-001",
                title="Authentication Flow",
                description="Implement customer registration and login.",
                category="Backend",
                completed=False,
                related_requirement_ids=["REQ-001"],
            )
        ],
        total_deliverables=1,
    )


def _make_workspace(user_id, project_id=None) -> ProjectWorkspaceResponse:
    now = datetime.now(timezone.utc)
    pid = project_id or uuid4()
    project = ProjectRecord(
        id=pid,
        user_id=user_id,
        claim_expires_at=None,
        title="ShopEase Sample",
        original_text="Build an e-commerce store.",
        project_context="Web Application",
        status="BRIEF_READY",
        approval_status="NONE",
        created_at=now,
        updated_at=now,
    )
    return ProjectWorkspaceResponse(
        project=ProjectSummaryResponse.from_record(project),
        current_analysis_run=None,
        clarifications=[],
        current_brief=None,
        deliverables=[],
        documents=[],
    )


class TestPipelineOverlapAndRetryBounds:
    @pytest.mark.anyio
    async def test_pipeline_starts_deliverables_after_brief_without_waiting_on_slow_clarifications(
        self,
    ) -> None:
        events: list[tuple[str, float]] = []
        loop = asyncio.get_running_loop()
        clarification_done = asyncio.Event()

        class _TimingAnalyzer:
            model_name = "gemini-2.5-flash"
            is_closed = False

            async def close(self) -> None:
                return None

            async def analyze_request(self, request, *, document_contexts=None):
                events.append(("analyze_start", loop.time()))
                return _make_sample_analysis(request.original_text)

            async def generate_clarifications(self, analysis, *, project_context=None):
                events.append(("clarifications_start", loop.time()))
                await asyncio.sleep(0.18)
                clarification_done.set()
                events.append(("clarifications_end", loop.time()))
                return _make_sample_clarifications()

            async def generate_brief(self, request):
                events.append(("brief_start", loop.time()))
                await asyncio.sleep(0.01)
                events.append(("brief_end", loop.time()))
                return _make_sample_brief()

            async def generate_deliverables(self, request):
                # Crucial regression check: deliverables MUST begin immediately after brief
                # finishes, BEFORE slow clarification generation finishes.
                assert not clarification_done.is_set()
                events.append(("deliverables_start", loop.time()))
                await asyncio.sleep(0.01)
                events.append(("deliverables_end", loop.time()))
                return _make_sample_deliverables()

        analyzer = _TimingAnalyzer()
        pipeline = PipelineService(
            analysis_service=AnalysisService(analyzer=analyzer),
            clarification_service=ClarificationService(generator=analyzer),
            brief_service=BriefService(generator=analyzer),
            deliverables_service=DeliverablesService(generator=analyzer),
        )

        observed_stages: list[str] = []

        async def _capture_stage(stage: str) -> None:
            observed_stages.append(stage)

        result = await pipeline.run_pipeline(
            ClientRequest(
                original_text="Support email sign-up and login.",
                project_context="Web Application",
            ),
            stage_callback=_capture_stage,
        )

        assert pipeline.last_used_model == "gemini-2.5-flash"
        assert observed_stages[0] == "analyzing_requirements"
        assert "identifying_artifacts" in observed_stages
        assert "generating_brief" in observed_stages
        assert "preparing_results" in observed_stages
        event_names = [name for name, _ in events]
        assert event_names.index("deliverables_end") < event_names.index("clarifications_end")

    def test_groq_disables_sdk_retries_and_caps_retry_after(self, monkeypatch) -> None:
        captured_kwargs: dict[str, object] = {}

        class _FakeAsyncGroq:
            def __init__(self, **kwargs):
                captured_kwargs.update(kwargs)

        monkeypatch.setattr(groq_module, "AsyncGroq", _FakeAsyncGroq)
        analyzer = GroqAIAnalyzer(api_key="test-key", model="openai/gpt-oss-120b")
        assert captured_kwargs["max_retries"] == 0
        assert isinstance(analyzer, GroqAIAnalyzer)

        assert groq_module._compute_backoff_delay(1, 0.5, "45", max_seconds=3.0) == pytest.approx(25.0)
        assert groq_module._compute_backoff_delay(1, 0.5, "4", max_seconds=3.0) == pytest.approx(4.0)
        assert groq_module._compute_backoff_delay(3, 1.0, None, max_seconds=3.0) == pytest.approx(3.0)

    @pytest.mark.anyio
    async def test_failover_records_actual_model_name_for_primary_and_fallback(self) -> None:
        class _Primary:
            model_name = "gemini-2.5-flash"
            is_closed = False

            async def close(self) -> None:
                return None

            async def analyze_request(self, request, *, document_contexts=None):
                return _make_sample_analysis(request.original_text)

            async def generate_clarifications(self, analysis, *, project_context=None):
                raise AIProviderTimeoutError(message="Gemini timed out.")

            async def generate_brief(self, request):
                return _make_sample_brief()

            async def generate_deliverables(self, request):
                return _make_sample_deliverables()

        class _Fallback:
            model_name = "openai/gpt-oss-120b"
            is_closed = False

            async def close(self) -> None:
                return None

            async def analyze_request(self, request, *, document_contexts=None):
                return _make_sample_analysis(request.original_text)

            async def generate_clarifications(self, analysis, *, project_context=None):
                return _make_sample_clarifications()

            async def generate_brief(self, request):
                return _make_sample_brief()

            async def generate_deliverables(self, request):
                return _make_sample_deliverables()

        failover = FailoverAIAnalyzer(primary=_Primary(), fallback=_Fallback())
        analysis = await failover.analyze_request(
            ClientRequest(original_text="Support email sign-up and login.")
        )
        assert isinstance(analysis, AnalysisResponse)
        assert failover.model_name == "gemini-2.5-flash"

        await failover.generate_clarifications(analysis)
        assert failover.model_name == "openai/gpt-oss-120b"


class TestGenerationJobRoutesAndLifecycle:
    def test_start_dedup_stage_progress_completion_and_tenant_isolation(self) -> None:
        owner_id = uuid4()
        other_user_id = uuid4()
        project_id = uuid4()
        now = datetime.now(timezone.utc)
        owned_project = ProjectRecord(
            id=project_id,
            user_id=owner_id,
            claim_expires_at=None,
            title="ShopEase Sample",
            original_text="Build ShopEase store.",
            project_context="Web Application",
            status="DRAFT",
            approval_status="NONE",
            created_at=now,
            updated_at=now,
        )
        expected_workspace = _make_workspace(owner_id, project_id=project_id)

        current_actor = ActorContext(
            user=UserRecord(
                id=owner_id,
                email="owner@briefready.test",
                full_name="Owner",
                created_at=now,
                updated_at=now,
            ),
            claims=VerifiedJWTClaims(user_id=owner_id, email="owner@briefready.test", full_name="Owner"),
        )
        other_actor = ActorContext(
            user=UserRecord(
                id=other_user_id,
                email="other@briefready.test",
                full_name="Other",
                created_at=now,
                updated_at=now,
            ),
            claims=VerifiedJWTClaims(
                user_id=other_user_id, email="other@briefready.test", full_name="Other"
            ),
        )

        projects_repo = AsyncMock()

        async def _get_by_id(actor: DbActor, target_project_id):
            if actor.user_id == owner_id and target_project_id == project_id:
                return owned_project
            return None

        projects_repo.get_by_id.side_effect = _get_by_id

        generate_calls = 0
        project_service = AsyncMock()
        project_service._projects_repo = projects_repo

        async def _fake_generate(actor, target_project_id, payload=None, *, stage_callback=None):
            nonlocal generate_calls
            generate_calls += 1
            if stage_callback is not None:
                await stage_callback("identifying_artifacts")
                await asyncio.sleep(0.03)
                await stage_callback("generating_brief")
                await asyncio.sleep(0.03)
                await stage_callback("preparing_results")
            await asyncio.sleep(0.03)
            return expected_workspace

        project_service.generate_for_existing_project.side_effect = _fake_generate

        manager = GenerationJobManager()
        job_service = GenerationJobService(project_service=project_service, job_manager=manager)

        active_actor_box = {"ctx": current_actor}
        app.dependency_overrides[get_actor_context] = lambda: active_actor_box["ctx"]
        app.dependency_overrides[get_generation_job_service] = lambda: job_service
        try:
            with TestClient(app) as client:
                first_res = client.post(f"/api/v1/projects/{project_id}/generate-jobs")
                assert first_res.status_code == 202
                first_body = first_res.json()
                assert first_body["project_id"] == str(project_id)
                assert first_body["status"] == "RUNNING"
                job_id = first_body["job_id"]

                # Duplicate start while RUNNING must return the same active job_id without double generation
                dup_res = client.post(f"/api/v1/projects/{project_id}/generate-jobs")
                assert dup_res.status_code == 202
                assert dup_res.json()["job_id"] == job_id

                # Another user must receive uniform 404 on poll
                active_actor_box["ctx"] = other_actor
                denied_poll = client.get(f"/api/v1/projects/{project_id}/generate-jobs/{job_id}")
                assert denied_poll.status_code == 404

                # Back to owner: poll until COMPLETED
                active_actor_box["ctx"] = current_actor
                final_body = None
                for _ in range(30):
                    poll_res = client.get(f"/api/v1/projects/{project_id}/generate-jobs/{job_id}")
                    assert poll_res.status_code == 200
                    body = poll_res.json()
                    if body["status"] == "COMPLETED":
                        final_body = body
                        break
                    time.sleep(0.02)

                assert final_body is not None
                assert final_body["stage"] == "completed"
                assert final_body["workspace"]["project"]["id"] == str(project_id)
                assert generate_calls == 1
        finally:
            manager.clear_for_tests()
            app.dependency_overrides.clear()

    def test_failed_job_exposes_safe_error_and_allows_clean_retry(self) -> None:
        owner_id = uuid4()
        project_id = uuid4()
        now = datetime.now(timezone.utc)
        owned_project = ProjectRecord(
            id=project_id,
            user_id=owner_id,
            claim_expires_at=None,
            title="ShopEase Sample",
            original_text="Build ShopEase store.",
            project_context="Web Application",
            status="DRAFT",
            approval_status="NONE",
            created_at=now,
            updated_at=now,
        )
        expected_workspace = _make_workspace(owner_id, project_id=project_id)
        actor = ActorContext(
            user=UserRecord(
                id=owner_id,
                email="owner@briefready.test",
                full_name="Owner",
                created_at=now,
                updated_at=now,
            ),
            claims=VerifiedJWTClaims(user_id=owner_id, email="owner@briefready.test", full_name="Owner"),
        )

        projects_repo = AsyncMock()
        projects_repo.get_by_id.return_value = owned_project

        attempt_num = 0
        project_service = AsyncMock()
        project_service._projects_repo = projects_repo

        async def _fail_then_succeed(actor, target_project_id, payload=None, *, stage_callback=None):
            nonlocal attempt_num
            attempt_num += 1
            if attempt_num == 1:
                raise ServiceUnavailableError(
                    message="AI analysis provider is temporarily busy. Please retry."
                )
            return expected_workspace

        project_service.generate_for_existing_project.side_effect = _fail_then_succeed

        manager = GenerationJobManager()
        job_service = GenerationJobService(project_service=project_service, job_manager=manager)
        app.dependency_overrides[get_actor_context] = lambda: actor
        app.dependency_overrides[get_generation_job_service] = lambda: job_service
        try:
            with TestClient(app) as client:
                start_1 = client.post(f"/api/v1/projects/{project_id}/generate-jobs")
                assert start_1.status_code == 202
                job_id_1 = start_1.json()["job_id"]

                failed_body = None
                for _ in range(30):
                    res = client.get(f"/api/v1/projects/{project_id}/generate-jobs/{job_id_1}")
                    assert res.status_code == 200
                    body = res.json()
                    if body["status"] == "FAILED":
                        failed_body = body
                        break
                    time.sleep(0.01)

                assert failed_body is not None
                assert failed_body["stage"] == "failed"
                assert failed_body["error_code"] == "SERVICE_UNAVAILABLE"
                assert "temporarily busy" in failed_body["error_message"]
                assert failed_body["workspace"] is None

                # Retry after failure allocates a fresh job and succeeds
                start_2 = client.post(f"/api/v1/projects/{project_id}/generate-jobs")
                assert start_2.status_code == 202
                job_id_2 = start_2.json()["job_id"]
                assert job_id_2 != job_id_1

                completed_body = None
                for _ in range(30):
                    res = client.get(f"/api/v1/projects/{project_id}/generate-jobs/{job_id_2}")
                    assert res.status_code == 200
                    body = res.json()
                    if body["status"] == "COMPLETED":
                        completed_body = body
                        break
                    time.sleep(0.01)

                assert completed_body is not None
                assert completed_body["workspace"]["project"]["id"] == str(project_id)
                assert attempt_num == 2
        finally:
            manager.clear_for_tests()
            app.dependency_overrides.clear()

    @pytest.mark.anyio
    async def test_groq_analyze_request_recovers_after_schema_error_plus_grounding_retry(
        self,
    ) -> None:
        import json

        submitted = "Users can register and reset passwords."
        malformed_payload = {"unexpected": "shape"}
        ungrounded_payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "User Registration",
                    "description": "Allow registration.",
                    "status": "CONFIRMED",
                    "source_text": "Completely invented quote absent from request",
                    "clarification_needed": False,
                    "source_type": "USER_INPUT",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        grounded_payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "User Registration",
                    "description": "Allow registration and password reset.",
                    "status": "CONFIRMED",
                    "source_text": "Users can register and reset passwords.",
                    "clarification_needed": False,
                    "source_type": "USER_INPUT",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }

        def _comp(obj):
            return SimpleNamespace(
                choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=json.dumps(obj)))]
            )

        create_mock = AsyncMock(
            side_effect=[
                _comp(malformed_payload),
                _comp(ungrounded_payload),
                _comp(grounded_payload),
            ]
        )
        client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create_mock))
        )
        analyzer = GroqAIAnalyzer(
            api_key="test-key",
            client=client,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        result = await analyzer.analyze_request(ClientRequest(original_text=submitted))
        assert result.total_requirements == 1
        assert create_mock.await_count == 3

        # Pure repeated grounding failures without schema errors still fail at exact max_attempts=2
        grounding_fail_mock = AsyncMock(
            side_effect=[_comp(ungrounded_payload), _comp(ungrounded_payload)]
        )
        client_fail = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=grounding_fail_mock))
        )
        analyzer_fail = GroqAIAnalyzer(
            api_key="test-key",
            client=client_fail,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        with pytest.raises(AIProviderError, match="ungrounded source evidence"):
            await analyzer_fail.analyze_request(ClientRequest(original_text=submitted))
        assert grounding_fail_mock.await_count == 2

    @pytest.mark.anyio
    async def test_pipeline_paces_standalone_groq_stages_sequentially_to_prevent_tpm_bursts(
        self, monkeypatch
    ) -> None:
        call_order: list[str] = []
        sleeps: list[float] = []

        async def _fake_sleep(sec: float) -> None:
            sleeps.append(sec)

        monkeypatch.setattr("app.services.pipeline_service.asyncio.sleep", _fake_sleep)

        mock_cli = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock()))
        )
        groq_engine = GroqAIAnalyzer(
            api_key="test-key",
            client=mock_cli,
            retry_backoff_seconds=0.25,
        )
        sample_analysis = _make_sample_analysis("Support email sign-up and login.")

        async def _analyze(req, *, document_contexts=None):
            call_order.append("analyze")
            return sample_analysis

        async def _brief(req):
            call_order.append("brief")
            return _make_sample_brief()

        async def _deliv(req):
            call_order.append("deliverables")
            return _make_sample_deliverables()

        async def _clarif(analysis, *, project_context=None):
            call_order.append("clarifications")
            return _make_sample_clarifications()

        groq_engine.analyze_request = _analyze  # type: ignore[method-assign]
        groq_engine.generate_brief = _brief  # type: ignore[method-assign]
        groq_engine.generate_deliverables = _deliv  # type: ignore[method-assign]
        groq_engine.generate_clarifications = _clarif  # type: ignore[method-assign]

        pipeline = PipelineService(
            analysis_service=AnalysisService(analyzer=groq_engine),
            clarification_service=ClarificationService(generator=groq_engine),
            brief_service=BriefService(generator=groq_engine),
            deliverables_service=DeliverablesService(generator=groq_engine),
        )
        await pipeline.run_pipeline(
            ClientRequest(original_text="Support email sign-up and login.")
        )
        assert call_order == ["analyze", "brief", "deliverables", "clarifications"]
        assert sleeps == [0.5, 0.5, 0.5]

    def test_generation_job_handles_stage_failures_postgres_error_and_watchdog_timeout(
        self,
    ) -> None:
        owner_id = uuid4()
        project_id = uuid4()
        now = datetime.now(timezone.utc)
        owned_project = ProjectRecord(
            id=project_id,
            user_id=owner_id,
            claim_expires_at=None,
            title="ShopEase Sample",
            original_text="Build ShopEase store.",
            project_context="Web Application",
            status="DRAFT",
            approval_status="NONE",
            created_at=now,
            updated_at=now,
        )
        actor = ActorContext(
            user=UserRecord(
                id=owner_id,
                email="owner@briefready.test",
                full_name="Owner",
                created_at=now,
                updated_at=now,
            ),
            claims=VerifiedJWTClaims(
                user_id=owner_id, email="owner@briefready.test", full_name="Owner"
            ),
        )
        projects_repo = AsyncMock()
        projects_repo.get_by_id.return_value = owned_project

        mode = {"kind": "postgres"}
        project_service = AsyncMock()
        project_service._projects_repo = projects_repo

        async def _fail_mode(_actor, _pid, _payload=None, *, stage_callback=None):
            if mode["kind"] == "postgres":
                if stage_callback is not None:
                    await stage_callback("preparing_results")
                raise asyncpg.PostgresConnectionError("pool unavailable")
            if mode["kind"] == "hang":
                await asyncio.sleep(5.0)
            raise AIProviderError(message="Stage 1 validation failed cleanly.")

        project_service.generate_for_existing_project.side_effect = _fail_mode
        manager = GenerationJobManager(max_job_duration_seconds=0.05)
        job_service = GenerationJobService(project_service=project_service, job_manager=manager)
        app.dependency_overrides[get_actor_context] = lambda: actor
        app.dependency_overrides[get_generation_job_service] = lambda: job_service
        try:
            with TestClient(app) as client:
                # 1. PostgreSQL persistence failure maps cleanly to SERVICE_UNAVAILABLE FAILED state
                res_pg = client.post(f"/api/v1/projects/{project_id}/generate-jobs")
                assert res_pg.status_code == 202
                jid_pg = res_pg.json()["job_id"]
                pg_failed = None
                for _ in range(30):
                    poll = client.get(f"/api/v1/projects/{project_id}/generate-jobs/{jid_pg}")
                    if poll.json()["status"] == "FAILED":
                        pg_failed = poll.json()
                        break
                    time.sleep(0.01)
                assert pg_failed is not None
                assert pg_failed["error_code"] == "SERVICE_UNAVAILABLE"
                assert "No incomplete results were saved" in pg_failed["error_message"]
                assert pg_failed["workspace"] is None

                # 2. Hung job hits watchdog timeout instead of remaining stuck RUNNING forever
                mode["kind"] = "hang"
                res_hang = client.post(f"/api/v1/projects/{project_id}/generate-jobs")
                assert res_hang.status_code == 202
                jid_hang = res_hang.json()["job_id"]
                hang_failed = None
                for _ in range(30):
                    poll = client.get(f"/api/v1/projects/{project_id}/generate-jobs/{jid_hang}")
                    if poll.json()["status"] == "FAILED":
                        hang_failed = poll.json()
                        break
                    time.sleep(0.02)
                assert hang_failed is not None
                assert hang_failed["error_code"] == "AI_PROVIDER_TIMEOUT"
                assert hang_failed["stage"] == "failed"
                assert hang_failed["workspace"] is None
        finally:
            manager.clear_for_tests()
            app.dependency_overrides.clear()
