"""Tests for the existing health-check endpoint."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint_returns_ok() -> None:
    """Verify GET /health remains intact and returns expected JSON."""
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert "service" in payload
    assert "version" in payload
    assert "environment" in payload


def test_swagger_docs_accessible() -> None:
    """Verify Swagger UI docs endpoint remains available."""
    response = client.get("/docs")
    assert response.status_code == 200
