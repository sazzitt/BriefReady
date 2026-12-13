"""Mocked automated tests for GroqAIAnalyzer, provider wiring, and error handling."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import groq
import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import (
    AIProviderError,
    AIProviderTimeoutError,
    RateLimitExceededError,
    ServiceUnavailableError,
)
from app.main import app
from app.schemas.requirement import (
    ClientRequest,
    DocumentAnalysisContext,
    DocumentSegmentInput,
    RequirementStatus,
)
from app.services import analysis_service as analysis_service_module
from app.services.analysis_service import AnalysisService
from app.services.brief_service import BriefService
from app.services.clarification_service import ClarificationService
from app.services.deliverables_service import DeliverablesService
from app.services.document_extractor import extract_document_content
from app.services.groq_analyzer import GroqAIAnalyzer
from app.services.pipeline_service import PipelineService

client = TestClient(app)


def _mock_httpx_response(status_code: int) -> httpx.Response:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return httpx.Response(status_code=status_code, request=request)


def _mock_completion(content: str | None) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


def _valid_groq_payload(original_request: str) -> dict[str, object]:
    return {
        "original_request": original_request,
        "requirements": [
            {
                "id": "REQ-001",
                "title": "Email and Password Login",
                "description": "Users must be able to sign in with email and password.",
                "status": "CONFIRMED",
                "source_text": "users can log in with email and password",
                "clarification_needed": False,
            },
            {
                "id": "REQ-002",
                "title": "Dashboard Performance",
                "description": "Target load latency and concurrency metrics are unspecified.",
                "status": "UNCLEAR",
                "source_text": "make the dashboard super fast",
                "clarification_needed": True,
            },
            {
                "id": "REQ-003",
                "title": "Target Launch Timeline",
                "description": "Delivery deadline or target milestone dates are not provided.",
                "status": "MISSING",
                "source_text": None,
                "clarification_needed": True,
            },
        ],
        "total_requirements": 3,
        "confirmed_count": 1,
        "unclear_count": 1,
        "missing_count": 1,
    }


def _make_mock_groq_client(side_effect_or_return: object) -> SimpleNamespace:
    if isinstance(side_effect_or_return, Exception):
        create_mock = AsyncMock(side_effect=side_effect_or_return)
    else:
        create_mock = AsyncMock(return_value=side_effect_or_return)
    return SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create_mock))
    )


class TestGroqSettings:
    """Tests for Groq configuration fields in Settings."""

    def test_groq_defaults_and_blank_key_normalization(self) -> None:
        default_settings = Settings(_env_file=None)
        assert default_settings.groq_api_key is None
        assert default_settings.groq_model == "openai/gpt-oss-120b"
        assert default_settings.groq_timeout_seconds == 30.0

        blank_key_settings = Settings(_env_file=None, groq_api_key="   ")
        assert blank_key_settings.groq_api_key is None

    def test_groq_api_key_stored_as_secret_str(self) -> None:
        secret = "gsk_test_placeholder_not_real_12345"
        configured = Settings(_env_file=None, groq_api_key=secret)
        assert isinstance(configured.groq_api_key, SecretStr)
        assert secret not in repr(configured.groq_api_key)
        assert secret not in str(configured.groq_api_key)


class TestGroqAIAnalyzerUnit:
    """Unit tests for GroqAIAnalyzer with mocked AsyncGroq client."""

    @pytest.mark.anyio
    async def test_successful_groq_response_and_all_classifications(self) -> None:
        submitted_text = "Users can log in with email and password and make the dashboard super fast."
        payload = _valid_groq_payload(submitted_text)
        mock_client = _make_mock_groq_client(_mock_completion(json.dumps(payload)))

        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            model="openai/gpt-oss-120b",
            timeout_seconds=25.0,
            client=mock_client,
        )
        result = await analyzer.analyze_request(
            ClientRequest(original_text=submitted_text, project_context="B2B web portal")
        )

        assert result.original_request == submitted_text
        assert result.total_requirements == 3
        assert result.confirmed_count == 1
        assert result.unclear_count == 1
        assert result.missing_count == 1
        assert [r.status for r in result.requirements] == [
            RequirementStatus.CONFIRMED,
            RequirementStatus.UNCLEAR,
            RequirementStatus.MISSING,
        ]
        assert result.requirements[2].source_text is None

        call_kwargs = mock_client.chat.completions.create.await_args.kwargs
        assert call_kwargs["model"] == "openai/gpt-oss-120b"
        assert call_kwargs["response_format"]["type"] == "json_schema"
        assert call_kwargs["response_format"]["json_schema"]["strict"] is True

    @pytest.mark.anyio
    async def test_preserves_submitted_original_request_verbatim(self) -> None:
        submitted_text = "Users can log in with email and password and make the dashboard super fast."
        payload = _valid_groq_payload("Paraphrased dental booking calendar.")
        mock_client = _make_mock_groq_client(_mock_completion(json.dumps(payload)))

        analyzer = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=mock_client)
        result = await analyzer.analyze_request(ClientRequest(original_text=submitted_text))
        assert result.original_request == submitted_text

    @pytest.mark.anyio
    async def test_invalid_provider_json_raises_ai_provider_error(self) -> None:
        mock_client = _make_mock_groq_client(_mock_completion("{not-valid-json"))
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=mock_client)

        with pytest.raises(AIProviderError, match="invalid JSON"):
            await analyzer.analyze_request(ClientRequest(original_text="Need a CRM app."))

    @pytest.mark.anyio
    async def test_invalid_pydantic_response_raises_ai_provider_error(self) -> None:
        invalid_schema_payload = {
            "original_request": "Need a CRM app.",
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "CRM",
                    "description": "Manage contacts.",
                    "status": "INVALID_STATUS",
                    "source_text": "CRM app",
                    "clarification_needed": False,
                }
            ],
            "total_requirements": 99,
            "confirmed_count": 0,
            "unclear_count": 0,
            "missing_count": 0,
        }
        mock_client = _make_mock_groq_client(_mock_completion(json.dumps(invalid_schema_payload)))
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=mock_client)

        with pytest.raises(AIProviderError, match="schema validation"):
            await analyzer.analyze_request(ClientRequest(original_text="Need a CRM app."))

    @pytest.mark.anyio
    async def test_rate_limit_error_mapped_safely(self) -> None:
        exc = groq.RateLimitError(
            "Rate limit reached for secret_token_leak_check",
            response=_mock_httpx_response(429),
            body=None,
        )
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=_make_mock_groq_client(exc))

        with pytest.raises(RateLimitExceededError) as caught:
            await analyzer.analyze_request(ClientRequest(original_text="Need a CRM app."))
        assert caught.value.status_code == 429
        assert "secret_token_leak_check" not in caught.value.message

    @pytest.mark.anyio
    async def test_authentication_error_mapped_without_exposing_key(self, caplog: pytest.LogCaptureFixture) -> None:
        fake_secret = "gsk_super_secret_should_never_leak"
        exc = groq.AuthenticationError(
            f"Invalid API key: {fake_secret}",
            response=_mock_httpx_response(401),
            body=None,
        )
        analyzer = GroqAIAnalyzer(api_key=fake_secret, client=_make_mock_groq_client(exc))

        with caplog.at_level(logging.ERROR):
            with pytest.raises(ServiceUnavailableError) as caught:
                await analyzer.analyze_request(ClientRequest(original_text="Client secret request text."))

        assert caught.value.status_code == 503
        assert fake_secret not in caught.value.message
        assert fake_secret not in caplog.text
        assert "Client secret request text." not in caplog.text

    @pytest.mark.anyio
    async def test_timeout_error_mapped_to_504(self) -> None:
        exc = groq.APITimeoutError(
            request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        )
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=_make_mock_groq_client(exc))

        with pytest.raises(AIProviderTimeoutError) as caught:
            await analyzer.analyze_request(ClientRequest(original_text="Need a CRM app."))
        assert caught.value.status_code == 504

    @pytest.mark.anyio
    async def test_network_connection_error_mapped_to_503(self) -> None:
        exc = groq.APIConnectionError(
            message="DNS lookup failed",
            request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions"),
        )
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=_make_mock_groq_client(exc))

        with pytest.raises(ServiceUnavailableError) as caught:
            await analyzer.analyze_request(ClientRequest(original_text="Need a CRM app."))
        assert caught.value.status_code == 503
        assert "DNS lookup failed" not in caught.value.message

    @pytest.mark.anyio
    async def test_provider_500_and_unexpected_errors_mapped_safely(self) -> None:
        internal_exc = groq.InternalServerError(
            "Internal upstream stacktrace",
            response=_mock_httpx_response(500),
            body=None,
        )
        analyzer_500 = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=_make_mock_groq_client(internal_exc))
        with pytest.raises(ServiceUnavailableError):
            await analyzer_500.analyze_request(ClientRequest(original_text="Need a CRM app."))

        unexpected_exc = RuntimeError("Unexpected SDK internal failure")
        analyzer_err = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=_make_mock_groq_client(unexpected_exc))
        with pytest.raises(AIProviderError) as caught:
            await analyzer_err.analyze_request(ClientRequest(original_text="Need a CRM app."))
        assert caught.value.status_code == 502
        assert "Unexpected SDK internal failure" not in caught.value.message


class TestAnalyzeEndpointWithGroqWiring:
    """End-to-end FastAPI tests for provider wiring via get_analysis_service."""

    def test_missing_api_key_preserves_503_behavior(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(analysis_service_module.settings, "groq_api_key", None)
        analysis_service_module.clear_cached_analyzers()

        response = client.post(
            "/api/v1/analyze",
            json={"original_text": "Need an invoice tracking system."},
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

    def test_configured_api_key_reuses_analyzer_and_returns_200(self, monkeypatch: pytest.MonkeyPatch) -> None:
        submitted = "Users can log in with email and password and make the dashboard super fast."
        payload = _valid_groq_payload(submitted)
        mock_client = _make_mock_groq_client(_mock_completion(json.dumps(payload)))

        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_mock_configured_key"),
        )
        monkeypatch.setattr(analysis_service_module.settings, "groq_model", "openai/gpt-oss-120b")
        monkeypatch.setattr(analysis_service_module.settings, "groq_timeout_seconds", 30.0)
        analysis_service_module.clear_cached_analyzers()

        # Verify caching on _get_cached_groq_analyzer with patched AsyncGroq
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: mock_client)
        service_one = analysis_service_module.get_analysis_service()
        service_two = analysis_service_module.get_analysis_service()
        assert service_one._analyzer is service_two._analyzer

        response = client.post(
            "/api/v1/analyze",
            headers={"Origin": "http://localhost:5173"},
            json={"original_text": submitted},
        )
        assert response.status_code == 200
        assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
        body = response.json()
        assert body["original_request"] == submitted
        assert body["total_requirements"] == 3
        assert body["confirmed_count"] == 1
        assert body["unclear_count"] == 1
        assert body["missing_count"] == 1
        analysis_service_module.clear_cached_analyzers()

    def test_endpoint_maps_provider_rate_limit_and_timeout_to_json_error(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_mock_error_key"),
        )
        analysis_service_module.clear_cached_analyzers()

        rate_limit_exc = groq.RateLimitError(
            "429 Too Many Requests",
            response=_mock_httpx_response(429),
            body=None,
        )
        monkeypatch.setattr(
            "app.services.groq_analyzer.AsyncGroq",
            lambda **kwargs: _make_mock_groq_client(rate_limit_exc),
        )
        resp_429 = client.post(
            "/api/v1/analyze",
            json={"original_text": "Build an admin portal."},
        )
        assert resp_429.status_code == 429
        assert resp_429.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"

        analysis_service_module.clear_cached_analyzers()
        timeout_exc = groq.APITimeoutError(
            request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        )
        monkeypatch.setattr(
            "app.services.groq_analyzer.AsyncGroq",
            lambda **kwargs: _make_mock_groq_client(timeout_exc),
        )
        resp_504 = client.post(
            "/api/v1/analyze",
            json={"original_text": "Build an admin portal."},
        )
        assert resp_504.status_code == 504
        assert resp_504.json()["error"]["code"] == "AI_PROVIDER_TIMEOUT"
        analysis_service_module.clear_cached_analyzers()


class TestGroqCompletionResilienceAndRetries:
    """Regression tests for Groq truncation, schema failure, bounded retries, and recovery."""

    @pytest.mark.anyio
    async def test_recovers_after_json_validate_failed_truncation_with_boosted_tokens(self) -> None:
        submitted_text = "Users can log in with email and password and make the dashboard super fast."
        valid_json = json.dumps(_valid_groq_payload(submitted_text))
        trunc_exc = groq.BadRequestError(
            "max completion tokens reached",
            response=_mock_httpx_response(400),
            body={
                "error": {
                    "message": (
                        "max completion tokens reached before generating a valid document: "
                        "the output was truncated to fit max_completion_tokens"
                    ),
                    "type": "invalid_request_error",
                    "code": "json_validate_failed",
                    "failed_generation": '{"original_request": "secret_prompt_fragment',
                }
            },
        )
        create_mock = AsyncMock(side_effect=[trunc_exc, _mock_completion(valid_json)])
        mock_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create_mock)))

        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            model="openai/gpt-oss-120b",
            client=mock_client,
            max_completion_tokens=4096,
            reasoning_effort="low",
            max_attempts=2,
        )
        result = await analyzer.analyze_request(ClientRequest(original_text=submitted_text))
        assert result.total_requirements == 3
        assert create_mock.await_count == 2
        first_kwargs = create_mock.await_args_list[0].kwargs
        second_kwargs = create_mock.await_args_list[1].kwargs
        assert first_kwargs["max_completion_tokens"] == 4096
        assert first_kwargs["reasoning_effort"] == "low"
        assert second_kwargs["max_completion_tokens"] == 12288

    @pytest.mark.anyio
    async def test_json_validate_failed_schema_error_falls_back_to_json_object_strict_pydantic(self) -> None:
        submitted_text = "Users can log in with email and password and make the dashboard super fast."
        fenced_valid = "```json\n" + json.dumps(_valid_groq_payload(submitted_text)) + "\n```"
        schema_exc = groq.BadRequestError(
            "schema validation rejected",
            response=_mock_httpx_response(400),
            body={"error": {"message": "JSON schema mismatch", "code": "json_validate_failed"}},
        )
        create_mock = AsyncMock(side_effect=[schema_exc, _mock_completion(fenced_valid)])
        mock_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create_mock)))

        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            model="openai/gpt-oss-120b",
            client=mock_client,
            max_attempts=2,
        )
        result = await analyzer.analyze_request(ClientRequest(original_text=submitted_text))
        assert result.total_requirements == 3
        assert create_mock.await_args_list[0].kwargs["response_format"]["type"] == "json_schema"
        assert create_mock.await_args_list[1].kwargs["response_format"] == {"type": "json_object"}

    @pytest.mark.anyio
    async def test_truncation_exhaustion_empty_and_context_limit_fail_safely(self) -> None:
        trunc_exc = groq.BadRequestError(
            "max completion tokens reached",
            response=_mock_httpx_response(400),
            body={
                "error": {
                    "message": "max completion tokens reached before generating a valid document",
                    "code": "json_validate_failed",
                }
            },
        )
        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            client=_make_mock_groq_client(trunc_exc),
            max_attempts=2,
        )
        with pytest.raises(AIProviderError, match="completion token limit"):
            await analyzer.analyze_request(ClientRequest(original_text="Need a CRM app."))

        # Context-length errors must fail immediately without redundant retry
        ctx_exc = groq.BadRequestError(
            "Please reduce context length",
            response=_mock_httpx_response(400),
            body={"error": {"message": "context length exceeded", "code": "context_length_exceeded"}},
        )
        ctx_mock = _make_mock_groq_client(ctx_exc)
        analyzer_ctx = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=ctx_mock, max_attempts=2)
        with pytest.raises(AIProviderError, match="context limit"):
            await analyzer_ctx.analyze_request(ClientRequest(original_text="Need a CRM app."))
        assert ctx_mock.chat.completions.create.await_count == 1

        # finish_reason == "length" raises clear error after retries exhaust
        length_completion = SimpleNamespace(
            choices=[SimpleNamespace(finish_reason="length", message=SimpleNamespace(content='{"partial":'))]
        )
        analyzer_len = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            client=_make_mock_groq_client(length_completion),
            max_attempts=2,
        )
        with pytest.raises(AIProviderError, match="completion token limit"):
            await analyzer_len.analyze_request(ClientRequest(original_text="Need a CRM app."))

        # Non-reasoning model skips reasoning_effort kwarg cleanly
        submitted = "Users can log in with email and password and make the dashboard super fast."
        non_reason_client = _make_mock_groq_client(_mock_completion(json.dumps(_valid_groq_payload(submitted))))
        analyzer_llama = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            model="llama-3.3-70b-versatile",
            client=non_reason_client,
        )
        await analyzer_llama.analyze_request(ClientRequest(original_text=submitted))
        llama_kwargs = non_reason_client.chat.completions.create.await_args.kwargs
        assert "reasoning_effort" not in llama_kwargs
        assert llama_kwargs["max_completion_tokens"] == 8192


def _build_synthetic_multipage_pdf(pages: list[str]) -> bytes:
    """Build a minimal valid multi-page PDF 1.4 buffer with selectable text."""
    objects: list[bytes] = []
    page_ids: list[int] = []
    content_ids: list[int] = []
    next_id = 4
    for _ in pages:
        page_ids.append(next_id)
        content_ids.append(next_id + 1)
        next_id += 2

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>\nendobj\n".encode("ascii"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for pid, cid, page_text in zip(page_ids, content_ids, pages, strict=True):
        lines = [line.strip() for line in page_text.splitlines() if line.strip()] or [" "]
        cmds = ["BT", "/F1 12 Tf", "72 720 Td"]
        for idx, line in enumerate(lines):
            if idx > 0:
                cmds.append("0 -18 Td")
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            cmds.append(f"({escaped}) Tj")
        cmds.append("ET")
        stream_bytes = "\n".join(cmds).encode("latin-1", errors="replace")
        objects.append(
            f"{pid} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {cid} 0 R >>\nendobj\n".encode("ascii")
        )
        objects.append(
            f"{cid} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(buf)


class TestSourceEvidenceGroundingAndBriefResilience:
    """Regression suite for PDF/DOCX evidence normalization, attribution, and bounded grounding retries."""

    @pytest.mark.anyio
    async def test_exact_matching_evidence_preserves_quote_and_attribution(self) -> None:
        doc_id = uuid4()
        doc = DocumentAnalysisContext(
            document_id=doc_id,
            filename="exact_spec.pdf",
            file_format="PDF",
            page_count=2,
            extracted_text="[Page 1]\nProject overview.\n\n[Page 2]\nSupport SAML 2.0 single sign-on for staff.",
            page_segments=[
                DocumentSegmentInput(page=1, label="Page 1", text="Project overview."),
                DocumentSegmentInput(page=2, label="Page 2", text="Support SAML 2.0 single sign-on for staff."),
            ],
        )
        submitted = "Build staff portal from attached spec."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "SAML 2.0 SSO",
                    "description": "Authenticate staff members via SAML 2.0 single sign-on.",
                    "status": "CONFIRMED",
                    "source_text": "Support SAML 2.0 single sign-on for staff.",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 2,
                    "source_label": "exact_spec.pdf (p. 2)",
                    "is_inferred": False,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            client=_make_mock_groq_client(_mock_completion(json.dumps(payload))),
        )
        result = await analyzer.analyze_request(
            ClientRequest(original_text=submitted),
            document_contexts=[doc],
        )
        req = result.requirements[0]
        assert req.source_text == "Support SAML 2.0 single sign-on for staff."
        assert req.source_document_id == doc_id
        assert req.source_page == 2
        assert req.source_label == "exact_spec.pdf (p. 2)"
        assert req.is_inferred is False

    @pytest.mark.anyio
    async def test_whitespace_unicode_ligature_and_linewrap_normalization_preserves_quote(self) -> None:
        doc_id = uuid4()
        pages = [
            "Phase 1 \u2013 Discovery\nDefine user pro\ufb01les and access work\ufb02ows.",
            "System must handle real-\ntime audit logging and role-\nbased SSO across tenants.",
            "with automated failover and \u201c99.9%\u201d availability\u00a0SLA.",
        ]
        doc = DocumentAnalysisContext(
            document_id=doc_id,
            filename="typography_spec.pdf",
            file_format="PDF",
            page_count=3,
            extracted_text="\n\n".join(f"[Page {i}]\n{txt}" for i, txt in enumerate(pages, start=1)),
            page_segments=[DocumentSegmentInput(page=i, label=f"Page {i}", text=txt) for i, txt in enumerate(pages, start=1)],
        )
        submitted = "Review uploaded PDF specification."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Profiles and Workflows",
                    "description": "Define user profiles and access workflows.",
                    "status": "CONFIRMED",
                    "source_text": "Phase 1 - Discovery Define user profiles and access workflows.",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 1,
                    "source_label": "typography_spec.pdf (p. 1)",
                    "is_inferred": False,
                },
                {
                    "id": "REQ-002",
                    "title": "Real-time Logging and Role-based SSO",
                    "description": "Provide real-time audit logging and role-based SSO.",
                    "status": "CONFIRMED",
                    "source_text": "handle real-time audit logging and role-based SSO across tenants.",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 2,
                    "source_label": "typography_spec.pdf (p. 2)",
                    "is_inferred": False,
                },
                {
                    "id": "REQ-003",
                    "title": "High Availability SLA",
                    "description": "Maintain 99.9% uptime across tenants.",
                    "status": "CONFIRMED",
                    "source_text": 'across tenants. with automated failover and "99.9%" availability SLA.',
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 2,
                    "source_label": "typography_spec.pdf (p. 2)",
                    "is_inferred": False,
                },
            ],
            "total_requirements": 3,
            "confirmed_count": 3,
            "unclear_count": 0,
            "missing_count": 0,
        }
        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            client=_make_mock_groq_client(_mock_completion(json.dumps(payload))),
        )
        result = await analyzer.analyze_request(
            ClientRequest(original_text=submitted),
            document_contexts=[doc],
        )
        # Original clean model quotes preserved while Unicode/ligatures/line-wrap match strictly
        assert result.requirements[0].source_text == "Phase 1 - Discovery Define user profiles and access workflows."
        assert result.requirements[0].source_page == 1
        assert result.requirements[1].source_page == 2
        assert result.requirements[2].source_page == 2
        assert all(r.source_document_id == doc_id for r in result.requirements)

    @pytest.mark.anyio
    async def test_invalid_quotation_rejected_after_bounded_retries(self) -> None:
        doc = DocumentAnalysisContext(
            document_id=uuid4(),
            filename="portal_spec.pdf",
            file_format="PDF",
            page_count=1,
            extracted_text="[Page 1]\nProvide a customer support ticket dashboard.",
            page_segments=[DocumentSegmentInput(page=1, label="Page 1", text="Provide a customer support ticket dashboard.")],
        )
        submitted = "Build a customer support dashboard."
        bad_payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Crypto Payouts",
                    "description": "Integrate blockchain payouts.",
                    "status": "CONFIRMED",
                    "source_text": "Support automated Ethereum and USDC payouts.",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 1,
                    "source_label": "portal_spec.pdf (p. 1)",
                    "is_inferred": False,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        mock_client = _make_mock_groq_client(_mock_completion(json.dumps(bad_payload)))
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=mock_client, max_attempts=2)

        with pytest.raises(AIProviderError, match="ungrounded source evidence"):
            await analyzer.analyze_request(
                ClientRequest(original_text=submitted),
                document_contexts=[doc],
            )
        assert mock_client.chat.completions.create.await_count == 2

    @pytest.mark.anyio
    async def test_wrong_page_reference_and_wrong_document_id_corrected_deterministically(self) -> None:
        doc1_id = uuid4()
        doc2_id = uuid4()
        doc1 = DocumentAnalysisContext(
            document_id=doc1_id,
            filename="security_spec.pdf",
            file_format="PDF",
            page_count=3,
            extracted_text="[Page 1]\nIntroduction\n\n[Page 2]\nEnforce TOTP multi\u2010factor authentication for admins.\n\n[Page 3]\nRetain audit trails for 365 days.",
            page_segments=[
                DocumentSegmentInput(page=1, label="Page 1", text="Introduction"),
                DocumentSegmentInput(page=2, label="Page 2", text="Enforce TOTP multi\u2010factor authentication for admins."),
                DocumentSegmentInput(page=3, label="Page 3", text="Retain audit trails for 365 days."),
            ],
        )
        doc2 = DocumentAnalysisContext(
            document_id=doc2_id,
            filename="budget_notes.pdf",
            file_format="PDF",
            page_count=1,
            extracted_text="[Page 1]\nBudget is capped at $30,000.",
            page_segments=[DocumentSegmentInput(page=1, label="Page 1", text="Budget is capped at $30,000.")],
        )
        submitted = "Web portal must support mobile responsive views."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Admin MFA",
                    "description": "Admins require TOTP MFA.",
                    "status": "CONFIRMED",
                    "source_text": "Enforce TOTP multi-factor authentication for admins.",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-2",  # Wrong doc ID
                    "source_page": 99,  # Wrong page number
                    "source_label": "budget_notes.pdf (p. 99)",
                    "is_inferred": False,
                },
                {
                    "id": "REQ-002",
                    "title": "Responsive Layout",
                    "description": "Mobile responsive layout required.",
                    "status": "CONFIRMED",
                    "source_text": "Web portal must support mobile responsive views.",
                    "clarification_needed": False,
                    "source_document_ref": str(uuid4()),  # Unknown UUID for client-request quote
                    "source_page": 2,
                    "source_label": "bogus.pdf (p. 2)",
                    "is_inferred": False,
                },
            ],
            "total_requirements": 2,
            "confirmed_count": 2,
            "unclear_count": 0,
            "missing_count": 0,
        }
        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            client=_make_mock_groq_client(_mock_completion(json.dumps(payload))),
        )
        result = await analyzer.analyze_request(
            ClientRequest(original_text=submitted),
            document_contexts=[doc1, doc2],
        )
        r1, r2 = result.requirements
        assert r1.source_document_id == doc1_id
        assert r1.source_page == 2
        assert r1.source_label == "security_spec.pdf (p. 2)"

        assert r2.source_document_id is None
        assert r2.source_page is None
        assert r2.source_label == "Client Request"

    @pytest.mark.anyio
    async def test_missing_evidence_handling_rejects_unbacked_confirmed_and_preserves_missing(self) -> None:
        submitted = "Build an internal analytics dashboard."
        confirmed_without_quote = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Confirmed Without Source",
                    "description": "Claimed confirmed despite missing quote.",
                    "status": "CONFIRMED",
                    "source_text": None,
                    "clarification_needed": False,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        analyzer_reject = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            client=_make_mock_groq_client(_mock_completion(json.dumps(confirmed_without_quote))),
            max_attempts=1,
        )
        with pytest.raises(AIProviderError, match="ungrounded source evidence"):
            await analyzer_reject.analyze_request(ClientRequest(original_text=submitted))

        genuinely_missing = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Analytics Dashboard",
                    "description": "Build internal analytics dashboard.",
                    "status": "CONFIRMED",
                    "source_text": "Build an internal analytics dashboard.",
                    "clarification_needed": False,
                },
                {
                    "id": "REQ-002",
                    "title": "Launch Deadline",
                    "description": "Deadline is absent from the request.",
                    "status": "MISSING",
                    "source_text": None,
                    "clarification_needed": True,
                },
            ],
            "total_requirements": 2,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 1,
        }
        analyzer_ok = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            client=_make_mock_groq_client(_mock_completion(json.dumps(genuinely_missing))),
        )
        res = await analyzer_ok.analyze_request(ClientRequest(original_text=submitted))
        assert res.requirements[1].status == RequirementStatus.MISSING
        assert res.requirements[1].source_text is None
        assert res.requirements[1].source_document_id is None
        assert res.requirements[1].source_page is None

    @pytest.mark.anyio
    async def test_multipage_pdf_brief_generation_pipeline_recovers_on_bounded_retry(self) -> None:
        pdf_bytes = _build_synthetic_multipage_pdf(
            [
                "Project Scope: Build a B2B client onboarding portal with role-based permissions.",
                "Reporting: Export monthly compliance reports as CSV and PDF files.",
                "Timeline: Target launch timeline is flexible depending on discovery.",
            ]
        )
        extracted = await extract_document_content(
            pdf_bytes,
            file_format="PDF",
            max_chars=100_000,
            max_pages=20,
        )
        assert extracted.extraction_status == "COMPLETED"
        assert extracted.page_count == 3

        doc_id = uuid4()
        doc_ctx = DocumentAnalysisContext(
            document_id=doc_id,
            filename="multipage_onboarding.pdf",
            file_format="PDF",
            page_count=extracted.page_count,
            extracted_text=extracted.extracted_text or "",
            page_segments=[
                {"page": seg.page, "label": seg.label, "text": seg.text}
                for seg in extracted.page_segments
            ],
        )
        submitted = "Please analyze the attached multi-page onboarding PDF."

        # Attempt 1 paraphrases REQ-001; Attempt 2 obeys corrective grounding prompt
        ungrounded_analysis = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Onboarding Portal",
                    "description": "Role-based B2B portal.",
                    "status": "CONFIRMED",
                    "source_text": "Create a custom portal for enterprise customers ... with admin tiers.",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 1,
                    "source_label": "multipage_onboarding.pdf (p. 1)",
                    "is_inferred": False,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        grounded_analysis = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Onboarding Portal",
                    "description": "B2B client onboarding portal with role-based permissions.",
                    "status": "CONFIRMED",
                    "source_text": "Build a B2B client onboarding portal with role-based permissions.",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 1,
                    "source_label": "multipage_onboarding.pdf (p. 1)",
                    "is_inferred": False,
                },
                {
                    "id": "REQ-002",
                    "title": "Compliance Exports",
                    "description": "Export monthly compliance reports as CSV and PDF files.",
                    "status": "CONFIRMED",
                    "source_text": "Export monthly compliance reports as CSV and PDF files.",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 2,
                    "source_label": "multipage_onboarding.pdf (p. 2)",
                    "is_inferred": False,
                },
                {
                    "id": "REQ-003",
                    "title": "Flexible Timeline",
                    "description": "Target launch timeline depends on discovery.",
                    "status": "UNCLEAR",
                    "source_text": "Target launch timeline is flexible depending on discovery.",
                    "clarification_needed": True,
                    "source_document_ref": "DOC-1",
                    "source_page": 3,
                    "source_label": "multipage_onboarding.pdf (p. 3)",
                    "is_inferred": False,
                },
                {
                    "id": "REQ-004",
                    "title": "Approved Budget",
                    "description": "Budget is missing from the submitted materials.",
                    "status": "MISSING",
                    "source_text": None,
                    "clarification_needed": True,
                    "source_document_ref": None,
                    "source_page": None,
                    "source_label": None,
                    "is_inferred": True,
                },
            ],
            "total_requirements": 4,
            "confirmed_count": 2,
            "unclear_count": 1,
            "missing_count": 1,
        }
        clarifications_payload = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "What target launch date and approved budget range apply?",
                    "priority": "HIGH",
                    "reason": "Needed to lock schedule and resourcing.",
                    "related_requirement_ids": ["REQ-003", "REQ-004"],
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
            "title": "B2B Client Onboarding Portal Brief",
            "summary": "Deliver a role-based B2B onboarding portal with monthly CSV/PDF compliance exports.",
            "objectives": [
                "Launch role-based B2B client onboarding portal",
                "Enable CSV and PDF monthly compliance exports",
            ],
            "scope_in": [
                "Onboarding Portal with role-based permissions",
                "Compliance Exports in CSV and PDF formats",
            ],
            "scope_out": [],
            "target_users": ["B2B clients", "Internal administrators"],
            "constraints": [],
            "assumptions": [
                "Pending confirmation: Target launch timeline and approved project budget.",
            ],
        }
        deliverables_payload = {
            "deliverables": [
                {
                    "id": "DEL-001",
                    "title": "Role-Based Onboarding Portal",
                    "description": "Implement onboarding workflow and role permissions.",
                    "category": "Application",
                    "completed": False,
                    "related_requirement_ids": ["REQ-001"],
                },
                {
                    "id": "DEL-002",
                    "title": "Compliance Report Exporter",
                    "description": "Support monthly CSV and PDF compliance exports.",
                    "category": "Reporting",
                    "completed": False,
                    "related_requirement_ids": ["REQ-002"],
                },
            ],
            "total_deliverables": 2,
        }

        analysis_calls = 0

        async def _route_calls(**kwargs: object) -> SimpleNamespace:
            nonlocal analysis_calls
            schema_name = kwargs["response_format"]["json_schema"]["name"]
            if schema_name == "briefready_analysis_response":
                analysis_calls += 1
                if analysis_calls == 1:
                    return _mock_completion(json.dumps(ungrounded_analysis))
                sent_user = kwargs["messages"][1]["content"]
                assert "CORRECTION REQUIRED FOR RETRY (REQ-001)" in sent_user
                return _mock_completion(json.dumps(grounded_analysis))
            if schema_name == "briefready_clarifications_response":
                return _mock_completion(json.dumps(clarifications_payload))
            if schema_name == "briefready_project_brief":
                return _mock_completion(json.dumps(brief_payload))
            if schema_name == "briefready_deliverables_response":
                return _mock_completion(json.dumps(deliverables_payload))
            raise AssertionError(f"Unexpected schema call: {schema_name}")

        mock_client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(side_effect=_route_calls)))
        )
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=mock_client, max_attempts=2)
        pipeline = PipelineService(
            analysis_service=AnalysisService(analyzer=analyzer),
            clarification_service=ClarificationService(generator=analyzer),
            brief_service=BriefService(generator=analyzer),
            deliverables_service=DeliverablesService(generator=analyzer),
        )

        result = await pipeline.run_pipeline(
            ClientRequest(original_text=submitted),
            document_contexts=[doc_ctx],
        )

        assert analysis_calls == 2
        assert result.brief.title == "B2B Client Onboarding Portal Brief"
        assert len(result.deliverables) == 2
        assert [r.source_page for r in result.analysis.requirements] == [1, 2, 3, None]
        assert result.analysis.requirements[0].source_document_id == doc_id
        assert result.analysis.requirements[1].source_document_id == doc_id
        assert result.analysis.requirements[2].source_document_id == doc_id
        assert result.analysis.requirements[3].source_document_id is None
        assert result.analysis.requirements[3].is_inferred is True

    @pytest.mark.anyio
    async def test_pdf_slash_hyphen_spacing_tight_parenthetical_skip_and_project_context(self) -> None:
        doc_id = uuid4()
        pages = [
            "Deliver modern UI / UX workflows with real - time sync and export support.",
            "Support role-based (RBAC v2) access control for workspace admins and auditors.",
        ]
        doc = DocumentAnalysisContext(
            document_id=doc_id,
            filename="multisource_spacing_spec.pdf",
            file_format="PDF",
            page_count=2,
            extracted_text="\n\n".join(f"[Page {i}]\n{txt}" for i, txt in enumerate(pages, start=1)),
            page_segments=[
                DocumentSegmentInput(page=i, label=f"Page {i}", text=txt)
                for i, txt in enumerate(pages, start=1)
            ],
        )
        submitted = "Build B2B web platform from the attached PDF."
        project_ctx = "Deploy exclusively inside regulated EU healthcare tenants."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Modern UI/UX and Real-Time Sync",
                    "description": "Provide UI/UX workflows and real-time sync.",
                    "status": "CONFIRMED",
                    "source_text": "modern UI/UX workflows with real-time sync",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 2,  # Intentionally off by +1 like production failure
                    "source_label": "multisource_spacing_spec.pdf (p. 2)",
                    "is_inferred": False,
                    "source_type": "DOCUMENT",
                },
                {
                    "id": "REQ-002",
                    "title": "Role-Based Access Control",
                    "description": "Support RBAC for admins and auditors.",
                    "status": "CONFIRMED",
                    "source_text": "Support role-based access control for workspace admins and auditors.",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 2,
                    "source_label": "multisource_spacing_spec.pdf (p. 2)",
                    "is_inferred": False,
                    "source_type": "DOCUMENT",
                },
                {
                    "id": "REQ-003",
                    "title": "EU Regulated Deployment Context",
                    "description": "Deploy for regulated EU healthcare tenants.",
                    "status": "CONFIRMED",
                    "source_text": "regulated EU healthcare tenants",
                    "clarification_needed": False,
                    "source_document_ref": None,
                    "source_page": None,
                    "source_label": "Project Context",
                    "is_inferred": False,
                    "source_type": "USER_INPUT",
                },
            ],
            "total_requirements": 3,
            "confirmed_count": 3,
            "unclear_count": 0,
            "missing_count": 0,
        }
        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            client=_make_mock_groq_client(_mock_completion(json.dumps(payload))),
            max_attempts=1,
        )
        result = await analyzer.analyze_request(
            ClientRequest(original_text=submitted, project_context=project_ctx),
            document_contexts=[doc],
        )
        r1, r2, r3 = result.requirements
        assert r1.source_document_id == doc_id
        assert r1.source_page == 1
        assert r1.source_type == "DOCUMENT"
        assert r2.source_document_id == doc_id
        assert r2.source_page == 2
        assert r2.source_type == "DOCUMENT"
        assert r3.source_document_id is None
        assert r3.source_page is None
        assert r3.source_label == "Project Context"
        assert r3.source_type == "USER_INPUT"

    @pytest.mark.anyio
    async def test_rejects_paraphrased_stitched_and_confirmed_ai_inferred_evidence(self) -> None:
        doc_id = uuid4()
        page_text = (
            "Section 1 introduces mobile push notifications for urgent billing alerts.\n"
            + ("filler clause details across unrelated paragraphs " * 8)
            + "Section 2 defines encrypted backup retention for compliance reports."
        )
        doc = DocumentAnalysisContext(
            document_id=doc_id,
            filename="strict_guard_spec.pdf",
            file_format="PDF",
            page_count=1,
            extracted_text=f"[Page 1]\n{page_text}",
            page_segments=[DocumentSegmentInput(page=1, label="Page 1", text=page_text)],
        )
        submitted = "Build portal from specification."

        # 1) Paraphrased quote with unmatched words must still be rejected
        paraphrased = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Push Notifications",
                    "description": "Send mobile alerts for invoices.",
                    "status": "CONFIRMED",
                    "source_text": "send smartphone alerts whenever billing events trigger",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 1,
                    "source_label": "strict_guard_spec.pdf (p. 1)",
                    "is_inferred": False,
                    "source_type": "DOCUMENT",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        with pytest.raises(AIProviderError, match="ungrounded source evidence"):
            await GroqAIAnalyzer(
                api_key="gsk_mock_only_key",
                client=_make_mock_groq_client(_mock_completion(json.dumps(paraphrased))),
                max_attempts=1,
            ).analyze_request(ClientRequest(original_text=submitted), document_contexts=[doc])

        # 2) Distant stitched phrases (> max_gap apart on the same page) must still be rejected
        stitched = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Billing Notifications and Backups",
                    "description": "Stitched distant phrases.",
                    "status": "CONFIRMED",
                    "source_text": "mobile push notifications for urgent encrypted backup retention for compliance",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 1,
                    "source_label": "strict_guard_spec.pdf (p. 1)",
                    "is_inferred": False,
                    "source_type": "DOCUMENT",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        with pytest.raises(AIProviderError, match="ungrounded source evidence"):
            await GroqAIAnalyzer(
                api_key="gsk_mock_only_key",
                client=_make_mock_groq_client(_mock_completion(json.dumps(stitched))),
                max_attempts=1,
            ).analyze_request(ClientRequest(original_text=submitted), document_contexts=[doc])

        # 3) AI_INFERRED / is_inferred=True must NEVER be allowed as CONFIRMED
        ai_inferred_confirmed = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "SSO Recommendation",
                    "description": "Recommended enterprise SSO.",
                    "status": "CONFIRMED",
                    "source_text": "Build portal from specification.",
                    "clarification_needed": False,
                    "source_document_ref": None,
                    "source_page": None,
                    "source_label": None,
                    "is_inferred": True,
                    "source_type": "AI_INFERRED",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        with pytest.raises(AIProviderError, match="inferred recommendation as confirmed"):
            await GroqAIAnalyzer(
                api_key="gsk_mock_only_key",
                client=_make_mock_groq_client(_mock_completion(json.dumps(ai_inferred_confirmed))),
                max_attempts=1,
            ).analyze_request(ClientRequest(original_text=submitted), document_contexts=[doc])

    @pytest.mark.anyio
    async def test_413_tpm_rate_limit_maps_to_rate_limit_exceeded_and_retry_lists_beyond_five_ids(self) -> None:
        # Groq returns HTTP 413 with error_code="rate_limit_exceeded" for TPM bursts; must not mimic context limit
        tpm_exc = groq.APIStatusError(
            "Request too large for model on tokens per minute (TPM)",
            response=_mock_httpx_response(413),
            body={
                "error": {
                    "message": "Request too large for model openai/gpt-oss-120b on tokens per minute (TPM): Limit 8000, Requested 8120.",
                    "type": "tokens",
                    "code": "rate_limit_exceeded",
                }
            },
        )
        analyzer_tpm = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            client=_make_mock_groq_client(tpm_exc),
            max_attempts=2,
        )
        with pytest.raises(RateLimitExceededError):
            await analyzer_tpm.analyze_request(ClientRequest(original_text="Need a CRM app."))

        # Retry feedback must surface more than 5 failing requirement IDs (e.g. REQ-007)
        submitted = "Build portal with seven confirmed requirements."
        seven_bad = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": f"REQ-00{i}",
                    "title": f"Req {i}",
                    "description": f"Paraphrased item {i}.",
                    "status": "CONFIRMED",
                    "source_text": f"Completely fabricated requirement wording number {i}.",
                    "clarification_needed": False,
                }
                for i in range(1, 8)
            ],
            "total_requirements": 7,
            "confirmed_count": 7,
            "unclear_count": 0,
            "missing_count": 0,
        }
        fixed = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Portal Requirement",
                    "description": "Build portal with seven confirmed requirements.",
                    "status": "CONFIRMED",
                    "source_text": "Build portal with seven confirmed requirements.",
                    "clarification_needed": False,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        mock_client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=AsyncMock(
                        side_effect=[
                            _mock_completion(json.dumps(seven_bad)),
                            _mock_completion(json.dumps(fixed)),
                        ]
                    )
                )
            )
        )
        analyzer_retry = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=mock_client, max_attempts=2)
        res = await analyzer_retry.analyze_request(ClientRequest(original_text=submitted))
        assert res.total_requirements == 1
        second_prompt = mock_client.chat.completions.create.await_args_list[1].kwargs["messages"][1]["content"]
        assert "REQ-007" in second_prompt
