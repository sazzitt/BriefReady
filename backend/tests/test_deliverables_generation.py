"""Automated mocked tests for Task 3.8 deliverables checklist generation."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import groq
import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core.exceptions import (
    AIProviderError,
    AIProviderTimeoutError,
    RateLimitExceededError,
    ServiceUnavailableError,
)
from app.main import create_application
from app.schemas.analysis import AnalysisResponse
from app.schemas.generation import DeliverablesRequest, DeliverablesResponse
from app.schemas.output_models import DeliverableItem, ProjectBrief
from app.schemas.requirement import Requirement, RequirementStatus
from app.services import analysis_service as analysis_service_module
from app.services.deliverables_service import DeliverablesService
from app.services.groq_analyzer import DELIVERABLES_SYSTEM_PROMPT, GroqAIAnalyzer


def _mock_httpx_response(status_code: int) -> httpx.Response:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return httpx.Response(status_code=status_code, request=request)


def _mock_groq_client(return_or_exc: object) -> SimpleNamespace:
    if isinstance(return_or_exc, Exception):
        create_mock = AsyncMock(side_effect=return_or_exc)
    else:
        completion = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=json.dumps(return_or_exc))
                )
            ]
        )
        create_mock = AsyncMock(return_value=completion)
    return SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create_mock)),
        close=AsyncMock(),
    )


def _sample_analysis() -> AnalysisResponse:
    return AnalysisResponse(
        original_request=(
            "I need a portfolio website with a photo gallery and a contact form. "
            "I may need payment integration."
        ),
        requirements=[
            Requirement(
                id="REQ-001",
                title="Photo gallery",
                description="Include a gallery to display photographs.",
                status=RequirementStatus.CONFIRMED,
                source_text="a photo gallery",
                clarification_needed=False,
            ),
            Requirement(
                id="REQ-002",
                title="Contact form",
                description="Include a visitor contact form.",
                status=RequirementStatus.CONFIRMED,
                source_text="a contact form.",
                clarification_needed=False,
            ),
            Requirement(
                id="REQ-003",
                title="Payment integration",
                description="Tentative online payment capability.",
                status=RequirementStatus.UNCLEAR,
                source_text="I may need payment integration.",
                clarification_needed=True,
            ),
            Requirement(
                id="REQ-004",
                title="Hosting provision",
                description="Hosting setup was omitted.",
                status=RequirementStatus.MISSING,
                source_text=None,
                clarification_needed=True,
            ),
        ],
        total_requirements=4,
        confirmed_count=2,
        unclear_count=1,
        missing_count=1,
    )


def _sample_project_brief() -> ProjectBrief:
    return ProjectBrief(
        title="Photography Portfolio Website",
        summary="Portfolio website with photo gallery and visitor contact form.",
        objectives=["Showcase photography portfolio"],
        scope_in=["Photo gallery", "Contact form"],
        scope_out=["Native mobile app", "Blog publishing system"],
        target_users=["Prospective photography clients"],
        constraints=[],
        assumptions=[
            "Pending confirmation: Payment integration is tentative.",
            "Pending confirmation: Hosting provision must be clarified.",
        ],
    )


def _valid_deliverables_payload() -> dict[str, object]:
    return {
        "deliverables": [
            {
                "id": "DEL-001",
                "title": "Photo Gallery Module",
                "description": "Responsive gallery component displaying portfolio photographs.",
                "category": "Frontend",
                "completed": False,
                "related_requirement_ids": ["REQ-001"],
            },
            {
                "id": "DEL-002",
                "title": "Visitor Contact Form",
                "description": "Validated contact form endpoint and submission handling.",
                "category": "Backend",
                "completed": False,
                "related_requirement_ids": ["REQ-002"],
            },
        ],
        "total_deliverables": 2,
    }


class TestDeliverablesSchemas:
    """Tests for DeliverablesRequest and DeliverablesResponse validation."""

    def test_valid_deliverables_response_and_count_mismatch_rejection(self) -> None:
        item = DeliverableItem(
            id="DEL-001",
            title="Photo Gallery",
            description="Responsive portfolio photo gallery.",
            category="Frontend",
            related_requirement_ids=["REQ-001"],
        )
        valid = DeliverablesResponse(deliverables=[item], total_deliverables=1)
        assert valid.total_deliverables == 1

        with pytest.raises(ValidationError, match="Inconsistent deliverable count"):
            DeliverablesResponse(deliverables=[item], total_deliverables=2)

        with pytest.raises(ValidationError):
            DeliverablesResponse(deliverables=[item], total_deliverables=-1)


class TestGroqDeliverablesGenerator:
    """Unit tests for GroqAIAnalyzer.generate_deliverables and validation guards."""

    @pytest.mark.anyio
    async def test_successful_generation_without_project_brief(self) -> None:
        analysis = _sample_analysis()
        mock_client = _mock_groq_client(_valid_deliverables_payload())
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_del_key", client=mock_client)

        result = await analyzer.generate_deliverables(
            DeliverablesRequest(analysis=analysis, project_brief=None)
        )

        assert result.total_deliverables == 2
        assert result.deliverables[0].related_requirement_ids == ["REQ-001"]
        assert result.deliverables[1].related_requirement_ids == ["REQ-002"]
        assert all(d.completed is False for d in result.deliverables)

        call_kwargs = mock_client.chat.completions.create.await_args.kwargs
        assert call_kwargs["messages"][0]["content"] == DELIVERABLES_SYSTEM_PROMPT
        assert call_kwargs["response_format"]["type"] == "json_schema"
        assert call_kwargs["response_format"]["json_schema"]["strict"] is True
        assert "PROJECT_BRIEF_ALIGNMENT" not in call_kwargs["messages"][1]["content"]

    @pytest.mark.anyio
    async def test_successful_generation_with_project_brief_alignment(self) -> None:
        analysis = _sample_analysis()
        brief = _sample_project_brief()
        mock_client = _mock_groq_client(_valid_deliverables_payload())
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_del_key", client=mock_client)

        result = await analyzer.generate_deliverables(
            DeliverablesRequest(analysis=analysis, project_brief=brief)
        )
        assert result.total_deliverables == 2

        user_prompt = mock_client.chat.completions.create.await_args.kwargs["messages"][1]["content"]
        assert "PROJECT_BRIEF_ALIGNMENT" in user_prompt
        assert "Native mobile app" in user_prompt

    @pytest.mark.anyio
    async def test_enforces_completed_false_deterministically(self) -> None:
        payload = _valid_deliverables_payload()
        payload["deliverables"][0]["completed"] = True
        payload["deliverables"][1]["completed"] = True

        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_del_key",
            client=_mock_groq_client(payload),
        )
        result = await analyzer.generate_deliverables(
            DeliverablesRequest(analysis=_sample_analysis())
        )
        assert all(d.completed is False for d in result.deliverables)

    @pytest.mark.anyio
    async def test_deduplicates_duplicate_deliverables_and_recomputes_total(self) -> None:
        payload = {
            "deliverables": [
                {
                    "id": "DEL-001",
                    "title": "Photo Gallery Module",
                    "description": "Responsive gallery displaying portfolio photos.",
                    "category": "Frontend",
                    "completed": True,
                    "related_requirement_ids": ["REQ-001"],
                },
                {
                    "id": "DEL-002",
                    "title": "  photo   gallery module ",
                    "description": "Duplicate gallery item.",
                    "category": "Frontend",
                    "completed": False,
                    "related_requirement_ids": ["REQ-002"],
                },
                {
                    "id": "DEL-003",
                    "title": "Visitor Contact Form",
                    "description": "Inquiry form for clients.",
                    "category": "Backend",
                    "completed": False,
                    "related_requirement_ids": ["REQ-002"],
                },
            ],
            "total_deliverables": 3,
        }
        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_del_key",
            client=_mock_groq_client(payload),
        )
        result = await analyzer.generate_deliverables(
            DeliverablesRequest(analysis=_sample_analysis())
        )

        assert result.total_deliverables == 2
        assert len(result.deliverables) == 2
        assert result.deliverables[0].related_requirement_ids == ["REQ-001", "REQ-002"]
        assert all(d.completed is False for d in result.deliverables)

    @pytest.mark.anyio
    async def test_rejects_hallucinated_and_empty_requirement_ids(self) -> None:
        hallucinated = _valid_deliverables_payload()
        hallucinated["deliverables"][0]["related_requirement_ids"] = ["REQ-999"]
        analyzer_hallucinated = GroqAIAnalyzer(
            api_key="gsk_mock_del_key",
            client=_mock_groq_client(hallucinated),
        )
        with pytest.raises(AIProviderError, match="unknown requirement ID"):
            await analyzer_hallucinated.generate_deliverables(
                DeliverablesRequest(analysis=_sample_analysis())
            )

        empty_links = _valid_deliverables_payload()
        empty_links["deliverables"][0]["related_requirement_ids"] = []
        analyzer_empty = GroqAIAnalyzer(
            api_key="gsk_mock_del_key",
            client=_mock_groq_client(empty_links),
        )
        with pytest.raises(AIProviderError, match="without requirement references"):
            await analyzer_empty.generate_deliverables(
                DeliverablesRequest(analysis=_sample_analysis())
            )

    @pytest.mark.anyio
    async def test_rejects_unconfirmed_unclear_and_missing_requirement_deliverables(self) -> None:
        unclear_only = {
            "deliverables": [
                {
                    "id": "DEL-001",
                    "title": "Payment Checkout",
                    "description": "Build payment checkout flow.",
                    "category": "Backend",
                    "completed": False,
                    "related_requirement_ids": ["REQ-003"],
                }
            ],
            "total_deliverables": 1,
        }
        analyzer_unclear = GroqAIAnalyzer(
            api_key="gsk_mock_del_key",
            client=_mock_groq_client(unclear_only),
        )
        with pytest.raises(AIProviderError, match="unconfirmed requirements"):
            await analyzer_unclear.generate_deliverables(
                DeliverablesRequest(analysis=_sample_analysis())
            )

        missing_linked = {
            "deliverables": [
                {
                    "id": "DEL-001",
                    "title": "Cloud Hosting Setup",
                    "description": "Provision cloud servers.",
                    "category": "DevOps",
                    "completed": False,
                    "related_requirement_ids": ["REQ-001", "REQ-004"],
                }
            ],
            "total_deliverables": 1,
        }
        analyzer_missing = GroqAIAnalyzer(
            api_key="gsk_mock_del_key",
            client=_mock_groq_client(missing_linked),
        )
        with pytest.raises(AIProviderError, match="unconfirmed missing requirement"):
            await analyzer_missing.generate_deliverables(
                DeliverablesRequest(analysis=_sample_analysis())
            )

    @pytest.mark.anyio
    async def test_short_circuits_when_no_confirmed_requirements_or_brief_scope(self) -> None:
        unconfirmed_only = AnalysisResponse(
            original_request="I want a fast site.",
            requirements=[
                Requirement(
                    id="REQ-001",
                    title="Fast site",
                    description="Speed target unclear.",
                    status=RequirementStatus.UNCLEAR,
                    source_text="fast site",
                    clarification_needed=True,
                )
            ],
            total_requirements=1,
            confirmed_count=0,
            unclear_count=1,
            missing_count=0,
        )
        mock_client = _mock_groq_client({})
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_del_key", client=mock_client)

        result = await analyzer.generate_deliverables(
            DeliverablesRequest(analysis=unconfirmed_only)
        )
        assert result.deliverables == []
        assert result.total_deliverables == 0
        mock_client.chat.completions.create.assert_not_awaited()

    @pytest.mark.anyio
    async def test_rejects_deliverable_matching_project_brief_scope_out(self) -> None:
        excluded_payload = {
            "deliverables": [
                {
                    "id": "DEL-001",
                    "title": "Native Mobile App Build",
                    "description": "Build iOS and Android native mobile app.",
                    "category": "Mobile",
                    "completed": False,
                    "related_requirement_ids": ["REQ-001"],
                }
            ],
            "total_deliverables": 1,
        }
        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_del_key",
            client=_mock_groq_client(excluded_payload),
        )
        with pytest.raises(AIProviderError, match="explicitly excluded scope"):
            await analyzer.generate_deliverables(
                DeliverablesRequest(
                    analysis=_sample_analysis(),
                    project_brief=_sample_project_brief(),
                )
            )

    @pytest.mark.anyio
    async def test_rejects_malformed_json_and_invalid_pydantic_response(self) -> None:
        bad_json_client = SimpleNamespace(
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
        analyzer_bad_json = GroqAIAnalyzer(api_key="gsk_mock_del_key", client=bad_json_client)
        with pytest.raises(AIProviderError, match="invalid JSON"):
            await analyzer_bad_json.generate_deliverables(
                DeliverablesRequest(analysis=_sample_analysis())
            )

        bad_schema = _valid_deliverables_payload()
        bad_schema["total_deliverables"] = 99
        analyzer_bad_schema = GroqAIAnalyzer(
            api_key="gsk_mock_del_key",
            client=_mock_groq_client(bad_schema),
        )
        with pytest.raises(AIProviderError, match="deliverables schema validation"):
            await analyzer_bad_schema.generate_deliverables(
                DeliverablesRequest(analysis=_sample_analysis())
            )

    @pytest.mark.anyio
    async def test_provider_errors_mapped_safely_without_leaking_secrets(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        analysis = _sample_analysis()
        secret = "gsk_deliverables_secret_999"

        cases: list[tuple[Exception, type[Exception], int]] = [
            (
                groq.AuthenticationError(
                    f"Bad key {secret}",
                    response=_mock_httpx_response(401),
                    body=None,
                ),
                ServiceUnavailableError,
                503,
            ),
            (
                groq.RateLimitError(
                    "429 rate limit",
                    response=_mock_httpx_response(429),
                    body=None,
                ),
                RateLimitExceededError,
                429,
            ),
            (
                groq.APITimeoutError(
                    request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
                ),
                AIProviderTimeoutError,
                504,
            ),
            (
                groq.APIConnectionError(
                    message="Connection failed",
                    request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions"),
                ),
                ServiceUnavailableError,
                503,
            ),
        ]

        for exc, expected_cls, expected_status in cases:
            analyzer = GroqAIAnalyzer(api_key=secret, client=_mock_groq_client(exc))
            with caplog.at_level(logging.ERROR):
                with pytest.raises(expected_cls) as caught:
                    await analyzer.generate_deliverables(DeliverablesRequest(analysis=analysis))
            assert getattr(caught.value, "status_code") == expected_status
            assert secret not in str(caught.value)

        assert secret not in caplog.text
        assert analysis.original_request not in caplog.text


class TestDeliverablesEndpointAndService:
    """API and service-layer tests for POST /api/v1/deliverables."""

    @pytest.mark.anyio
    async def test_service_raises_503_when_generator_unconfigured(self) -> None:
        service = DeliverablesService(generator=None)
        with pytest.raises(ServiceUnavailableError) as caught:
            await service.generate_deliverables(DeliverablesRequest(analysis=_sample_analysis()))
        assert caught.value.status_code == 503

    def test_endpoint_returns_503_when_api_key_missing(self) -> None:
        with TestClient(create_application()) as test_client:
            resp = test_client.post(
                "/api/v1/deliverables",
                json={"analysis": _sample_analysis().model_dump()},
            )
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

    def test_endpoint_rejects_invalid_payload_with_422(self) -> None:
        bad_analysis = _sample_analysis().model_dump()
        bad_analysis["total_requirements"] = 99

        with TestClient(create_application()) as test_client:
            resp_empty = test_client.post("/api/v1/deliverables", json={})
            resp_bad_analysis = test_client.post(
                "/api/v1/deliverables",
                json={"analysis": bad_analysis},
            )

        assert resp_empty.status_code == 422
        assert resp_empty.json()["error"]["code"] == "VALIDATION_ERROR"
        assert resp_bad_analysis.status_code == 422
        assert resp_bad_analysis.json()["error"]["code"] == "VALIDATION_ERROR"

    def test_endpoint_returns_200_with_cors_and_openapi_registration(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        payload = _valid_deliverables_payload()
        payload["deliverables"][0]["completed"] = True
        mock_client = _mock_groq_client(payload)

        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_mock_deliverables_e2e_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: mock_client)

        with TestClient(create_application()) as test_client:
            resp = test_client.post(
                "/api/v1/deliverables",
                headers={"Origin": "http://localhost:5173"},
                json={
                    "analysis": _sample_analysis().model_dump(),
                    "project_brief": _sample_project_brief().model_dump(),
                },
            )
            openapi_resp = test_client.get("/openapi.json")

        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
        body = resp.json()
        assert body["total_deliverables"] == 2
        assert len(body["deliverables"]) == 2
        assert all(d["completed"] is False for d in body["deliverables"])

        paths = openapi_resp.json()["paths"]
        assert "/api/v1/deliverables" in paths
        assert "/api/v1/brief" in paths
        assert "/api/v1/clarifications" in paths
        assert "/api/v1/analyze" in paths
