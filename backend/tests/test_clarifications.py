"""Automated mocked tests for Task 3.6 clarification questions generation."""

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
from app.schemas.generation import ClarificationsRequest, ClarificationsResponse
from app.schemas.output_models import ClarificationPriority, ClarificationQuestion
from app.schemas.requirement import Requirement, RequirementStatus
from app.services import analysis_service as analysis_service_module
from app.services.clarification_service import ClarificationService
from app.services.groq_analyzer import CLARIFICATIONS_SYSTEM_PROMPT, GroqAIAnalyzer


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


def _sample_mixed_analysis() -> AnalysisResponse:
    return AnalysisResponse(
        original_request=(
            "I need a portfolio website with a contact form. "
            "My budget is around ₹25,000. I want a modern look."
        ),
        requirements=[
            Requirement(
                id="REQ-001",
                title="Contact form",
                description="Include a visitor contact form.",
                status=RequirementStatus.CONFIRMED,
                source_text="a contact form",
                clarification_needed=False,
            ),
            Requirement(
                id="REQ-002",
                title="Budget",
                description="Approximate budget around ₹25,000.",
                status=RequirementStatus.UNCLEAR,
                source_text="My budget is around ₹25,000.",
                clarification_needed=True,
            ),
            Requirement(
                id="REQ-003",
                title="Visual style",
                description="Modern look lacks concrete design references.",
                status=RequirementStatus.UNCLEAR,
                source_text="I want a modern look.",
                clarification_needed=True,
            ),
            Requirement(
                id="REQ-004",
                title="Project deadline",
                description="Target delivery deadline was omitted.",
                status=RequirementStatus.MISSING,
                source_text=None,
                clarification_needed=True,
            ),
        ],
        total_requirements=4,
        confirmed_count=1,
        unclear_count=2,
        missing_count=1,
    )


def _confirmed_only_analysis() -> AnalysisResponse:
    return AnalysisResponse(
        original_request="Build a static landing page with a contact form.",
        requirements=[
            Requirement(
                id="REQ-001",
                title="Landing page",
                description="Static landing page.",
                status=RequirementStatus.CONFIRMED,
                source_text="Build a static landing page",
                clarification_needed=False,
            ),
            Requirement(
                id="REQ-002",
                title="Contact form",
                description="Visitor contact form.",
                status=RequirementStatus.CONFIRMED,
                source_text="a contact form.",
                clarification_needed=False,
            ),
        ],
        total_requirements=2,
        confirmed_count=2,
        unclear_count=0,
        missing_count=0,
    )


class TestClarificationsSchemas:
    """Tests for ClarificationsRequest and ClarificationsResponse validation."""

    def test_valid_clarifications_response_with_all_priorities(self) -> None:
        resp = ClarificationsResponse(
            questions=[
                ClarificationQuestion(
                    id="CLR-001",
                    question="What is your target launch deadline?",
                    priority=ClarificationPriority.HIGH,
                    reason="Sets delivery timeline.",
                    related_requirement_ids=["REQ-004"],
                ),
                ClarificationQuestion(
                    id="CLR-002",
                    question="Is ₹25,000 a strict ceiling or flexible?",
                    priority=ClarificationPriority.MEDIUM,
                    reason="Guides scope allocation.",
                    related_requirement_ids=["REQ-002"],
                ),
                ClarificationQuestion(
                    id="CLR-003",
                    question="Can you share 2-3 design reference websites?",
                    priority=ClarificationPriority.LOW,
                    reason="Clarifies aesthetic preferences.",
                    related_requirement_ids=["REQ-003"],
                ),
            ],
            total_questions=3,
            high_priority_count=1,
            medium_priority_count=1,
            low_priority_count=1,
        )
        assert resp.total_questions == 3

    @pytest.mark.parametrize(
        "bad_counts",
        [
            {"total_questions": 2, "high_priority_count": 1, "medium_priority_count": 0, "low_priority_count": 0},
            {"total_questions": 1, "high_priority_count": 0, "medium_priority_count": 0, "low_priority_count": 0},
            {"total_questions": 1, "high_priority_count": 1, "medium_priority_count": 1, "low_priority_count": 0},
            {"total_questions": 1, "high_priority_count": 1, "medium_priority_count": 0, "low_priority_count": 1},
        ],
    )
    def test_priority_count_mismatch_rejected(self, bad_counts: dict[str, int]) -> None:
        question = ClarificationQuestion(
            id="CLR-001",
            question="What is your deadline?",
            priority=ClarificationPriority.HIGH,
            reason="Timeline planning.",
            related_requirement_ids=["REQ-004"],
        )
        with pytest.raises(ValidationError, match="Inconsistent clarification counts"):
            ClarificationsResponse(questions=[question], **bad_counts)


class TestGroqClarificationGenerator:
    """Unit tests for GroqAIAnalyzer.generate_clarifications."""

    @pytest.mark.anyio
    async def test_successful_clarification_generation_unclear_missing_and_priorities(self) -> None:
        analysis = _sample_mixed_analysis()
        payload = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "What is your target launch deadline?",
                    "priority": "HIGH",
                    "reason": "Schedule planning depends on deadline.",
                    "related_requirement_ids": ["REQ-004"],
                    "answered": False,
                    "answer": None,
                },
                {
                    "id": "CLR-002",
                    "question": "Is ₹25,000 a hard cap or an estimate?",
                    "priority": "MEDIUM",
                    "reason": "Clarifies scope boundaries.",
                    "related_requirement_ids": ["REQ-002"],
                    "answered": False,
                    "answer": None,
                },
                {
                    "id": "CLR-003",
                    "question": "Which reference sites represent the modern look you prefer?",
                    "priority": "LOW",
                    "reason": "Aligns visual direction.",
                    "related_requirement_ids": ["REQ-003"],
                    "answered": False,
                    "answer": None,
                },
            ],
            "total_questions": 3,
            "high_priority_count": 1,
            "medium_priority_count": 1,
            "low_priority_count": 1,
        }
        mock_client = _mock_groq_client(payload)
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_key", client=mock_client)

        result = await analyzer.generate_clarifications(analysis)

        assert result.total_questions == 3
        assert result.high_priority_count == 1
        assert result.medium_priority_count == 1
        assert result.low_priority_count == 1
        assert [q.priority for q in result.questions] == [
            ClarificationPriority.HIGH,
            ClarificationPriority.MEDIUM,
            ClarificationPriority.LOW,
        ]
        assert all(q.answered is False and q.answer is None for q in result.questions)

        call_kwargs = mock_client.chat.completions.create.await_args.kwargs
        assert call_kwargs["messages"][0]["content"] == CLARIFICATIONS_SYSTEM_PROMPT
        assert call_kwargs["response_format"]["type"] == "json_schema"
        assert call_kwargs["response_format"]["json_schema"]["strict"] is True
        assert "DO NOT ask questions about these" in call_kwargs["messages"][1]["content"]

    @pytest.mark.anyio
    async def test_enforces_answered_false_and_answer_none_deterministically(self) -> None:
        analysis = _sample_mixed_analysis()
        payload = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "What is your target launch deadline?",
                    "priority": "HIGH",
                    "reason": "Needed for delivery plan.",
                    "related_requirement_ids": ["REQ-004"],
                    "answered": True,
                    "answer": "Model-invented placeholder answer",
                }
            ],
            "total_questions": 1,
            "high_priority_count": 1,
            "medium_priority_count": 0,
            "low_priority_count": 0,
        }
        mock_client = _mock_groq_client(payload)
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_key", client=mock_client)

        result = await analyzer.generate_clarifications(analysis)
        assert result.questions[0].answered is False
        assert result.questions[0].answer is None

    @pytest.mark.anyio
    async def test_empty_and_confirmed_only_short_circuit_without_calling_groq(self) -> None:
        empty_analysis = AnalysisResponse(
            original_request="Initial placeholder text.",
            requirements=[],
            total_requirements=0,
            confirmed_count=0,
            unclear_count=0,
            missing_count=0,
        )
        confirmed_only = _confirmed_only_analysis()
        mock_client = _mock_groq_client({})

        analyzer = GroqAIAnalyzer(api_key="gsk_mock_key", client=mock_client)
        res_empty = await analyzer.generate_clarifications(empty_analysis)
        res_confirmed = await analyzer.generate_clarifications(confirmed_only)

        assert res_empty.questions == []
        assert res_empty.total_questions == 0
        assert res_confirmed.questions == []
        assert res_confirmed.total_questions == 0
        mock_client.chat.completions.create.assert_not_awaited()

    @pytest.mark.anyio
    async def test_rejects_confirmed_requirement_id_in_questions(self) -> None:
        analysis = _sample_mixed_analysis()
        payload = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "Do you really want a contact form?",
                    "priority": "LOW",
                    "reason": "Double checking confirmed feature.",
                    "related_requirement_ids": ["REQ-001"],
                    "answered": False,
                    "answer": None,
                }
            ],
            "total_questions": 1,
            "high_priority_count": 0,
            "medium_priority_count": 0,
            "low_priority_count": 1,
        }
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_key", client=_mock_groq_client(payload))

        with pytest.raises(AIProviderError, match="confirmed requirement"):
            await analyzer.generate_clarifications(analysis)

    @pytest.mark.anyio
    async def test_rejects_hallucinated_and_empty_requirement_ids(self) -> None:
        analysis = _sample_mixed_analysis()

        hallucinated_payload = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "Which payment gateway?",
                    "priority": "HIGH",
                    "reason": "Payment setup.",
                    "related_requirement_ids": ["REQ-999"],
                    "answered": False,
                    "answer": None,
                }
            ],
            "total_questions": 1,
            "high_priority_count": 1,
            "medium_priority_count": 0,
            "low_priority_count": 0,
        }
        analyzer_hallucinated = GroqAIAnalyzer(
            api_key="gsk_mock_key",
            client=_mock_groq_client(hallucinated_payload),
        )
        with pytest.raises(AIProviderError, match="unknown requirement ID"):
            await analyzer_hallucinated.generate_clarifications(analysis)

        empty_links_payload = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "Any general preference?",
                    "priority": "LOW",
                    "reason": "General.",
                    "related_requirement_ids": [],
                    "answered": False,
                    "answer": None,
                }
            ],
            "total_questions": 1,
            "high_priority_count": 0,
            "medium_priority_count": 0,
            "low_priority_count": 1,
        }
        analyzer_empty_links = GroqAIAnalyzer(
            api_key="gsk_mock_key",
            client=_mock_groq_client(empty_links_payload),
        )
        with pytest.raises(AIProviderError, match="without requirement references"):
            await analyzer_empty_links.generate_clarifications(analysis)

    @pytest.mark.anyio
    async def test_rejects_malformed_json_and_invalid_schema_from_provider(self) -> None:
        analysis = _sample_mixed_analysis()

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
        analyzer_bad_json = GroqAIAnalyzer(api_key="gsk_mock_key", client=bad_json_client)
        with pytest.raises(AIProviderError, match="invalid JSON"):
            await analyzer_bad_json.generate_clarifications(analysis)

        bad_schema_payload = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "Deadline?",
                    "priority": "CRITICAL",
                    "reason": "Timeline.",
                    "related_requirement_ids": ["REQ-004"],
                }
            ],
            "total_questions": 5,
            "high_priority_count": 0,
            "medium_priority_count": 0,
            "low_priority_count": 0,
        }
        analyzer_bad_schema = GroqAIAnalyzer(
            api_key="gsk_mock_key",
            client=_mock_groq_client(bad_schema_payload),
        )
        with pytest.raises(AIProviderError, match="clarification schema validation"):
            await analyzer_bad_schema.generate_clarifications(analysis)

    @pytest.mark.anyio
    async def test_provider_errors_mapped_safely_without_leaking_secrets(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        analysis = _sample_mixed_analysis()
        secret = "gsk_clarification_secret_999"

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
                    message="Connection reset",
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
                    await analyzer.generate_clarifications(analysis)
            assert getattr(caught.value, "status_code") == expected_status
            assert secret not in str(caught.value)

        assert secret not in caplog.text
        assert analysis.original_request not in caplog.text


class TestClarificationsEndpointAndService:
    """API and service-layer tests for POST /api/v1/clarifications."""

    @pytest.mark.anyio
    async def test_service_short_circuits_confirmed_only_even_without_generator(self) -> None:
        service = ClarificationService(generator=None)
        result = await service.generate_clarifications(
            ClarificationsRequest(analysis=_confirmed_only_analysis())
        )
        assert result.total_questions == 0
        assert result.questions == []

    @pytest.mark.anyio
    async def test_service_raises_503_when_unconfigured_and_clarification_needed(self) -> None:
        service = ClarificationService(generator=None)
        with pytest.raises(ServiceUnavailableError) as caught:
            await service.generate_clarifications(
                ClarificationsRequest(analysis=_sample_mixed_analysis())
            )
        assert caught.value.status_code == 503

    def test_endpoint_returns_503_when_key_missing_and_clarification_needed(self) -> None:
        analysis = _sample_mixed_analysis()
        with TestClient(create_application()) as test_client:
            resp = test_client.post(
                "/api/v1/clarifications",
                json={"analysis": analysis.model_dump()},
            )
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

    def test_endpoint_short_circuits_confirmed_only_without_groq_call(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        mock_client = _mock_groq_client({})
        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_mock_clarify_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: mock_client)

        with TestClient(create_application()) as test_client:
            resp = test_client.post(
                "/api/v1/clarifications",
                json={"analysis": _confirmed_only_analysis().model_dump()},
            )

        assert resp.status_code == 200
        assert resp.json() == {
            "questions": [],
            "total_questions": 0,
            "high_priority_count": 0,
            "medium_priority_count": 0,
            "low_priority_count": 0,
        }
        mock_client.chat.completions.create.assert_not_awaited()

    def test_endpoint_generates_clarifications_with_cors_and_openapi(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        analysis = _sample_mixed_analysis()
        payload = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "What is your preferred launch date?",
                    "priority": "HIGH",
                    "reason": "Defines timeline.",
                    "related_requirement_ids": ["REQ-004"],
                    "answered": True,
                    "answer": "Ignore this",
                },
                {
                    "id": "CLR-002",
                    "question": "Is ₹25,000 fixed or flexible?",
                    "priority": "MEDIUM",
                    "reason": "Sets scope limits.",
                    "related_requirement_ids": ["REQ-002"],
                    "answered": False,
                    "answer": None,
                },
            ],
            "total_questions": 2,
            "high_priority_count": 1,
            "medium_priority_count": 1,
            "low_priority_count": 0,
        }
        mock_client = _mock_groq_client(payload)
        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_mock_clarify_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: mock_client)

        with TestClient(create_application()) as test_client:
            resp = test_client.post(
                "/api/v1/clarifications",
                headers={"Origin": "http://localhost:5173"},
                json={"analysis": analysis.model_dump()},
            )
            openapi_resp = test_client.get("/openapi.json")

        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
        body = resp.json()
        assert body["total_questions"] == 2
        assert body["high_priority_count"] == 1
        assert body["medium_priority_count"] == 1
        assert body["low_priority_count"] == 0
        assert body["questions"][0]["answered"] is False
        assert body["questions"][0]["answer"] is None

        assert "/api/v1/clarifications" in openapi_resp.json()["paths"]
        assert "/api/v1/analyze" in openapi_resp.json()["paths"]

    def test_endpoint_rejects_invalid_request_payload_with_422(self) -> None:
        bad_analysis = _sample_mixed_analysis().model_dump()
        bad_analysis["total_requirements"] = 99  # inconsistent count

        with TestClient(create_application()) as test_client:
            resp_empty = test_client.post("/api/v1/clarifications", json={})
            resp_inconsistent = test_client.post(
                "/api/v1/clarifications",
                json={"analysis": bad_analysis},
            )

        assert resp_empty.status_code == 422
        assert resp_empty.json()["error"]["code"] == "VALIDATION_ERROR"
        assert resp_inconsistent.status_code == 422
        assert resp_inconsistent.json()["error"]["code"] == "VALIDATION_ERROR"
