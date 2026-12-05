"""Security, client lifecycle, and source-text grounding audit tests."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import groq
import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.exceptions import AIProviderError, ServiceUnavailableError
from app.main import app, create_application
from app.schemas.requirement import ClientRequest
from app.services import analysis_service as analysis_service_module
from app.services.groq_analyzer import GroqAIAnalyzer


def _mock_httpx_response(status_code: int) -> httpx.Response:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return httpx.Response(status_code=status_code, request=request)


def _mock_completion(payload: dict[str, object]) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))]
    )


class TestAsyncGroqLifecycle:
    """Verify caching, lifespan shutdown closing, and restart safety."""

    def test_lifespan_closes_cached_client_and_allows_clean_restart(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        created_clients: list[SimpleNamespace] = []

        def _make_closeable_client(**kwargs: object) -> SimpleNamespace:
            payload = {
                "original_request": "Users log in with email.",
                "requirements": [
                    {
                        "id": "REQ-001",
                        "title": "Email Login",
                        "description": "Users authenticate with email.",
                        "status": "CONFIRMED",
                        "source_text": "Users log in with email.",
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
                        create=AsyncMock(return_value=_mock_completion(payload))
                    )
                ),
                close=AsyncMock(),
            )
            created_clients.append(mock_client)
            return mock_client

        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_lifecycle_test_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", _make_closeable_client)
        analysis_service_module.clear_cached_analyzers()

        # First app lifecycle: two requests reuse one client, then shutdown closes it
        with TestClient(create_application()) as test_client:
            r1 = test_client.post("/api/v1/analyze", json={"original_text": "Users log in with email."})
            r2 = test_client.post("/api/v1/analyze", json={"original_text": "Users log in with email."})
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert len(created_clients) == 1
            assert created_clients[0].close.await_count == 0

        assert created_clients[0].close.await_count == 1

        # Second app lifecycle: creates a fresh open client instead of reusing the closed one
        with TestClient(create_application()) as test_client:
            r3 = test_client.post("/api/v1/analyze", json={"original_text": "Users log in with email."})
            assert r3.status_code == 200
            assert len(created_clients) == 2
            assert created_clients[1].close.await_count == 0

        assert created_clients[1].close.await_count == 1
        analysis_service_module.clear_cached_analyzers()

    @pytest.mark.anyio
    async def test_close_is_idempotent_and_shutdown_handles_empty_or_failing_close(self) -> None:
        analysis_service_module.clear_cached_analyzers()
        # Safe when no clients exist
        await analysis_service_module.close_analysis_resources()

        close_mock = AsyncMock()
        mock_client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock())),
            close=close_mock,
        )
        analyzer = GroqAIAnalyzer(api_key="gsk_idempotent_key", client=mock_client)
        await analyzer.close()
        await analyzer.close()
        assert analyzer.is_closed is True
        assert close_mock.await_count == 1

        with pytest.raises(ServiceUnavailableError):
            await analyzer.analyze_request(ClientRequest(original_text="Any valid request."))

        # Safe when a cached client's close() raises an exception during shutdown
        failing_client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock())),
            close=AsyncMock(side_effect=RuntimeError("close failed")),
        )
        analysis_service_module._analyzer_registry[("k", "m", 10.0)] = GroqAIAnalyzer(
            api_key="gsk_failing_close_key",
            client=failing_client,
        )
        await analysis_service_module.close_analysis_resources()
        assert len(analysis_service_module._analyzer_registry) == 0


class TestErrorHandlingAndLogSanitization:
    """Verify permission, status, and unexpected errors never leak keys or client text."""

    @pytest.mark.anyio
    async def test_permission_api_status_and_unexpected_errors_hide_secrets_and_client_text(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        secret_key = "gsk_sensitive_key_value_999"
        client_secret_text = "Confidential merger project requirements for Acme Corp."

        errors_to_test: list[tuple[Exception, int]] = [
            (
                groq.PermissionDeniedError(
                    f"Forbidden with key {secret_key} for {client_secret_text}",
                    response=_mock_httpx_response(403),
                    body=None,
                ),
                503,
            ),
            (
                groq.BadRequestError(
                    f"Bad request containing {secret_key} and {client_secret_text}",
                    response=_mock_httpx_response(400),
                    body=None,
                ),
                502,
            ),
            (
                RuntimeError(f"Unexpected crash with {secret_key} and {client_secret_text}"),
                502,
            ),
        ]

        for exc, expected_status in errors_to_test:
            mock_client = SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(create=AsyncMock(side_effect=exc))
                )
            )
            analyzer = GroqAIAnalyzer(api_key=secret_key, client=mock_client)

            with caplog.at_level(logging.ERROR):
                with pytest.raises(Exception) as caught:
                    await analyzer.analyze_request(ClientRequest(original_text=client_secret_text))

            assert getattr(caught.value, "status_code") == expected_status
            assert secret_key not in str(caught.value)
            assert client_secret_text not in str(caught.value)

        assert secret_key not in caplog.text
        assert client_secret_text not in caplog.text


class TestSourceTextGrounding:
    """Verify source_text grounding and MISSING constraint enforcement."""

    @pytest.mark.anyio
    async def test_accepts_grounded_source_text_across_whitespace_and_case(self) -> None:
        submitted = "Customers must sign in\n  using Email and Password."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Email and Password Sign-In",
                    "description": "Customers authenticate with email and password.",
                    "status": "CONFIRMED",
                    "source_text": "sign in using email and password",
                    "clarification_needed": False,
                },
                {
                    "id": "REQ-002",
                    "title": "Launch Deadline",
                    "description": "Target launch date is not specified.",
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
        mock_client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=AsyncMock(return_value=_mock_completion(payload)))
            )
        )
        analyzer = GroqAIAnalyzer(api_key="gsk_grounding_key", client=mock_client)
        result = await analyzer.analyze_request(ClientRequest(original_text=submitted))
        assert result.total_requirements == 2
        assert result.requirements[1].source_text is None

    @pytest.mark.anyio
    async def test_rejects_fabricated_source_text_on_confirmed_requirement(self) -> None:
        submitted = "We need a simple booking website."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Stripe Billing",
                    "description": "Accept credit card payments via Stripe.",
                    "status": "CONFIRMED",
                    "source_text": "Accept credit card payments via Stripe.",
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
                completions=SimpleNamespace(create=AsyncMock(return_value=_mock_completion(payload)))
            )
        )
        analyzer = GroqAIAnalyzer(api_key="gsk_grounding_key", client=mock_client)

        with pytest.raises(AIProviderError, match="ungrounded source evidence"):
            await analyzer.analyze_request(ClientRequest(original_text=submitted))

    @pytest.mark.anyio
    async def test_rejects_mismatched_paraphrased_source_text_on_unclear_requirement(self) -> None:
        submitted = "Make the portal look nice."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Visual Design",
                    "description": "Design expectations are subjective.",
                    "status": "UNCLEAR",
                    "source_text": "Provide a luxury dark-mode enterprise interface.",
                    "clarification_needed": True,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 0,
            "unclear_count": 1,
            "missing_count": 0,
        }
        mock_client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=AsyncMock(return_value=_mock_completion(payload)))
            )
        )
        analyzer = GroqAIAnalyzer(api_key="gsk_grounding_key", client=mock_client)

        with pytest.raises(AIProviderError, match="ungrounded source evidence"):
            await analyzer.analyze_request(ClientRequest(original_text=submitted))

    @pytest.mark.anyio
    async def test_rejects_non_null_source_text_on_missing_requirement(self) -> None:
        submitted = "We need a simple booking website."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Hosting Platform",
                    "description": "Cloud hosting preference is not specified.",
                    "status": "MISSING",
                    "source_text": "simple booking website",
                    "clarification_needed": True,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 0,
            "unclear_count": 0,
            "missing_count": 1,
        }
        mock_client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=AsyncMock(return_value=_mock_completion(payload)))
            )
        )
        analyzer = GroqAIAnalyzer(api_key="gsk_grounding_key", client=mock_client)

        with pytest.raises(AIProviderError, match="missing requirement"):
            await analyzer.analyze_request(ClientRequest(original_text=submitted))

    def test_endpoint_returns_502_error_response_for_fabricated_source_text(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        submitted = "We need a contact form."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "OAuth SSO",
                    "description": "Enterprise SAML/OAuth SSO login.",
                    "status": "CONFIRMED",
                    "source_text": "Must support Okta SAML SSO",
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
                completions=SimpleNamespace(create=AsyncMock(return_value=_mock_completion(payload)))
            ),
            close=AsyncMock(),
        )
        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_endpoint_grounding_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: mock_client)
        analysis_service_module.clear_cached_analyzers()

        with TestClient(app) as test_client:
            resp = test_client.post("/api/v1/analyze", json={"original_text": submitted})

        assert resp.status_code == 502
        body = resp.json()
        assert body["error"]["code"] == "AI_PROVIDER_ERROR"
        assert "ungrounded" in body["error"]["message"].lower()
        analysis_service_module.clear_cached_analyzers()
