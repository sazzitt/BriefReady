"""Tests for NVIDIA NIM OpenAI-compatible AI provider, grounding, retries, and failover."""

from __future__ import annotations

import json
import logging
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import (
    AIProviderError,
    AIProviderTimeoutError,
    RateLimitExceededError,
    ServiceUnavailableError,
)
from app.schemas.analysis import AnalysisResponse
from app.schemas.requirement import (
    ClientRequest,
    DocumentAnalysisContext,
    DocumentSegmentInput,
)
from app.services import analysis_service as analysis_service_module
from app.services.ai_provider import FailoverAIAnalyzer
from app.services.analysis_service import (
    AnalysisService,
    get_analysis_service,
)
from app.services.brief_service import BriefService, get_brief_service
from app.services.clarification_service import ClarificationService, get_clarification_service
from app.services.deliverables_service import DeliverablesService, get_deliverables_service
from app.services.document_extractor import extract_document_content
from app.services.judge_demo_service import (
    DEFAULT_SHOPEASE_PDF_PATH,
    SHOPEASE_SAMPLE_CONTEXT,
    SHOPEASE_SAMPLE_PDF_FILENAME,
    SHOPEASE_SAMPLE_PROMPT,
)
from app.services.nvidia_analyzer import DEFAULT_NVIDIA_BASE_URL, NvidiaNimAIAnalyzer
from app.services.pipeline_service import PipelineService

TEST_NVIDIA_MODEL_ID = "configured/nvidia-nim-test-model"


def _nim_ok_response(payload: dict[str, Any], *, finish_reason: str = "stop") -> httpx.Response:
    req = httpx.Request("POST", f"{DEFAULT_NVIDIA_BASE_URL}/chat/completions")
    return httpx.Response(
        200,
        request=req,
        json={
            "id": "chatcmpl-nim-1",
            "model": TEST_NVIDIA_MODEL_ID,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish_reason,
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(payload),
                    },
                }
            ],
        },
    )


def _nim_raw_text_response(raw_content: str, *, finish_reason: str = "stop") -> httpx.Response:
    req = httpx.Request("POST", f"{DEFAULT_NVIDIA_BASE_URL}/chat/completions")
    return httpx.Response(
        200,
        request=req,
        json={
            "id": "chatcmpl-nim-raw",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish_reason,
                    "message": {"role": "assistant", "content": raw_content},
                }
            ],
        },
    )


class TestNvidiaSettingsAndFactory:
    def test_nvidia_settings_read_env_without_hardcoded_model_and_validate_base_url(
        self, monkeypatch
    ) -> None:
        default_settings = Settings(_env_file=None)
        assert default_settings.nvidia_api_key is None
        assert default_settings.nvidia_model_id is None
        assert default_settings.nvidia_base_url == DEFAULT_NVIDIA_BASE_URL

        configured = Settings(
            _env_file=None,
            ai_primary_provider="nvidia",
            nvidia_api_key=SecretStr("nvapi_test_secret_key"),
            nvidia_model_id="  org/custom-nim-model  ",
            nvidia_base_url="https://integrate.api.nvidia.com/v1/",
        )
        assert configured.ai_primary_provider == "nvidia"
        assert configured.nvidia_model_id == "org/custom-nim-model"
        assert configured.nvidia_base_url == "https://integrate.api.nvidia.com/v1"

        with pytest.raises(ValueError, match="NVIDIA_BASE_URL"):
            Settings(_env_file=None, nvidia_base_url="ftp://invalid-nvidia-host")

        # Missing NVIDIA_MODEL_ID when ai_primary_provider='nvidia' fails explicitly without guessing
        analysis_service_module.clear_cached_analyzers()
        monkeypatch.setattr(analysis_service_module.settings, "ai_primary_provider", "nvidia")
        monkeypatch.setattr(
            analysis_service_module.settings, "nvidia_api_key", SecretStr("nvapi_only")
        )
        monkeypatch.setattr(analysis_service_module.settings, "nvidia_model_id", None)
        with pytest.raises(ServiceUnavailableError, match="NVIDIA_MODEL_ID"):
            analysis_service_module.get_configured_nvidia_analyzer()
        analysis_service_module.clear_cached_analyzers()

    def test_unified_factory_routes_nvidia_primary_with_failover_consistent_across_services(
        self, monkeypatch
    ) -> None:
        analysis_service_module.clear_cached_analyzers()
        monkeypatch.setattr(analysis_service_module.settings, "ai_primary_provider", "nvidia")
        monkeypatch.setattr(analysis_service_module.settings, "ai_fallback_enabled", True)
        monkeypatch.setattr(
            analysis_service_module.settings, "nvidia_api_key", SecretStr("nvapi_factory_key")
        )
        monkeypatch.setattr(
            analysis_service_module.settings, "nvidia_model_id", TEST_NVIDIA_MODEL_ID
        )
        monkeypatch.setattr(analysis_service_module.settings, "gemini_api_key", None)
        monkeypatch.setattr(
            analysis_service_module.settings, "groq_api_key", SecretStr("gsk_factory_key")
        )

        a_svc = get_analysis_service()
        c_svc = get_clarification_service()
        b_svc = get_brief_service()
        d_svc = get_deliverables_service()

        assert isinstance(a_svc._analyzer, FailoverAIAnalyzer)
        assert a_svc._analyzer.model_name == TEST_NVIDIA_MODEL_ID
        assert a_svc._analyzer is c_svc._generator
        assert a_svc._analyzer is b_svc._generator
        assert a_svc._analyzer is d_svc._generator
        analysis_service_module.clear_cached_analyzers()


class TestNvidiaShopEaseStructuredPipelineAndGrounding:
    @pytest.mark.anyio
    async def test_shopease_stage1_and_full_4_stage_pipeline_preserve_pdf_grounding(
        self,
    ) -> None:
        extracted = await extract_document_content(
            DEFAULT_SHOPEASE_PDF_PATH.read_bytes(),
            file_format="PDF",
            max_chars=50_000,
            max_pages=20,
        )
        assert extracted.extraction_status == "COMPLETED"
        assert extracted.page_count == 1

        doc_id = uuid4()
        doc_ctx = DocumentAnalysisContext(
            document_id=doc_id,
            filename=SHOPEASE_SAMPLE_PDF_FILENAME,
            file_format="PDF",
            page_count=extracted.page_count,
            extracted_text=extracted.extracted_text or "",
            page_segments=[
                DocumentSegmentInput(page=seg.page, label=seg.label, text=seg.text)
                for seg in extracted.page_segments
            ],
        )

        analysis_payload = {
            "original_request": SHOPEASE_SAMPLE_PROMPT,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Product Search by Name",
                    "description": "Users must be able to search products by name.",
                    "status": "CONFIRMED",
                    "source_text": "search products by name",
                    "clarification_needed": False,
                    "category": "Core Workflows",
                    "priority": "HIGH",
                    "source_type": "USER_INPUT",
                    "source_document_ref": None,
                    "source_page": None,
                    "source_label": None,
                    "is_inferred": False,
                },
                {
                    "id": "REQ-002",
                    "title": "Shopping Cart Management",
                    "description": "Users can add products to a shopping cart and update quantities.",
                    "status": "CONFIRMED",
                    "source_text": "Users can add products to a shopping cart and update quantities.",
                    "clarification_needed": False,
                    "category": "Core Workflows",
                    "priority": "HIGH",
                    "source_type": "DOCUMENT",
                    "source_document_ref": "DOC-1",
                    "source_page": 1,
                    "source_label": f"{SHOPEASE_SAMPLE_PDF_FILENAME} (p. 1)",
                    "is_inferred": False,
                },
                {
                    "id": "REQ-003",
                    "title": "Payment Gateway Selection",
                    "description": "Payment gateway selection is marked pending in the requirements PDF.",
                    "status": "MISSING",
                    "source_text": None,
                    "clarification_needed": True,
                    "category": "API Integrations",
                    "priority": "HIGH",
                    "source_type": "AI_INFERRED",
                    "source_document_ref": None,
                    "source_page": None,
                    "source_label": None,
                    "is_inferred": True,
                },
            ],
            "total_requirements": 3,
            "confirmed_count": 2,
            "unclear_count": 0,
            "missing_count": 1,
        }
        clarifications_payload = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "Which payment gateway should be integrated for checkout?",
                    "priority": "HIGH",
                    "reason": "Payment gateway selection is listed under Pending Decisions.",
                    "related_requirement_ids": ["REQ-003"],
                    "answered": False,
                    "answer": None,
                }
            ],
            "total_questions": 1,
            "high_priority_count": 1,
            "medium_priority_count": 0,
            "low_priority_count": 0,
        }
        brief_payload = {
            "title": "ShopEase E-Commerce Platform Brief",
            "summary": "Build the ShopEase storefront with product search and shopping cart management.",
            "objectives": [
                "Enable product search by name",
                "Support adding products to a shopping cart and updating quantities",
            ],
            "scope_in": [
                "Product Search by Name",
                "Shopping Cart Management",
            ],
            "scope_out": [],
            "target_users": ["Shoppers", "Admins"],
            "constraints": [],
            "assumptions": ["[AI-Recommended] Payment gateway selection pending"],
        }
        deliverables_payload = {
            "deliverables": [
                {
                    "id": "DEL-001",
                    "title": "Search and Shopping Cart Flows",
                    "description": "Implement product search by name and shopping cart quantity updates.",
                    "category": "Frontend",
                    "completed": False,
                    "related_requirement_ids": ["REQ-001", "REQ-002"],
                }
            ],
            "total_deliverables": 1,
        }

        client = AsyncMock(spec=httpx.AsyncClient)
        client.post.side_effect = [
            _nim_ok_response(analysis_payload),
            _nim_ok_response(clarifications_payload),
            _nim_ok_response(brief_payload),
            _nim_ok_response(deliverables_payload),
        ]

        analyzer = NvidiaNimAIAnalyzer(
            api_key="nvapi_test_secret",
            model_id=TEST_NVIDIA_MODEL_ID,
            client=client,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        pipeline = PipelineService(
            analysis_service=AnalysisService(analyzer=analyzer),
            clarification_service=ClarificationService(generator=analyzer),
            brief_service=BriefService(generator=analyzer),
            deliverables_service=DeliverablesService(generator=analyzer),
        )

        result = await pipeline.run_pipeline(
            ClientRequest(
                original_text=SHOPEASE_SAMPLE_PROMPT,
                project_context=SHOPEASE_SAMPLE_CONTEXT,
            ),
            document_contexts=[doc_ctx],
        )

        assert client.post.await_count == 4
        first_call = client.post.await_args_list[0]
        assert first_call.args[0] == "https://integrate.api.nvidia.com/v1/chat/completions"
        assert first_call.kwargs["headers"]["Authorization"] == "Bearer nvapi_test_secret"
        assert first_call.kwargs["json"]["model"] == TEST_NVIDIA_MODEL_ID
        assert first_call.kwargs["json"]["response_format"]["type"] == "json_schema"
        assert first_call.kwargs["json"]["response_format"]["json_schema"]["strict"] is True

        req_user, req_doc, req_gap = result.analysis.requirements
        assert req_user.source_type == "USER_INPUT"
        assert req_doc.source_type == "DOCUMENT"
        assert req_doc.source_document_id == doc_id
        assert req_doc.source_page == 1
        assert req_doc.source_label == f"{SHOPEASE_SAMPLE_PDF_FILENAME} (p. 1)"
        assert req_gap.source_type == "AI_INFERRED"
        assert req_gap.is_inferred is True
        assert result.brief.title == "ShopEase E-Commerce Platform Brief"
        assert len(result.deliverables) == 1
        assert analyzer.unsupported_parameters == set()

    @pytest.mark.anyio
    async def test_downgrades_unsupported_response_format_from_json_schema_to_json_object_and_none(
        self,
    ) -> None:
        req = httpx.Request("POST", f"{DEFAULT_NVIDIA_BASE_URL}/chat/completions")
        submitted = "Users can browse products and view categories."
        valid = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Catalog Browsing",
                    "description": "Users browse products and categories.",
                    "status": "CONFIRMED",
                    "source_text": "Users can browse products and view categories.",
                    "clarification_needed": False,
                    "category": "Core Workflows",
                    "priority": "HIGH",
                    "source_type": "USER_INPUT",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }

        client = AsyncMock(spec=httpx.AsyncClient)
        client.post.side_effect = [
            httpx.Response(
                400,
                request=req,
                json={
                    "error": {
                        "code": "invalid_request_error",
                        "message": "response_format json_schema is unsupported for this model",
                    }
                },
            ),
            httpx.Response(
                422,
                request=req,
                json={"detail": "response_format json_object is not supported"},
            ),
            _nim_ok_response(valid),
        ]

        analyzer = NvidiaNimAIAnalyzer(
            api_key="nvapi_key",
            model_id=TEST_NVIDIA_MODEL_ID,
            client=client,
            max_attempts=3,
            retry_backoff_seconds=0.0,
        )
        res = await analyzer.analyze_request(ClientRequest(original_text=submitted))
        assert res.total_requirements == 1
        assert client.post.await_count == 3
        assert "response_format:json_schema" in analyzer.unsupported_parameters
        assert "response_format:json_object" in analyzer.unsupported_parameters
        assert analyzer.last_response_format_mode == "none"
        assert "response_format" not in client.post.await_args_list[2].kwargs["json"]


class TestNvidiaErrorsRetriesGroundingAndFailover:
    @pytest.mark.anyio
    async def test_rejects_ungrounded_evidence_and_never_bypasses_grounding_via_failover(
        self,
    ) -> None:
        submitted = "Build an e-commerce website called ShopEase."
        paraphrased = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Blockchain Loyalty Tokens",
                    "description": "Invented requirement absent from prompt.",
                    "status": "CONFIRMED",
                    "source_text": "Award NFT badges on every order",
                    "clarification_needed": False,
                    "source_type": "USER_INPUT",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        client = AsyncMock(spec=httpx.AsyncClient)
        client.post.return_value = _nim_ok_response(paraphrased)

        nvidia = NvidiaNimAIAnalyzer(
            api_key="nvapi_key",
            model_id=TEST_NVIDIA_MODEL_ID,
            client=client,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        fallback = AsyncMock()
        fallback.is_closed = False
        wrapper = FailoverAIAnalyzer(
            primary=nvidia,
            fallback=fallback,
            primary_name="nvidia",
            fallback_name="groq",
        )

        with pytest.raises(AIProviderError, match="ungrounded source evidence"):
            await wrapper.analyze_request(ClientRequest(original_text=submitted))
        assert client.post.await_count == 2
        fallback.analyze_request.assert_not_called()

    @pytest.mark.anyio
    async def test_retries_malformed_json_and_length_truncation_then_fails_cleanly(self) -> None:
        submitted = "Create a modern, responsive interface."
        valid = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Responsive Interface",
                    "description": "Support responsive design.",
                    "status": "CONFIRMED",
                    "source_text": "Create a modern, responsive interface.",
                    "clarification_needed": False,
                    "source_type": "USER_INPUT",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }

        client_recover = AsyncMock(spec=httpx.AsyncClient)
        client_recover.post.side_effect = [
            _nim_raw_text_response("{truncated", finish_reason="length"),
            _nim_ok_response(valid),
        ]
        analyzer = NvidiaNimAIAnalyzer(
            api_key="nvapi_key",
            model_id=TEST_NVIDIA_MODEL_ID,
            client=client_recover,
            max_tokens=4096,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        res = await analyzer.analyze_request(ClientRequest(original_text=submitted))
        assert res.total_requirements == 1
        assert client_recover.post.await_args_list[1].kwargs["json"]["max_tokens"] == 16384

        client_bad_json = AsyncMock(spec=httpx.AsyncClient)
        client_bad_json.post.return_value = _nim_raw_text_response("not valid json {{{")
        analyzer_bad = NvidiaNimAIAnalyzer(
            api_key="nvapi_key",
            model_id=TEST_NVIDIA_MODEL_ID,
            client=client_bad_json,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        with pytest.raises(AIProviderError, match="invalid JSON output"):
            await analyzer_bad.analyze_request(ClientRequest(original_text=submitted))
        assert client_bad_json.post.await_count == 2

    @pytest.mark.anyio
    async def test_handles_rate_limit_timeout_5xx_401_without_key_leak_and_triggers_failover(
        self, caplog
    ) -> None:
        req = httpx.Request("POST", f"{DEFAULT_NVIDIA_BASE_URL}/chat/completions")
        submitted = "Users should be able to register and log in."
        valid = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "User Auth",
                    "description": "Users register and log in.",
                    "status": "CONFIRMED",
                    "source_text": "Users should be able to register and log in.",
                    "clarification_needed": False,
                    "source_type": "USER_INPUT",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }

        # 1. 429 rate limit honors Retry-After and maps exhaustion cleanly
        sleeps: list[float] = []

        async def _fake_sleep(seconds: float) -> None:
            sleeps.append(seconds)

        client_rl = AsyncMock(spec=httpx.AsyncClient)
        client_rl.post.side_effect = [
            httpx.Response(429, headers={"Retry-After": "2.0"}, request=req),
            _nim_ok_response(valid),
        ]
        res = await NvidiaNimAIAnalyzer(
            api_key="nvapi_key",
            model_id=TEST_NVIDIA_MODEL_ID,
            client=client_rl,
            max_attempts=2,
            retry_backoff_seconds=0.5,
            sleep_fn=_fake_sleep,
        ).analyze_request(ClientRequest(original_text=submitted))
        assert res.total_requirements == 1
        assert sleeps == [2.0]

        client_rl_exhaust = AsyncMock(spec=httpx.AsyncClient)
        client_rl_exhaust.post.return_value = httpx.Response(429, request=req)
        with pytest.raises(RateLimitExceededError):
            await NvidiaNimAIAnalyzer(
                api_key="nvapi_key",
                model_id=TEST_NVIDIA_MODEL_ID,
                client=client_rl_exhaust,
                max_attempts=2,
                retry_backoff_seconds=0.0,
            ).analyze_request(ClientRequest(original_text=submitted))
        assert client_rl_exhaust.post.await_count == 2

        # 2. Timeout retries then raises AIProviderTimeoutError
        client_timeout = AsyncMock(spec=httpx.AsyncClient)
        client_timeout.post.side_effect = httpx.ReadTimeout("timed out")
        with pytest.raises(AIProviderTimeoutError):
            await NvidiaNimAIAnalyzer(
                api_key="nvapi_key",
                model_id=TEST_NVIDIA_MODEL_ID,
                client=client_timeout,
                max_attempts=2,
                retry_backoff_seconds=0.0,
            ).analyze_request(ClientRequest(original_text=submitted))
        assert client_timeout.post.await_count == 2

        # 3. 503 retries then raises ServiceUnavailableError & triggers FailoverAIAnalyzer fallback
        client_503 = AsyncMock(spec=httpx.AsyncClient)
        client_503.post.return_value = httpx.Response(503, request=req)
        nvidia_down = NvidiaNimAIAnalyzer(
            api_key="nvapi_key",
            model_id=TEST_NVIDIA_MODEL_ID,
            client=client_503,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        fallback_analysis = AnalysisResponse.model_validate(valid)
        fallback_engine = AsyncMock()
        fallback_engine.model_name = "openai/gpt-oss-120b"
        fallback_engine.is_closed = False
        fallback_engine.analyze_request.return_value = fallback_analysis

        failover = FailoverAIAnalyzer(
            primary=nvidia_down,
            fallback=fallback_engine,
            primary_name="nvidia",
            fallback_name="groq",
        )
        recovered = await failover.analyze_request(ClientRequest(original_text=submitted))
        assert recovered.total_requirements == 1
        assert failover.model_name == "openai/gpt-oss-120b"
        fallback_engine.analyze_request.assert_awaited_once()

        # 4. 401 fails immediately without retries and never leaks API key in logs or exception
        secret = "nvapi_ultra_secret_should_never_leak_401"
        client_401 = AsyncMock(spec=httpx.AsyncClient)
        client_401.post.return_value = httpx.Response(401, request=req)
        with caplog.at_level(logging.ERROR):
            with pytest.raises(ServiceUnavailableError) as caught:
                await NvidiaNimAIAnalyzer(
                    api_key=secret,
                    model_id=TEST_NVIDIA_MODEL_ID,
                    client=client_401,
                    max_attempts=3,
                    retry_backoff_seconds=0.0,
                ).analyze_request(ClientRequest(original_text=submitted))
        assert client_401.post.await_count == 1
        assert secret not in caught.value.message
        assert secret not in caplog.text

    @pytest.mark.anyio
    async def test_two_tier_parallel_pipeline_recovers_on_scope_out_conflict(
        self,
    ) -> None:
        submitted = "Users should be able to search products by name."
        analysis_payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Product Search by Name",
                    "description": "Users should be able to search products by name.",
                    "status": "CONFIRMED",
                    "source_text": "Users should be able to search products by name.",
                    "clarification_needed": False,
                    "category": "Core Workflows",
                    "priority": "HIGH",
                    "source_type": "USER_INPUT",
                },
                {
                    "id": "REQ-002",
                    "title": "Hosting Platform",
                    "description": "Hosting target was not specified.",
                    "status": "MISSING",
                    "source_text": None,
                    "clarification_needed": True,
                    "category": "Testing & Deployment",
                    "priority": "MEDIUM",
                    "source_type": "AI_INFERRED",
                },
            ],
            "total_requirements": 2,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 1,
        }
        clarifications_payload = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "Which hosting provider should be used?",
                    "priority": "MEDIUM",
                    "reason": "Deployment setup depends on target host.",
                    "related_requirement_ids": ["REQ-002"],
                    "answered": False,
                    "answer": None,
                }
            ],
            "total_questions": 1,
            "high_priority_count": 0,
            "medium_priority_count": 1,
            "low_priority_count": 0,
        }
        brief_payload = {
            "title": "ShopEase Search Brief",
            "summary": "Implement product search by name.",
            "objectives": ["Enable fast product search by name"],
            "scope_in": ["Product Search by Name"],
            "scope_out": ["Native mobile app"],
            "target_users": ["Shoppers"],
            "constraints": [],
            "assumptions": ["[AI-Recommended] Hosting target pending"],
        }
        conflicting_deliverables = {
            "deliverables": [
                {
                    "id": "DEL-001",
                    "title": "Native mobile app search view",
                    "description": "Build search screen.",
                    "category": "Frontend",
                    "completed": False,
                    "related_requirement_ids": ["REQ-001"],
                }
            ],
            "total_deliverables": 1,
        }
        clean_deliverables = {
            "deliverables": [
                {
                    "id": "DEL-001",
                    "title": "Web Product Search Flow",
                    "description": "Implement product search by name on web.",
                    "category": "Frontend",
                    "completed": False,
                    "related_requirement_ids": ["REQ-001"],
                }
            ],
            "total_deliverables": 1,
        }

        client = AsyncMock(spec=httpx.AsyncClient)
        client.post.side_effect = [
            _nim_ok_response(analysis_payload),
            _nim_ok_response(clarifications_payload),
            _nim_ok_response(brief_payload),
            _nim_ok_response(conflicting_deliverables),
            _nim_ok_response(clean_deliverables),
        ]

        analyzer = NvidiaNimAIAnalyzer(
            api_key="nvapi_test_secret",
            model_id=TEST_NVIDIA_MODEL_ID,
            client=client,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        pipeline = PipelineService(
            analysis_service=AnalysisService(analyzer=analyzer),
            clarification_service=ClarificationService(generator=analyzer),
            brief_service=BriefService(generator=analyzer),
            deliverables_service=DeliverablesService(generator=analyzer),
        )

        result = await pipeline.run_pipeline(
            ClientRequest(original_text=submitted, project_context="ShopEase"),
        )

        assert client.post.await_count == 5
        assert len(result.deliverables) == 1
        assert result.deliverables[0].title == "Web Product Search Flow"
        # Call index 3 ran without project_brief (parallel Tier 2); call 4 regenerated with brief.
        assert "PROJECT_BRIEF_ALIGNMENT" not in client.post.await_args_list[3].kwargs["json"]["messages"][1]["content"]
        assert "PROJECT_BRIEF_ALIGNMENT" in client.post.await_args_list[4].kwargs["json"]["messages"][1]["content"]
