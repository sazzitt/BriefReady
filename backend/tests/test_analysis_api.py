"""Automated tests for POST /api/v1/analyze, service layer, and API regressions."""

import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import ServiceUnavailableError
from app.main import app
from app.schemas.analysis import AnalysisResponse
from app.schemas.requirement import ClientRequest
from app.services.analysis_service import AnalysisService

client = TestClient(app)


class TestAnalyzeEndpoint:
    """Tests for POST /api/v1/analyze validation and 503 handling."""

    def test_valid_request_returns_503_when_ai_unconfigured(self) -> None:
        response = client.post(
            "/api/v1/analyze",
            json={
                "original_text": "We need an onboarding portal with user login and document upload.",
                "project_context": "B2B SaaS web platform",
            },
        )
        assert response.status_code == 503
        body = response.json()
        assert body["error"]["code"] == "SERVICE_UNAVAILABLE"
        assert "not configured" in body["error"]["message"].lower()
        assert body["error"]["details"] is None

    def test_valid_request_without_context_reaches_service_and_returns_503(self) -> None:
        response = client.post(
            "/api/v1/analyze",
            json={"original_text": "Build an invoice dashboard for small businesses."},
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

    @pytest.mark.parametrize("empty_text", ["", "   ", "\n\t  "])
    def test_empty_request_rejected_with_consistent_422(self, empty_text: str) -> None:
        response = client.post(
            "/api/v1/analyze",
            json={"original_text": empty_text},
        )
        assert response.status_code == 422
        body = response.json()
        assert body["error"]["code"] == "VALIDATION_ERROR"
        assert body["error"]["message"] == "Request validation failed."
        assert isinstance(body["error"]["details"], list)
        assert len(body["error"]["details"]) >= 1
        assert body["error"]["details"][0]["field"] == "body.original_text"

    @pytest.mark.parametrize(
        "invalid_payload",
        [
            {},
            {"project_context": "Missing original text"},
            {"original_text": 12345},
            {"original_text": None},
        ],
    )
    def test_invalid_request_body_rejected_with_consistent_422(self, invalid_payload: dict[str, object]) -> None:
        response = client.post("/api/v1/analyze", json=invalid_payload)
        assert response.status_code == 422
        body = response.json()
        assert body["error"]["code"] == "VALIDATION_ERROR"
        assert body["error"]["message"] == "Request validation failed."
        assert isinstance(body["error"]["details"], list)
        assert len(body["error"]["details"]) >= 1

    def test_malformed_json_rejected_with_422(self) -> None:
        response = client.post(
            "/api/v1/analyze",
            content="{invalid-json",
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 422
        body = response.json()
        assert body["error"]["code"] == "VALIDATION_ERROR"


class TestAnalysisService:
    """Unit tests for AnalysisService interface and dependency separation."""

    @pytest.mark.anyio
    async def test_service_raises_unavailable_when_analyzer_missing(self) -> None:
        service = AnalysisService(analyzer=None)
        request = ClientRequest(original_text="Need a customer support ticketing system.")
        with pytest.raises(ServiceUnavailableError) as exc_info:
            await service.analyze_client_request(request)
        assert exc_info.value.status_code == 503
        assert exc_info.value.code == "SERVICE_UNAVAILABLE"

    @pytest.mark.anyio
    async def test_service_delegates_to_injected_analyzer(self) -> None:
        class StubAnalyzer:
            async def analyze_request(self, request: ClientRequest) -> AnalysisResponse:
                return AnalysisResponse(
                    original_request=request.original_text,
                    requirements=[],
                    total_requirements=0,
                    confirmed_count=0,
                    unclear_count=0,
                    missing_count=0,
                )

        service = AnalysisService(analyzer=StubAnalyzer())
        request = ClientRequest(original_text="Minimal valid request.")
        result = await service.analyze_client_request(request)
        assert result.original_request == "Minimal valid request."
        assert result.total_requirements == 0


class TestAppEndpointsAndDocsRegression:
    """Regression tests for /health and OpenAPI documentation availability."""

    def test_health_endpoint_regression(self) -> None:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    def test_docs_and_openapi_include_analyze_endpoint(self) -> None:
        docs_response = client.get("/docs")
        assert docs_response.status_code == 200

        openapi_response = client.get("/openapi.json")
        assert openapi_response.status_code == 200
        paths = openapi_response.json()["paths"]
        assert "/health" in paths
        assert "/api/v1/analyze" in paths
        assert "post" in paths["/api/v1/analyze"]
