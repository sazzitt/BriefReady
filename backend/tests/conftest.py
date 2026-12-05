"""Shared pytest fixtures ensuring test isolation from local .env and live APIs."""

from collections.abc import Iterator

import pytest

from app.services import analysis_service as analysis_service_module


@pytest.fixture(autouse=True)
def isolate_from_local_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Ensure automated tests never depend on backend/.env or make live Groq API calls."""
    monkeypatch.setattr(analysis_service_module.settings, "groq_api_key", None)
    analysis_service_module.clear_cached_analyzers()
    yield
    analysis_service_module.clear_cached_analyzers()
