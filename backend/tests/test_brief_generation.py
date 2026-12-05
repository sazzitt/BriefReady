"""Automated mocked tests for Task 3.7 ProjectBrief generation."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import groq
import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.exceptions import (
    AIProviderError,
    AIProviderTimeoutError,
    RateLimitExceededError,
    ServiceUnavailableError,
)
from app.main import create_application
from app.schemas.analysis import AnalysisResponse
from app.schemas.generation import ProjectBriefRequest
from app.schemas.output_models import ClarificationPriority, ClarificationQuestion, ProjectBrief
from app.schemas.requirement import Requirement, RequirementStatus
from app.services import analysis_service as analysis_service_module
from app.services.brief_service import BriefService
from app.services.groq_analyzer import PROJECT_BRIEF_SYSTEM_PROMPT, GroqAIAnalyzer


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
            "I need a portfolio website with a contact form. "
            "I may need payment integration. "
            "I have not decided the deadline yet."
        ),
        requirements=[
            Requirement(
                id="REQ-001",
                title="Portfolio website",
                description="Showcase photography work in a portfolio website.",
                status=RequirementStatus.CONFIRMED,
                source_text="I need a portfolio website",
                clarification_needed=False,
            ),
            Requirement(
                id="REQ-002",
                title="Contact form",
                description="Visitor inquiry contact form.",
                status=RequirementStatus.CONFIRMED,
                source_text="with a contact form.",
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
                title="Project deadline",
                description="Target delivery deadline is undecided.",
                status=RequirementStatus.UNCLEAR,
                source_text="I have not decided the deadline yet.",
                clarification_needed=True,
            ),
            Requirement(
                id="REQ-005",
                title="Hosting provision",
                description="Hosting setup was not mentioned.",
                status=RequirementStatus.MISSING,
                source_text=None,
                clarification_needed=True,
            ),
        ],
        total_requirements=5,
        confirmed_count=2,
        unclear_count=2,
        missing_count=1,
    )


def _sample_valid_brief_dict() -> dict[str, object]:
    return {
        "title": "Photography Portfolio Website",
        "summary": "A portfolio website featuring a visitor contact form while keeping payment and hosting pending confirmation.",
        "objectives": ["Showcase client photography work online"],
        "scope_in": ["Portfolio website", "Contact form"],
        "scope_out": [],
        "target_users": ["Prospective photography clients"],
        "constraints": [],
        "assumptions": [
            "Pending confirmation: Payment integration is tentative.",
            "Pending confirmation: Project deadline has not been decided.",
            "Pending confirmation: Hosting provision must be clarified.",
        ],
    }


class TestGroqBriefGenerator:
    """Unit tests for GroqAIAnalyzer.generate_brief and grounding guards."""

    @pytest.mark.anyio
    async def test_successful_brief_generation_with_confirmed_scope_and_assumptions(self) -> None:
        analysis = _sample_analysis()
        mock_client = _mock_groq_client(_sample_valid_brief_dict())
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_brief_key", client=mock_client)

        request = ProjectBriefRequest(
            analysis=analysis,
            project_context="Independent wedding & portrait photographer",
        )
        brief = await analyzer.generate_brief(request)

        assert isinstance(brief, ProjectBrief)
        assert brief.title == "Photography Portfolio Website"
        assert "Portfolio website" in brief.scope_in
        assert "Contact form" in brief.scope_in
        assert len(brief.assumptions) == 3

        call_kwargs = mock_client.chat.completions.create.await_args.kwargs
        assert call_kwargs["messages"][0]["content"] == PROJECT_BRIEF_SYSTEM_PROMPT
        assert call_kwargs["response_format"]["type"] == "json_schema"
        assert call_kwargs["response_format"]["json_schema"]["strict"] is True
        user_prompt = call_kwargs["messages"][1]["content"]
        assert "CONFIRMED_REQUIREMENTS" in user_prompt
        assert "UNRESOLVED_REQUIREMENTS" in user_prompt
        assert "PROJECT_CONTEXT:\nIndependent wedding & portrait photographer" in user_prompt

    @pytest.mark.anyio
    async def test_answered_clarification_resolves_requirement_into_scope(self) -> None:
        analysis = _sample_analysis()
        answered_clr = ClarificationQuestion(
            id="CLR-001",
            question="Do you want online payment integration included?",
            priority=ClarificationPriority.HIGH,
            reason="Determines payment gateway scope.",
            related_requirement_ids=["REQ-003"],
            answered=True,
            answer="Yes, include Razorpay checkout for print purchases.",
        )
        brief_with_resolved = _sample_valid_brief_dict()
        brief_with_resolved["scope_in"] = [
            "Portfolio website",
            "Contact form",
            "Payment integration via Razorpay",
        ]
        mock_client = _mock_groq_client(brief_with_resolved)
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_brief_key", client=mock_client)

        brief = await analyzer.generate_brief(
            ProjectBriefRequest(analysis=analysis, clarifications=[answered_clr])
        )
        assert "Payment integration via Razorpay" in brief.scope_in

        user_prompt = mock_client.chat.completions.create.await_args.kwargs["messages"][1]["content"]
        assert "ANSWERED_CLIENT_CLARIFICATIONS" in user_prompt
        assert "REQUIREMENTS_RESOLVED_BY_CLARIFICATIONS" in user_prompt
        assert "Yes, include Razorpay checkout for print purchases." in user_prompt

    @pytest.mark.anyio
    async def test_unanswered_clarifications_do_not_resolve_uncertainties(self) -> None:
        analysis = _sample_analysis()
        unanswered_clr = ClarificationQuestion(
            id="CLR-001",
            question="Do you want payment integration?",
            priority=ClarificationPriority.HIGH,
            reason="Payment scope.",
            related_requirement_ids=["REQ-003"],
            answered=False,
            answer=None,
        )
        empty_answer_clr = ClarificationQuestion(
            id="CLR-002",
            question="Who manages hosting?",
            priority=ClarificationPriority.MEDIUM,
            reason="Hosting scope.",
            related_requirement_ids=["REQ-005"],
            answered=True,
            answer="   ",
        )
        mock_client = _mock_groq_client(_sample_valid_brief_dict())
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_brief_key", client=mock_client)

        await analyzer.generate_brief(
            ProjectBriefRequest(
                analysis=analysis,
                clarifications=[unanswered_clr, empty_answer_clr],
            )
        )

        user_prompt = mock_client.chat.completions.create.await_args.kwargs["messages"][1]["content"]
        assert "ANSWERED_CLIENT_CLARIFICATIONS" not in user_prompt
        assert "REQUIREMENTS_RESOLVED_BY_CLARIFICATIONS" not in user_prompt

    @pytest.mark.anyio
    async def test_rejects_unclear_requirement_promoted_into_confirmed_scope(self) -> None:
        analysis = _sample_analysis()
        leaked_brief = _sample_valid_brief_dict()
        leaked_brief["scope_in"] = ["Portfolio website", "Payment integration"]

        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_brief_key",
            client=_mock_groq_client(leaked_brief),
        )
        with pytest.raises(AIProviderError, match="unresolved requirement in confirmed scope"):
            await analyzer.generate_brief(ProjectBriefRequest(analysis=analysis))

    @pytest.mark.anyio
    async def test_rejects_missing_requirement_promoted_into_confirmed_scope(self) -> None:
        analysis = _sample_analysis()
        leaked_brief = _sample_valid_brief_dict()
        leaked_brief["scope_in"] = ["Portfolio website", "Managed Hosting provision"]

        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_brief_key",
            client=_mock_groq_client(leaked_brief),
        )
        with pytest.raises(AIProviderError, match="unresolved requirement in confirmed scope"):
            await analyzer.generate_brief(ProjectBriefRequest(analysis=analysis))

    @pytest.mark.anyio
    async def test_rejects_scope_in_when_zero_confirmed_and_zero_answered_clarifications(self) -> None:
        unclear_only_analysis = AnalysisResponse(
            original_request="I want a fast modern website.",
            requirements=[
                Requirement(
                    id="REQ-001",
                    title="Visual Polish",
                    description="Modern design expectations are vague.",
                    status=RequirementStatus.UNCLEAR,
                    source_text="fast modern website",
                    clarification_needed=True,
                )
            ],
            total_requirements=1,
            confirmed_count=0,
            unclear_count=1,
            missing_count=0,
        )
        hallucinated_brief = _sample_valid_brief_dict()
        hallucinated_brief["scope_in"] = ["Full-stack web portal with login"]

        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_brief_key",
            client=_mock_groq_client(hallucinated_brief),
        )
        with pytest.raises(AIProviderError, match="unconfirmed items in confirmed project scope"):
            await analyzer.generate_brief(ProjectBriefRequest(analysis=unclear_only_analysis))

    @pytest.mark.anyio
    async def test_rejects_contradictory_scope_in_and_scope_out(self) -> None:
        analysis = _sample_analysis()
        contradictory = _sample_valid_brief_dict()
        contradictory["scope_in"] = ["Portfolio website", "Contact form"]
        contradictory["scope_out"] = ["  contact form  "]

        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_brief_key",
            client=_mock_groq_client(contradictory),
        )
        with pytest.raises(AIProviderError, match="contradictory scope_in and scope_out"):
            await analyzer.generate_brief(ProjectBriefRequest(analysis=analysis))

    @pytest.mark.anyio
    async def test_rejects_empty_whitespace_fields_malformed_json_and_invalid_schema(self) -> None:
        analysis = _sample_analysis()

        empty_title_brief = _sample_valid_brief_dict()
        empty_title_brief["title"] = "   "
        analyzer_empty = GroqAIAnalyzer(
            api_key="gsk_mock_brief_key",
            client=_mock_groq_client(empty_title_brief),
        )
        with pytest.raises(AIProviderError, match="project brief schema validation"):
            await analyzer_empty.generate_brief(ProjectBriefRequest(analysis=analysis))

        empty_list_item_brief = _sample_valid_brief_dict()
        empty_list_item_brief["scope_in"] = ["Portfolio website", "   "]
        analyzer_empty_item = GroqAIAnalyzer(
            api_key="gsk_mock_brief_key",
            client=_mock_groq_client(empty_list_item_brief),
        )
        with pytest.raises(AIProviderError, match="project brief schema validation"):
            await analyzer_empty_item.generate_brief(ProjectBriefRequest(analysis=analysis))

        bad_json_client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=AsyncMock(
                        return_value=SimpleNamespace(
                            choices=[SimpleNamespace(message=SimpleNamespace(content="not-json"))]
                        )
                    )
                )
            ),
            close=AsyncMock(),
        )
        analyzer_bad_json = GroqAIAnalyzer(api_key="gsk_mock_brief_key", client=bad_json_client)
        with pytest.raises(AIProviderError, match="invalid JSON"):
            await analyzer_bad_json.generate_brief(ProjectBriefRequest(analysis=analysis))

    @pytest.mark.anyio
    async def test_provider_errors_mapped_safely_without_leaking_secrets(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        analysis = _sample_analysis()
        secret = "gsk_brief_secret_999"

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
                    await analyzer.generate_brief(ProjectBriefRequest(analysis=analysis))
            assert getattr(caught.value, "status_code") == expected_status
            assert secret not in str(caught.value)

        assert secret not in caplog.text
        assert analysis.original_request not in caplog.text


class TestBriefEndpointAndService:
    """API and service-layer tests for POST /api/v1/brief."""

    @pytest.mark.anyio
    async def test_service_raises_503_when_generator_unconfigured(self) -> None:
        service = BriefService(generator=None)
        with pytest.raises(ServiceUnavailableError) as caught:
            await service.generate_brief(ProjectBriefRequest(analysis=_sample_analysis()))
        assert caught.value.status_code == 503

    def test_endpoint_returns_503_when_api_key_missing(self) -> None:
        with TestClient(create_application()) as test_client:
            resp = test_client.post(
                "/api/v1/brief",
                json={"analysis": _sample_analysis().model_dump()},
            )
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

    def test_endpoint_rejects_invalid_payload_with_422(self) -> None:
        bad_analysis = _sample_analysis().model_dump()
        bad_analysis["confirmed_count"] = 99

        with TestClient(create_application()) as test_client:
            resp_empty = test_client.post("/api/v1/brief", json={})
            resp_bad_analysis = test_client.post(
                "/api/v1/brief",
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
        mock_client = _mock_groq_client(_sample_valid_brief_dict())
        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_mock_brief_e2e_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: mock_client)

        with TestClient(create_application()) as test_client:
            resp = test_client.post(
                "/api/v1/brief",
                headers={"Origin": "http://localhost:5173"},
                json={"analysis": _sample_analysis().model_dump()},
            )
            openapi_resp = test_client.get("/openapi.json")

        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
        body = resp.json()
        assert set(body.keys()) == {
            "title",
            "summary",
            "objectives",
            "scope_in",
            "scope_out",
            "target_users",
            "constraints",
            "assumptions",
        }
        assert body["title"] == "Photography Portfolio Website"

        paths = openapi_resp.json()["paths"]
        assert "/api/v1/brief" in paths
        assert "/api/v1/clarifications" in paths
        assert "/api/v1/analyze" in paths
