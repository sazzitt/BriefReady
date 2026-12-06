"""Automated tests for CORS configuration, preflight handling, and endpoint readiness."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.main import app, create_application

client = TestClient(app)


class TestCorsSettingsParsingAndSecurity:
    """Tests for Pydantic CORS settings parsing and production safeguards."""

    def test_default_development_origins_include_vite_localhost(self) -> None:
        dev_settings = Settings(_env_file=None)
        assert dev_settings.cors_allowed_origins == [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
        assert dev_settings.cors_allow_credentials is False

    def test_parses_comma_separated_origins_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(
            "CORS_ALLOWED_ORIGINS",
            " http://localhost:5173/ , https://staging.briefready.app/ ",
        )
        custom_settings = Settings(_env_file=None)
        assert custom_settings.cors_allowed_origins == [
            "http://localhost:5173",
            "https://staging.briefready.app",
        ]

    def test_parses_json_array_origins_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(
            "CORS_ALLOWED_ORIGINS",
            '["http://localhost:5173", "http://127.0.0.1:5173"]',
        )
        custom_settings = Settings(_env_file=None)
        assert custom_settings.cors_allowed_origins == [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]

    def test_production_defaults_to_no_origins_when_unconfigured(self) -> None:
        prod_settings = Settings(_env_file=None, environment="production")
        assert prod_settings.cors_allowed_origins == []

    def test_production_rejects_wildcard_origin(self) -> None:
        with pytest.raises(ValidationError, match="Wildcard '\\*' is not permitted"):
            Settings(
                _env_file=None,
                environment="production",
                cors_allowed_origins=["*"],
            )

    def test_credentials_with_wildcard_origin_rejected(self) -> None:
        with pytest.raises(ValidationError, match="cors_allow_credentials=True"):
            Settings(
                _env_file=None,
                environment="development",
                cors_allowed_origins=["*"],
                cors_allow_credentials=True,
            )


class TestCorsMiddlewareBehavior:
    """Integration tests for CORS headers and preflight responses."""

    @pytest.mark.parametrize(
        "allowed_origin",
        ["http://localhost:5173", "http://127.0.0.1:5173"],
    )
    def test_allowed_origin_receives_cors_headers_on_health(self, allowed_origin: str) -> None:
        response = client.get("/health", headers={"Origin": allowed_origin})
        assert response.status_code == 200
        assert response.headers.get("access-control-allow-origin") == allowed_origin
        assert response.headers.get("access-control-allow-credentials") is None

    @pytest.mark.parametrize(
        "allowed_origin",
        ["http://localhost:5173", "http://127.0.0.1:5173"],
    )
    def test_allowed_origin_receives_cors_headers_on_analyze_503_and_422(self, allowed_origin: str) -> None:
        resp_503 = client.post(
            "/api/v1/analyze",
            headers={"Origin": allowed_origin},
            json={"original_text": "Build an analytics dashboard."},
        )
        assert resp_503.status_code == 503
        assert resp_503.headers.get("access-control-allow-origin") == allowed_origin

        resp_422 = client.post(
            "/api/v1/analyze",
            headers={"Origin": allowed_origin},
            json={"original_text": ""},
        )
        assert resp_422.status_code == 422
        assert resp_422.headers.get("access-control-allow-origin") == allowed_origin

    @pytest.mark.parametrize(
        "disallowed_origin",
        ["https://evil.example.com", "http://localhost:9999"],
    )
    def test_disallowed_origin_denied_cors_headers(self, disallowed_origin: str) -> None:
        response = client.get("/health", headers={"Origin": disallowed_origin})
        assert response.status_code == 200
        assert "access-control-allow-origin" not in response.headers

    @pytest.mark.parametrize(
        "allowed_origin",
        ["http://localhost:5173", "http://127.0.0.1:5173"],
    )
    def test_preflight_options_allowed_origin_method_and_headers(self, allowed_origin: str) -> None:
        response = client.options(
            "/api/v1/analyze",
            headers={
                "Origin": allowed_origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type, Accept",
            },
        )
        assert response.status_code == 200
        assert response.headers.get("access-control-allow-origin") == allowed_origin
        allow_methods = response.headers.get("access-control-allow-methods", "")
        assert "POST" in allow_methods
        assert "GET" in allow_methods
        assert "OPTIONS" in allow_methods
        allow_headers = response.headers.get("access-control-allow-headers", "").lower()
        assert "content-type" in allow_headers
        assert "accept" in allow_headers
        assert response.headers.get("access-control-allow-credentials") is None

    def test_preflight_disallowed_origin_rejected(self) -> None:
        response = client.options(
            "/api/v1/analyze",
            headers={
                "Origin": "https://untrusted.example.com",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
        assert response.status_code == 400
        assert "access-control-allow-origin" not in response.headers

    def test_preflight_disallowed_method_rejected(self) -> None:
        response = client.options(
            "/api/v1/analyze",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "TRACE",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
        assert response.status_code == 400

    def test_preflight_allows_patch_delete_and_auth_headers(self) -> None:
        response = client.options(
            "/api/v1/projects",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "PATCH",
                "Access-Control-Request-Headers": "Content-Type, Authorization, X-Claim-Token",
            },
        )
        assert response.status_code == 200
        allow_methods = response.headers.get("access-control-allow-methods", "")
        assert "PATCH" in allow_methods
        assert "DELETE" in allow_methods
        allow_headers = response.headers.get("access-control-allow-headers", "").lower()
        assert "authorization" in allow_headers
        assert "x-claim-token" in allow_headers

    def test_preflight_disallowed_header_rejected(self) -> None:
        response = client.options(
            "/api/v1/analyze",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "X-Disallowed-Header",
            },
        )
        assert response.status_code == 400

    def test_custom_configured_origins_work_on_created_app(self) -> None:
        custom_settings = Settings(
            _env_file=None,
            environment="production",
            cors_allowed_origins=["https://briefready.example.com"],
        )
        custom_app = create_application(custom_settings)
        custom_client = TestClient(custom_app)

        allowed_resp = custom_client.get(
            "/health",
            headers={"Origin": "https://briefready.example.com"},
        )
        assert allowed_resp.status_code == 200
        assert allowed_resp.headers.get("access-control-allow-origin") == "https://briefready.example.com"

        localhost_resp = custom_client.get(
            "/health",
            headers={"Origin": "http://localhost:5173"},
        )
        assert localhost_resp.status_code == 200
        assert "access-control-allow-origin" not in localhost_resp.headers
