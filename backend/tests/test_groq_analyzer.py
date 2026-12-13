"""Mocked automated tests for GroqAIAnalyzer, provider wiring, and error handling."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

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
from app.schemas.requirement import ClientRequest, RequirementStatus
from app.services import analysis_service as analysis_service_module
from app.services.groq_analyzer import GroqAIAnalyzer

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
