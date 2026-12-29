"""Shared pytest fixtures ensuring test isolation from local .env and live APIs."""

from collections.abc import Iterator

import pytest

from app.core import config as config_module
from app.core.auth import clear_cached_jwt_verifiers
from app.db.pool import reset_db_pool_state
from app.services import analysis_service as analysis_service_module


@pytest.fixture(autouse=True)
def isolate_from_local_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Ensure automated tests never depend on backend/.env or make live external calls."""
    monkeypatch.setattr(analysis_service_module.settings, "groq_api_key", None)
    monkeypatch.setattr(analysis_service_module.settings, "gemini_api_key", None)
    monkeypatch.setattr(analysis_service_module.settings, "nvidia_api_key", None)
    monkeypatch.setattr(analysis_service_module.settings, "nvidia_model_id", None)
    monkeypatch.setattr(config_module.settings, "database_url", None)
    monkeypatch.setattr(config_module.settings, "supabase_url", None)
    monkeypatch.setattr(config_module.settings, "supabase_jwt_secret", None)
    analysis_service_module.clear_cached_analyzers()
    clear_cached_jwt_verifiers()
    reset_db_pool_state()
    yield
    analysis_service_module.clear_cached_analyzers()
    clear_cached_jwt_verifiers()
    reset_db_pool_state()
