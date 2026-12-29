"""Regression tests for Gemini primary adapter, Groq fallback, grounding parity, and unified factory."""

from __future__ import annotations

import json
import logging
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import groq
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
from app.schemas.generation import (
    ClarificationsRequest,
    DeliverablesRequest,
    ProjectBriefRequest,
)
from app.schemas.requirement import (
    ClientRequest,
    DocumentAnalysisContext,
    DocumentSegmentInput,
    Requirement,
    RequirementStatus,
)
from app.services import analysis_service as analysis_service_module
from app.services.ai_provider import FailoverAIAnalyzer
from app.services.analysis_service import AnalysisService, get_analysis_service
from app.services.brief_service import BriefService, get_brief_service
from app.services.clarification_service import ClarificationService, get_clarification_service
from app.services.deliverables_service import DeliverablesService, get_deliverables_service
from app.services.gemini_analyzer import GeminiAIAnalyzer
from app.services.groq_analyzer import GroqAIAnalyzer
from app.services.pipeline_service import PipelineService


def _gemini_ok_response(payload: dict[str, Any], *, include_thought: bool = False) -> httpx.Response:
    parts: list[dict[str, Any]] = []
    if include_thought:
        parts.append({"thought": True, "text": "Internal reasoning summary"})
    parts.append({"text": json.dumps(payload)})
    return httpx.Response(
        200,
        request=httpx.Request(
            "POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
        ),
        json={
            "candidates": [
                {
                    "content": {"role": "model", "parts": parts},
                    "finishReason": "STOP",
                }
            ]
        },
    )


def _valid_single_doc_analysis(submitted: str, *, quote: str, page: int = 1) -> dict[str, Any]:
    return {
        "original_request": submitted,
        "requirements": [
            {
                "id": "REQ-001",
                "title": "Cart Management",
                "description": "Users can add products to cart.",
                "status": "CONFIRMED",
                "source_text": quote,
                "clarification_needed": False,
                "category": "Core Workflows",
                "priority": "HIGH",
                "source_type": "DOCUMENT",
                "source_document_ref": "DOC-1",
                "source_page": page,
                "source_label": f"spec.pdf (p. {page})",
                "is_inferred": False,
            },
            {
                "id": "REQ-002",
                "title": "Payment Gateway Selection",
                "description": "Choose payment provider before launch.",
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
        "total_requirements": 2,
        "confirmed_count": 1,
        "unclear_count": 0,
        "missing_count": 1,
    }


class TestGeminiAIAnalyzer:
    @pytest.mark.anyio
    async def test_gemini_request_contract_schema_thoughts_and_pdf_grounding(self) -> None:
        doc_id = uuid4()
        submitted = "Build ShopEase e-commerce store."
        doc = DocumentAnalysisContext(
            document_id=doc_id,
            filename="ShopEase.pdf",
            file_format="PDF",
            page_count=2,
            extracted_text="[Page 1]\nCatalog browsing.\n\n[Page 2]\nUsers can add products to a shopping cart.",
            page_segments=[
                DocumentSegmentInput(page=1, label="Page 1", text="Catalog browsing."),
                DocumentSegmentInput(page=2, label="Page 2", text="Users can add products to a shopping cart."),
            ],
        )
        payload = _valid_single_doc_analysis(
            submitted,
            quote="Users can add products to a shopping cart.",
            page=99,  # intentionally wrong; server resolves exact page 2
        )

        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.post.return_value = _gemini_ok_response(payload, include_thought=True)

        analyzer = GeminiAIAnalyzer(
            api_key="gm_test_secret_key",
            model="gemini-3.8-flash",
            client=mock_client,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        result = await analyzer.analyze_request(
            ClientRequest(original_text=submitted),
            document_contexts=[doc],
        )

        # Verify request contract
        call = mock_client.post.await_args
        url = call.args[0]
        headers = call.kwargs["headers"]
        body = call.kwargs["json"]
        assert url == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
        assert "gm_test_secret_key" not in url
        assert headers["x-goog-api-key"] == "gm_test_secret_key"
        gen_cfg = body["generationConfig"]
        assert gen_cfg["responseMimeType"] == "application/json"
        assert "responseJsonSchema" in gen_cfg
        assert gen_cfg["thinkingConfig"] == {"thinkingLevel": "LOW"}

        # Verify deterministic attribution & AI_INFERRED preservation
        r1, r2 = result.requirements
        assert r1.source_document_id == doc_id
        assert r1.source_page == 2
        assert r1.source_type == "DOCUMENT"
        assert r2.source_type == "AI_INFERRED"
        assert r2.is_inferred is True
        assert r2.status == RequirementStatus.MISSING

    @pytest.mark.anyio
    async def test_gemini_retries_429_with_backoff_and_maps_exhaustion(self) -> None:
        submitted = "Users can sign in with email and password."
        ok_payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Email Login",
                    "description": "Users sign in with email and password.",
                    "status": "CONFIRMED",
                    "source_text": "Users can sign in with email and password.",
                    "clarification_needed": False,
                    "category": "Authentication & Authorization",
                    "priority": "HIGH",
                    "source_type": "USER_INPUT",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        sleeps: list[float] = []

        async def _fake_sleep(seconds: float) -> None:
            sleeps.append(seconds)

        req = httpx.Request(
            "POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
        )
        client_recover = AsyncMock(spec=httpx.AsyncClient)
        client_recover.post.side_effect = [
            httpx.Response(429, headers={"Retry-After": "1.5"}, request=req),
            _gemini_ok_response(ok_payload),
        ]
        analyzer = GeminiAIAnalyzer(
            api_key="gm_test_key",
            client=client_recover,
            max_attempts=2,
            retry_backoff_seconds=0.25,
            sleep_fn=_fake_sleep,
        )
        result = await analyzer.analyze_request(ClientRequest(original_text=submitted))
        assert result.total_requirements == 1
        assert sleeps == [1.5]
        assert client_recover.post.await_count == 2

        # Exhausting 429 raises RateLimitExceededError
        client_exhaust = AsyncMock(spec=httpx.AsyncClient)
        client_exhaust.post.return_value = httpx.Response(429, request=req)
        analyzer_exhaust = GeminiAIAnalyzer(
            api_key="gm_test_key",
            client=client_exhaust,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        with pytest.raises(RateLimitExceededError):
            await analyzer_exhaust.analyze_request(ClientRequest(original_text=submitted))
        assert client_exhaust.post.await_count == 2

    @pytest.mark.anyio
    async def test_gemini_max_tokens_safety_thinking_fallback_and_auth_error(self, caplog) -> None:
        req = httpx.Request(
            "POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
        )
        submitted = "Users can sign in cleanly."
        valid = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Sign In",
                    "description": "Users can sign in cleanly.",
                    "status": "CONFIRMED",
                    "source_text": "Users can sign in cleanly.",
                    "clarification_needed": False,
                    "category": "Authentication & Authorization",
                    "priority": "HIGH",
                    "source_type": "USER_INPUT",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }

        # MAX_TOKENS retry boosts maxOutputTokens cleanly
        max_tok_resp = httpx.Response(
            200,
            request=req,
            json={"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "{"}]}}]},
        )
        client_tok = AsyncMock(spec=httpx.AsyncClient)
        client_tok.post.side_effect = [max_tok_resp, _gemini_ok_response(valid)]
        analyzer_tok = GeminiAIAnalyzer(
            api_key="gm_key",
            client=client_tok,
            max_output_tokens=8192,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        res = await analyzer_tok.analyze_request(ClientRequest(original_text=submitted))
        assert res.total_requirements == 1
        assert client_tok.post.await_args_list[1].kwargs["json"]["generationConfig"]["maxOutputTokens"] == 16384

        # 400 rejecting thinkingConfig retries cleanly without thinkingConfig
        client_think = AsyncMock(spec=httpx.AsyncClient)
        client_think.post.side_effect = [
            httpx.Response(400, request=req, json={"error": {"status": "INVALID_ARGUMENT", "message": "thinkingConfig is not supported"}}),
            _gemini_ok_response(valid),
        ]
        res_think = await GeminiAIAnalyzer(
            api_key="gm_key", client=client_think, max_attempts=2, retry_backoff_seconds=0.0
        ).analyze_request(ClientRequest(original_text=submitted))
        assert res_think.total_requirements == 1
        assert "thinkingConfig" not in client_think.post.await_args_list[1].kwargs["json"]["generationConfig"]

        # Safety block raises AIProviderError
        client_safety = AsyncMock(spec=httpx.AsyncClient)
        client_safety.post.return_value = httpx.Response(
            200, request=req, json={"promptFeedback": {"blockReason": "SAFETY"}}
        )
        with pytest.raises(AIProviderError, match="declined"):
            await GeminiAIAnalyzer(
                api_key="gm_key", client=client_safety, max_attempts=2
            ).analyze_request(ClientRequest(original_text=submitted))

        # 403 does not leak key
        secret_key = "gm_secret_should_not_leak_403"
        client_auth = AsyncMock(spec=httpx.AsyncClient)
        client_auth.post.return_value = httpx.Response(403, request=req)
        with caplog.at_level(logging.ERROR):
            with pytest.raises(ServiceUnavailableError) as caught:
                await GeminiAIAnalyzer(
                    api_key=secret_key, client=client_auth, max_attempts=2
                ).analyze_request(ClientRequest(original_text=submitted))
        assert secret_key not in caught.value.message
        assert secret_key not in caplog.text

    @pytest.mark.anyio
    async def test_gemini_still_enforces_strict_grounding_validation(self) -> None:
        submitted = "Build an internal dashboard."
        paraphrased = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Crypto Payouts",
                    "description": "Invented requirement.",
                    "status": "CONFIRMED",
                    "source_text": "Support automated Bitcoin settlements.",
                    "clarification_needed": False,
                    "category": "API Integrations",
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
        client.post.return_value = _gemini_ok_response(paraphrased)
        analyzer = GeminiAIAnalyzer(api_key="gm_key", client=client, max_attempts=2)
        with pytest.raises(AIProviderError, match="ungrounded source evidence"):
            await analyzer.analyze_request(ClientRequest(original_text=submitted))
        assert client.post.await_count == 2

    @pytest.mark.anyio
    async def test_gemini_retries_timeout_within_max_attempts_before_raising(self) -> None:
        submitted = "Users can view project analytics."
        ok_payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Project Analytics",
                    "description": "Users view analytics.",
                    "status": "CONFIRMED",
                    "source_text": "Users can view project analytics.",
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
            httpx.ReadTimeout("timed out"),
            _gemini_ok_response(ok_payload),
        ]
        analyzer = GeminiAIAnalyzer(
            api_key="gm_key",
            client=client,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        res = await analyzer.analyze_request(ClientRequest(original_text=submitted))
        assert res.total_requirements == 1
        assert client.post.await_count == 2

        client_exhaust = AsyncMock(spec=httpx.AsyncClient)
        client_exhaust.post.side_effect = httpx.ReadTimeout("still timed out")
        analyzer_exhaust = GeminiAIAnalyzer(
            api_key="gm_key",
            client=client_exhaust,
            max_attempts=2,
            retry_backoff_seconds=0.0,
        )
        with pytest.raises(AIProviderTimeoutError):
            await analyzer_exhaust.analyze_request(ClientRequest(original_text=submitted))
        assert client_exhaust.post.await_count == 2


class TestFailoverAndUnifiedFactory:
    @pytest.mark.anyio
    async def test_failover_switches_to_groq_only_on_transport_rate_limit_or_timeout(self) -> None:
        submitted = "Users can register cleanly."
        fallback_analysis = AnalysisResponse(
            original_request=submitted,
            requirements=[
                Requirement(
                    id="REQ-001",
                    title="Registration",
                    description="Users can register.",
                    status=RequirementStatus.CONFIRMED,
                    source_text="Users can register cleanly.",
                    clarification_needed=False,
                    source_type="USER_INPUT",
                )
            ],
            total_requirements=1,
            confirmed_count=1,
            unclear_count=0,
            missing_count=0,
        )

        # RateLimitExceededError / 503 / 504 on primary triggers fallback
        for err in (RateLimitExceededError(), ServiceUnavailableError(), AIProviderTimeoutError()):
            primary = AsyncMock()
            primary.is_closed = False
            primary.analyze_request.side_effect = err
            fallback = AsyncMock()
            fallback.is_closed = False
            fallback.analyze_request.return_value = fallback_analysis

            wrapper = FailoverAIAnalyzer(primary=primary, fallback=fallback)
            res = await wrapper.analyze_request(ClientRequest(original_text=submitted))
            assert res.total_requirements == 1
            fallback.analyze_request.assert_awaited_once()

        # AIProviderError (grounding/schema failure) MUST NOT trigger fallback bypass
        primary_bad = AsyncMock()
        primary_bad.is_closed = False
        primary_bad.analyze_request.side_effect = AIProviderError(
            message="AI analysis provider returned ungrounded source evidence."
        )
        fallback_unused = AsyncMock()
        fallback_unused.is_closed = False
        wrapper_strict = FailoverAIAnalyzer(primary=primary_bad, fallback=fallback_unused)
        with pytest.raises(AIProviderError, match="ungrounded source evidence"):
            await wrapper_strict.analyze_request(ClientRequest(original_text=submitted))
        fallback_unused.analyze_request.assert_not_called()

        # close() closes both primary and fallback idempotently
        await wrapper_strict.close()
        assert wrapper_strict.is_closed or primary_bad.close.await_count == 1
        primary_bad.close.assert_awaited_once()
        fallback_unused.close.assert_awaited_once()

    @pytest.mark.anyio
    async def test_pipeline_runs_with_mid_pipeline_gemini_to_groq_failover(self) -> None:
        submitted = "Users can sign in and export reports."
        doc_id = uuid4()
        doc = DocumentAnalysisContext(
            document_id=doc_id,
            filename="spec.pdf",
            file_format="PDF",
            page_count=1,
            extracted_text="[Page 1]\nExport monthly CSV compliance reports.",
            page_segments=[
                DocumentSegmentInput(page=1, label="Page 1", text="Export monthly CSV compliance reports.")
            ],
        )

        analysis_payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "CSV Compliance Exports",
                    "description": "Export monthly CSV compliance reports.",
                    "status": "CONFIRMED",
                    "source_text": "Export monthly CSV compliance reports.",
                    "clarification_needed": False,
                    "category": "Core Workflows",
                    "priority": "HIGH",
                    "source_type": "DOCUMENT",
                    "source_document_ref": "DOC-1",
                    "source_page": 1,
                    "source_label": "spec.pdf (p. 1)",
                    "is_inferred": False,
                },
                {
                    "id": "REQ-002",
                    "title": "Target Deadline",
                    "description": "Target launch date missing.",
                    "status": "MISSING",
                    "source_text": None,
                    "clarification_needed": True,
                    "category": "Testing & Deployment",
                    "priority": "MEDIUM",
                    "source_type": "AI_INFERRED",
                    "source_document_ref": None,
                    "source_page": None,
                    "source_label": None,
                    "is_inferred": True,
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
                    "question": "What is your target launch date?",
                    "priority": "MEDIUM",
                    "reason": "Needed to plan milestone delivery.",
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
            "title": "Compliance Reporting Brief",
            "summary": "Deliver CSV compliance reporting.",
            "objectives": ["Support monthly CSV compliance exports"],
            "scope_in": ["CSV Compliance Exports"],
            "scope_out": [],
            "target_users": ["Operations admins"],
            "constraints": [],
            "assumptions": ["[AI-Recommended] Target launch date pending confirmation"],
        }
        deliverables_payload = {
            "deliverables": [
                {
                    "id": "DEL-001",
                    "title": "CSV Exporter",
                    "description": "Implement monthly CSV compliance report exporter.",
                    "category": "Backend",
                    "completed": False,
                    "related_requirement_ids": ["REQ-001"],
                }
            ],
            "total_deliverables": 1,
        }

        req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent")
        gemini_calls = 0

        async def _gemini_post(*_args: object, **_kwargs: object) -> httpx.Response:
            nonlocal gemini_calls
            gemini_calls += 1
            if gemini_calls == 1:
                return _gemini_ok_response(analysis_payload)
            if gemini_calls == 2:
                return _gemini_ok_response(clarifications_payload)
            if gemini_calls == 3:
                # Simulate rate limit hitting brief step, triggering Groq fallback!
                return httpx.Response(429, request=req)
            return _gemini_ok_response(deliverables_payload)

        gemini_client = AsyncMock(spec=httpx.AsyncClient)
        gemini_client.post.side_effect = _gemini_post

        async def _groq_create(**kwargs: object) -> object:
            schema_name = kwargs["response_format"]["json_schema"]["name"]
            if schema_name == "briefready_project_brief":
                payload = brief_payload
            elif schema_name == "briefready_deliverables_response":
                payload = deliverables_payload
            else:
                payload = clarifications_payload
            return type(
                "Comp",
                (),
                {"choices": [type("Ch", (), {"finish_reason": "stop", "message": type("Msg", (), {"content": json.dumps(payload)})()})()]},
            )()

        groq_client = type(
            "GroqCli",
            (),
            {"chat": type("Chat", (), {"completions": type("C", (), {"create": AsyncMock(side_effect=_groq_create)})()})()},
        )()

        gemini = GeminiAIAnalyzer(
            api_key="gm_test", client=gemini_client, max_attempts=1, retry_backoff_seconds=0.0
        )
        groq_fb = GroqAIAnalyzer(api_key="gsk_test", client=groq_client, max_attempts=1, retry_backoff_seconds=0.0)
        failover = FailoverAIAnalyzer(primary=gemini, fallback=groq_fb)

        pipeline = PipelineService(
            analysis_service=AnalysisService(analyzer=failover),
            clarification_service=ClarificationService(generator=failover),
            brief_service=BriefService(generator=failover),
            deliverables_service=DeliverablesService(generator=failover),
        )
        result = await pipeline.run_pipeline(
            ClientRequest(original_text=submitted),
            document_contexts=[doc],
        )
        assert result.brief.title == "Compliance Reporting Brief"
        assert result.analysis.requirements[0].source_document_id == doc_id
        assert len(result.deliverables) == 1
        assert groq_client.chat.completions.create.await_count >= 1

    def test_unified_factory_routes_all_four_services_consistently(self, monkeypatch) -> None:
        analysis_service_module.clear_cached_analyzers()
        monkeypatch.setattr(analysis_service_module.settings, "ai_primary_provider", "gemini")
        monkeypatch.setattr(analysis_service_module.settings, "ai_fallback_enabled", True)
        monkeypatch.setattr(
            analysis_service_module.settings, "gemini_api_key", SecretStr("gm_factory_key")
        )
        monkeypatch.setattr(
            analysis_service_module.settings, "groq_api_key", SecretStr("gsk_factory_key")
        )

        a_svc = get_analysis_service()
        c_svc = get_clarification_service()
        b_svc = get_brief_service()
        d_svc = get_deliverables_service()

        assert isinstance(a_svc._analyzer, FailoverAIAnalyzer)
        assert a_svc._analyzer is c_svc._generator
        assert a_svc._analyzer is b_svc._generator
        assert a_svc._analyzer is d_svc._generator
        analysis_service_module.clear_cached_analyzers()

    @pytest.mark.anyio
    async def test_groq_retries_rate_limit_with_backoff_then_succeeds(self) -> None:
        submitted = "Users can log in securely."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Login",
                    "description": "Users log in securely.",
                    "status": "CONFIRMED",
                    "source_text": "Users can log in securely.",
                    "clarification_needed": False,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        sleeps: list[float] = []

        async def _fake_sleep(sec: float) -> None:
            sleeps.append(sec)

        rl_exc = groq.RateLimitError(
            "Too many requests",
            response=httpx.Response(429, headers={"Retry-After": "1"}, request=httpx.Request("POST", "https://api.groq.com")),
            body=None,
        )
        ok_comp = type(
            "Comp",
            (),
            {"choices": [type("Ch", (), {"finish_reason": "stop", "message": type("Msg", (), {"content": json.dumps(payload)})()})()]},
        )()
        mock_client = type(
            "Cli",
            (),
            {"chat": type("Chat", (), {"completions": type("C", (), {"create": AsyncMock(side_effect=[rl_exc, ok_comp])})()})()},
        )()

        analyzer = GroqAIAnalyzer(
            api_key="gsk_test",
            client=mock_client,
            max_attempts=2,
            retry_backoff_seconds=0.2,
            sleep_fn=_fake_sleep,
        )
        res = await analyzer.analyze_request(ClientRequest(original_text=submitted))
        assert res.total_requirements == 1
        assert sleeps == [1.0]
        assert mock_client.chat.completions.create.await_count == 2

    def test_settings_validate_gemini_config_fields(self) -> None:
        s = Settings(_env_file=None, gemini_api_key="   ", groq_api_key="gsk_ok")
        assert s.gemini_api_key is None
        assert s.ai_primary_provider == "gemini"
        assert s.gemini_model == "gemini-3.8-flash"
        assert s.ai_fallback_enabled is True

    @pytest.mark.anyio
    async def test_failover_circuit_breaker_skips_cooling_provider_and_clears_on_recovery(self) -> None:
        submitted = "Users can sign in."
        ok_analysis = AnalysisResponse(
            original_request=submitted,
            requirements=[
                Requirement(
                    id="REQ-001",
                    title="Login",
                    description="Users sign in.",
                    status=RequirementStatus.CONFIRMED,
                    source_text="Users can sign in.",
                    clarification_needed=False,
                )
            ],
            total_requirements=1,
            confirmed_count=1,
            unclear_count=0,
            missing_count=0,
        )
        primary = AsyncMock()
        primary.is_closed = False
        primary.model_name = "gemini-slow"
        primary.analyze_request.side_effect = AIProviderTimeoutError()

        fallback = AsyncMock()
        fallback.is_closed = False
        fallback.model_name = "openai/gpt-oss-120b"
        fallback.analyze_request.return_value = ok_analysis

        wrapper = FailoverAIAnalyzer(
            primary=primary,
            fallback=fallback,
            primary_name="gemini",
            fallback_name="groq",
        )
        # First call times out on gemini and fails over to groq
        res1 = await wrapper.analyze_request(ClientRequest(original_text=submitted))
        assert res1.total_requirements == 1
        assert primary.analyze_request.await_count == 1
        assert fallback.analyze_request.await_count == 1

        # Second call skips cooling gemini immediately and routes straight to healthy groq
        res2 = await wrapper.analyze_request(ClientRequest(original_text=submitted))
        assert res2.total_requirements == 1
        assert primary.analyze_request.await_count == 1
        assert fallback.analyze_request.await_count == 2

        # When every provider is cooling, wrapper still tries least-recently-failed as last resort
        wrapper._cooldown_until["groq"] = wrapper._cooldown_until["gemini"] + 10.0
        primary.analyze_request.side_effect = None
        primary.analyze_request.return_value = ok_analysis
        res3 = await wrapper.analyze_request(ClientRequest(original_text=submitted))
        assert res3.total_requirements == 1
        assert primary.analyze_request.await_count == 2
        assert "gemini" not in wrapper._cooldown_until

    def test_pipeline_paces_sequentially_when_failover_wraps_groq_primary(self) -> None:
        groq_primary = GroqAIAnalyzer(api_key="gsk_test", retry_backoff_seconds=0.5)
        gemini_fb = AsyncMock()
        gemini_fb.is_closed = False
        gemini_fb.model_name = "gemini-3.8-flash"
        wrapper = FailoverAIAnalyzer(
            primary=groq_primary,
            fallback=gemini_fb,
            primary_name="groq",
            fallback_name="gemini",
        )
        pipeline = PipelineService(
            analysis_service=AnalysisService(analyzer=wrapper),
            clarification_service=ClarificationService(generator=wrapper),
            brief_service=BriefService(generator=wrapper),
            deliverables_service=DeliverablesService(generator=wrapper),
        )
        assert pipeline._get_groq_tpm_pacing_seconds() > 0.0
