"""Automated end-to-end tests for Task 3.9 pipeline orchestration."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import groq
import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.exceptions import AIProviderError
from app.main import create_application
from app.schemas.analysis import AnalysisResponse
from app.schemas.generation import (
    BriefReadyPipelineResponse,
    ClarificationsRequest,
    ClarificationsResponse,
    DeliverablesRequest,
    DeliverablesResponse,
    ProjectBriefRequest,
)
from app.schemas.output_models import (
    ClarificationPriority,
    ClarificationQuestion,
    DeliverableItem,
    ProjectBrief,
)
from app.schemas.requirement import ClientRequest, Requirement, RequirementStatus
from app.services import analysis_service as analysis_service_module
from app.services.analysis_service import AnalysisService
from app.services.brief_service import BriefService
from app.services.clarification_service import ClarificationService
from app.services.deliverables_service import DeliverablesService
from app.services.pipeline_service import PipelineService


def _mock_completion(payload: dict[str, object]) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))
        ]
    )


def _sample_text() -> str:
    return (
        "I need a portfolio website for my photography business. "
        "It should have a photo gallery and a contact form. "
        "I have not decided the deadline yet."
    )


def _analysis_payload(original_text: str) -> dict[str, object]:
    return {
        "original_request": original_text,
        "requirements": [
            {
                "id": "REQ-001",
                "title": "Portfolio website",
                "description": "Portfolio website for photography business.",
                "status": "CONFIRMED",
                "source_text": "I need a portfolio website for my photography business.",
                "clarification_needed": False,
            },
            {
                "id": "REQ-002",
                "title": "Photo gallery",
                "description": "Gallery displaying photographs.",
                "status": "CONFIRMED",
                "source_text": "a photo gallery",
                "clarification_needed": False,
            },
            {
                "id": "REQ-003",
                "title": "Contact form",
                "description": "Visitor contact form.",
                "status": "CONFIRMED",
                "source_text": "a contact form.",
                "clarification_needed": False,
            },
            {
                "id": "REQ-004",
                "title": "Project deadline",
                "description": "Deadline is undecided.",
                "status": "UNCLEAR",
                "source_text": "I have not decided the deadline yet.",
                "clarification_needed": True,
            },
        ],
        "total_requirements": 4,
        "confirmed_count": 3,
        "unclear_count": 1,
        "missing_count": 0,
    }


def _clarifications_payload() -> dict[str, object]:
    return {
        "questions": [
            {
                "id": "CLR-001",
                "question": "What is your preferred target launch deadline?",
                "priority": "HIGH",
                "reason": "Needed to plan delivery milestones.",
                "related_requirement_ids": ["REQ-004"],
                "answered": False,
                "answer": None,
            }
        ],
        "total_questions": 1,
        "high_priority_count": 1,
        "medium_priority_count": 0,
        "low_priority_count": 0,
    }


def _brief_payload() -> dict[str, object]:
    return {
        "title": "Photography Business Portfolio Website",
        "summary": "Portfolio website featuring a photo gallery and contact form.",
        "objectives": ["Showcase client photography work online"],
        "scope_in": ["Portfolio website", "Photo gallery", "Contact form"],
        "scope_out": ["E-commerce storefront"],
        "target_users": ["Prospective photography clients"],
        "constraints": [],
        "assumptions": ["Pending confirmation: Project deadline is undecided."],
    }


def _deliverables_payload() -> dict[str, object]:
    return {
        "deliverables": [
            {
                "id": "DEL-001",
                "title": "Portfolio Website Foundation",
                "description": "Core portfolio layout and navigation.",
                "category": "Frontend",
                "completed": False,
                "related_requirement_ids": ["REQ-001"],
            },
            {
                "id": "DEL-002",
                "title": "Photo Gallery Module",
                "description": "Responsive gallery component.",
                "category": "Frontend",
                "completed": False,
                "related_requirement_ids": ["REQ-002"],
            },
            {
                "id": "DEL-003",
                "title": "Contact Form Integration",
                "description": "Validated visitor contact form.",
                "category": "Backend",
                "completed": False,
                "related_requirement_ids": ["REQ-003"],
            },
        ],
        "total_deliverables": 3,
    }


class TestPipelineOrchestrationUnit:
    """Unit tests for execution order, concurrency, and cross-artifact integrity."""

    @pytest.mark.anyio
    async def test_execution_order_parallelism_and_brief_passing(self) -> None:
        events: list[str] = []
        both_started = asyncio.Event()
        started_parallel = 0
        captured_deliverables_req: list[DeliverablesRequest] = []

        sample = _sample_text()
        analysis_obj = AnalysisResponse.model_validate(_analysis_payload(sample))
        clr_obj = ClarificationsResponse.model_validate(_clarifications_payload())
        brief_obj = ProjectBrief.model_validate(_brief_payload())
        deliv_obj = DeliverablesResponse.model_validate(_deliverables_payload())

        class FakeAnalyzer:
            async def analyze_request(self, request: ClientRequest) -> AnalysisResponse:
                events.append("analysis")
                return analysis_obj

        class FakeClarificationGen:
            async def generate_clarifications(
                self,
                analysis: AnalysisResponse,
            ) -> ClarificationsResponse:
                nonlocal started_parallel
                events.append("clarifications_start")
                started_parallel += 1
                if started_parallel == 2:
                    both_started.set()
                await asyncio.wait_for(both_started.wait(), timeout=1.0)
                events.append("clarifications_end")
                return clr_obj

        class FakeBriefGen:
            async def generate_brief(
                self,
                request: ProjectBriefRequest,
            ) -> ProjectBrief:
                nonlocal started_parallel
                events.append("brief_start")
                started_parallel += 1
                if started_parallel == 2:
                    both_started.set()
                await asyncio.wait_for(both_started.wait(), timeout=1.0)
                events.append("brief_end")
                return brief_obj

        class FakeDeliverablesGen:
            async def generate_deliverables(
                self,
                request: DeliverablesRequest,
            ) -> DeliverablesResponse:
                events.append("deliverables")
                captured_deliverables_req.append(request)
                return deliv_obj

        pipeline = PipelineService(
            analysis_service=AnalysisService(analyzer=FakeAnalyzer()),
            clarification_service=ClarificationService(generator=FakeClarificationGen()),
            brief_service=BriefService(generator=FakeBriefGen()),
            deliverables_service=DeliverablesService(generator=FakeDeliverablesGen()),
        )

        result = await pipeline.run_pipeline(
            ClientRequest(original_text=sample, project_context="Photography")
        )

        assert isinstance(result, BriefReadyPipelineResponse)
        assert events[0] == "analysis"
        assert events.index("brief_end") < events.index("deliverables")
        assert "clarifications_end" in events
        assert both_started.is_set()
        assert len(captured_deliverables_req) == 1
        assert captured_deliverables_req[0].project_brief == brief_obj
        assert captured_deliverables_req[0].analysis == analysis_obj

    @pytest.mark.anyio
    async def test_cross_artifact_validation_rejects_broken_integrity(self) -> None:
        sample = _sample_text()
        analysis_obj = AnalysisResponse.model_validate(_analysis_payload(sample))
        clr_obj = ClarificationsResponse.model_validate(_clarifications_payload())
        brief_obj = ProjectBrief.model_validate(_brief_payload())
        deliv_obj = DeliverablesResponse.model_validate(_deliverables_payload())

        # 1. Deliverable referencing unknown requirement ID
        bad_deliv = deliv_obj.model_copy(
            update={
                "deliverables": [
                    deliv_obj.deliverables[0].model_copy(
                        update={"related_requirement_ids": ["REQ-999"]}
                    )
                ],
                "total_deliverables": 1,
            }
        )
        with pytest.raises(AIProviderError, match="unknown requirement ID"):
            PipelineService._validate_cross_artifact_integrity(
                submitted_request=ClientRequest(original_text=sample),
                analysis=analysis_obj,
                clarifications=clr_obj.questions,
                brief=brief_obj,
                deliverables=bad_deliv.deliverables,
            )

        # 2. Deliverable violating brief.scope_out
        excluded_deliv = [
            DeliverableItem(
                id="DEL-009",
                title="E-commerce Storefront Setup",
                description="Full shopping cart.",
                category="Backend",
                completed=False,
                related_requirement_ids=["REQ-001"],
            )
        ]
        with pytest.raises(AIProviderError, match="excluded scope_out"):
            PipelineService._validate_cross_artifact_integrity(
                submitted_request=ClientRequest(original_text=sample),
                analysis=analysis_obj,
                clarifications=clr_obj.questions,
                brief=brief_obj,
                deliverables=excluded_deliv,
            )

        # 3. Clarification targeting CONFIRMED requirement
        bad_clr = [
            ClarificationQuestion(
                id="CLR-009",
                question="Confirm portfolio?",
                priority=ClarificationPriority.LOW,
                reason="Check.",
                related_requirement_ids=["REQ-001"],
                answered=False,
                answer=None,
            )
        ]
        with pytest.raises(AIProviderError, match="confirmed requirement"):
            PipelineService._validate_cross_artifact_integrity(
                submitted_request=ClientRequest(original_text=sample),
                analysis=analysis_obj,
                clarifications=bad_clr,
                brief=brief_obj,
                deliverables=deliv_obj.deliverables,
            )

        # 4. ProjectBrief promoting unresolved UNCLEAR requirement into scope_in
        bad_brief = brief_obj.model_copy(
            update={"scope_in": ["Portfolio website", "Project deadline"]}
        )
        with pytest.raises(AIProviderError, match="unresolved requirement into scope_in"):
            PipelineService._validate_cross_artifact_integrity(
                submitted_request=ClientRequest(original_text=sample),
                analysis=analysis_obj,
                clarifications=clr_obj.questions,
                brief=bad_brief,
                deliverables=deliv_obj.deliverables,
            )


class TestPipelineEndpointE2E:
    """API integration tests for POST /api/v1/generate with mocked Groq."""

    def test_missing_api_key_returns_503(self) -> None:
        with TestClient(create_application()) as test_client:
            resp = test_client.post(
                "/api/v1/generate",
                json={"original_text": _sample_text()},
            )
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

    def test_invalid_request_returns_422(self) -> None:
        with TestClient(create_application()) as test_client:
            resp_empty = test_client.post("/api/v1/generate", json={"original_text": "   "})
            resp_missing = test_client.post("/api/v1/generate", json={})

        assert resp_empty.status_code == 422
        assert resp_empty.json()["error"]["code"] == "VALIDATION_ERROR"
        assert resp_missing.status_code == 422
        assert resp_missing.json()["error"]["code"] == "VALIDATION_ERROR"

    def test_successful_complete_pipeline_reuses_client_and_closes_on_shutdown(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        sample = _sample_text()
        created_clients: list[SimpleNamespace] = []

        async def _route_groq_call(**kwargs: object) -> SimpleNamespace:
            schema_name = kwargs["response_format"]["json_schema"]["name"]
            if schema_name == "briefready_analysis_response":
                return _mock_completion(_analysis_payload(sample))
            if schema_name == "briefready_clarifications_response":
                return _mock_completion(_clarifications_payload())
            if schema_name == "briefready_project_brief":
                return _mock_completion(_brief_payload())
            if schema_name == "briefready_deliverables_response":
                return _mock_completion(_deliverables_payload())
            raise AssertionError(f"Unexpected schema_name: {schema_name}")

        def _client_factory(**kwargs: object) -> SimpleNamespace:
            mock_client = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(create=AsyncMock(side_effect=_route_groq_call))
                ),
                close=AsyncMock(),
            )
            created_clients.append(mock_client)
            return mock_client

        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_mock_pipeline_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", _client_factory)

        with TestClient(create_application()) as test_client:
            resp = test_client.post(
                "/api/v1/generate",
                headers={"Origin": "http://localhost:5173"},
                json={"original_text": sample, "project_context": "Photography business"},
            )
            openapi_resp = test_client.get("/openapi.json")

        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
        body = resp.json()
        assert set(body.keys()) == {"analysis", "clarifications", "brief", "deliverables"}
        assert body["analysis"]["original_request"] == sample
        assert body["analysis"]["total_requirements"] == 4
        assert len(body["clarifications"]) == 1
        assert body["clarifications"][0]["answered"] is False
        assert body["clarifications"][0]["answer"] is None
        assert body["brief"]["title"] == "Photography Business Portfolio Website"
        assert len(body["deliverables"]) == 3
        assert all(d["completed"] is False for d in body["deliverables"])

        # Reused a single AsyncGroq client and closed it cleanly on lifespan shutdown
        assert len(created_clients) == 1
        assert created_clients[0].chat.completions.create.await_count == 4
        assert created_clients[0].close.await_count == 1

        paths = openapi_resp.json()["paths"]
        assert "/api/v1/generate" in paths
        assert "/api/v1/analyze" in paths
        assert "/api/v1/clarifications" in paths
        assert "/api/v1/brief" in paths
        assert "/api/v1/deliverables" in paths
        assert "/health" in paths

    def test_confirmed_only_short_circuits_clarifications_without_extra_groq_call(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        sample = "I need a contact form."
        confirmed_analysis = {
            "original_request": sample,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Contact form",
                    "description": "Include a contact form.",
                    "status": "CONFIRMED",
                    "source_text": "I need a contact form.",
                    "clarification_needed": False,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        brief = {
            "title": "Contact Form Site",
            "summary": "Simple website with a contact form.",
            "objectives": ["Collect visitor inquiries"],
            "scope_in": ["Contact form"],
            "scope_out": [],
            "target_users": ["Website visitors"],
            "constraints": [],
            "assumptions": [],
        }
        deliverables = {
            "deliverables": [
                {
                    "id": "DEL-001",
                    "title": "Visitor Contact Form",
                    "description": "Form endpoint and UI.",
                    "category": "Backend",
                    "completed": False,
                    "related_requirement_ids": ["REQ-001"],
                }
            ],
            "total_deliverables": 1,
        }

        async def _route(**kwargs: object) -> SimpleNamespace:
            schema_name = kwargs["response_format"]["json_schema"]["name"]
            if schema_name == "briefready_analysis_response":
                return _mock_completion(confirmed_analysis)
            if schema_name == "briefready_project_brief":
                return _mock_completion(brief)
            if schema_name == "briefready_deliverables_response":
                return _mock_completion(deliverables)
            raise AssertionError(f"Should not call {schema_name}")

        mock_client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(side_effect=_route))),
            close=AsyncMock(),
        )
        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_mock_confirmed_only_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: mock_client)

        with TestClient(create_application()) as test_client:
            resp = test_client.post("/api/v1/generate", json={"original_text": sample})

        assert resp.status_code == 200
        body = resp.json()
        assert body["clarifications"] == []
        assert len(body["deliverables"]) == 1
        assert mock_client.chat.completions.create.await_count == 3

    def test_zero_confirmed_requirements_produces_empty_scope_and_deliverables(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        sample = "I want a fast modern website."
        unclear_analysis = {
            "original_request": sample,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Modern Website",
                    "description": "Speed and modern design criteria unclear.",
                    "status": "UNCLEAR",
                    "source_text": "fast modern website",
                    "clarification_needed": True,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 0,
            "unclear_count": 1,
            "missing_count": 0,
        }
        clarifications = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "What specific pages and performance targets do you expect?",
                    "priority": "HIGH",
                    "reason": "Defines initial scope.",
                    "related_requirement_ids": ["REQ-001"],
                    "answered": False,
                    "answer": None,
                }
            ],
            "total_questions": 1,
            "high_priority_count": 1,
            "medium_priority_count": 0,
            "low_priority_count": 0,
        }
        brief = {
            "title": "Website Discovery Brief",
            "summary": "Initial brief pending clarification on scope and performance targets.",
            "objectives": ["Clarify website requirements"],
            "scope_in": [],
            "scope_out": [],
            "target_users": [],
            "constraints": [],
            "assumptions": ["Pending confirmation: Website features and speed targets."],
        }

        async def _route(**kwargs: object) -> SimpleNamespace:
            schema_name = kwargs["response_format"]["json_schema"]["name"]
            if schema_name == "briefready_analysis_response":
                return _mock_completion(unclear_analysis)
            if schema_name == "briefready_clarifications_response":
                return _mock_completion(clarifications)
            if schema_name == "briefready_project_brief":
                return _mock_completion(brief)
            raise AssertionError(f"Deliverables should short-circuit, not call {schema_name}")

        mock_client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(side_effect=_route))),
            close=AsyncMock(),
        )
        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_mock_zero_confirmed_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: mock_client)

        with TestClient(create_application()) as test_client:
            resp = test_client.post("/api/v1/generate", json={"original_text": sample})

        assert resp.status_code == 200
        body = resp.json()
        assert body["brief"]["scope_in"] == []
        assert body["deliverables"] == []
        assert len(body["clarifications"]) == 1
        assert mock_client.chat.completions.create.await_count == 3

    def test_provider_failure_and_malformed_output_return_safe_errors(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        rate_limit_exc = groq.RateLimitError(
            "429 rate limit",
            response=httpx.Response(429, request=req),
            body=None,
        )
        mock_429 = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(side_effect=rate_limit_exc))),
            close=AsyncMock(),
        )
        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_mock_err_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: mock_429)

        with TestClient(create_application()) as test_client:
            resp_429 = test_client.post("/api/v1/generate", json={"original_text": _sample_text()})
        assert resp_429.status_code == 429
        assert resp_429.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"

        analysis_service_module.clear_cached_analyzers()
        bad_json = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=AsyncMock(
                        return_value=SimpleNamespace(
                            choices=[SimpleNamespace(message=SimpleNamespace(content="{bad-json"))]
                        )
                    )
                )
            ),
            close=AsyncMock(),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: bad_json)
        with TestClient(create_application()) as test_client:
            resp_502 = test_client.post("/api/v1/generate", json={"original_text": _sample_text()})
        assert resp_502.status_code == 502
        assert resp_502.json()["error"]["code"] == "AI_PROVIDER_ERROR"
