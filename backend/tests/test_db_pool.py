"""Automated mocked tests for Task 4.2 asyncpg pool, settings, and lifespan."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.exceptions import ServiceUnavailableError
from app.db import (
    close_db_pool,
    get_db_pool,
    init_db_pool,
    is_db_pool_ready,
)
from app.main import create_application
from app.services import analysis_service as analysis_service_module


class TestDatabaseSettings:
    """Tests for database settings validation and transaction pooler detection."""

    def test_defaults_and_blank_database_url_normalization(self) -> None:
        default_settings = Settings(_env_file=None)
        assert default_settings.database_url is None
        assert default_settings.db_pool_min_size == 1
        assert default_settings.db_pool_max_size == 10
        assert default_settings.db_command_timeout == 30.0
        assert default_settings.db_connection_mode == "auto"
        assert default_settings.db_statement_cache_size is None

        blank = Settings(_env_file=None, database_url="   ")
        assert blank.database_url is None

    def test_invalid_database_url_and_pool_bounds_rejected_safely(self) -> None:
        secret_pw = "super_secret_db_pw_123"
        with pytest.raises(ValidationError) as exc_info:
            Settings(_env_file=None, database_url=f"mysql://user:{secret_pw}@localhost:3306/db")
        assert secret_pw not in str(exc_info.value)

        with pytest.raises(ValidationError, match="db_pool_min_size"):
            Settings(
                _env_file=None,
                db_pool_min_size=15,
                db_pool_max_size=5,
            )

    def test_statement_cache_size_resolution_for_transaction_pooler(self) -> None:
        pooler_auto = Settings(
            _env_file=None,
            database_url="postgresql://postgres.ref:pw@aws-0-ap.pooler.supabase.com:6543/postgres",
            db_connection_mode="auto",
        )
        assert pooler_auto.resolve_db_statement_cache_size() == 0

        direct_auto = Settings(
            _env_file=None,
            database_url="postgresql://postgres:pw@db.ref.supabase.co:5432/postgres",
            db_connection_mode="auto",
        )
        assert direct_auto.resolve_db_statement_cache_size() is None

        explicit_mode = Settings(
            _env_file=None,
            database_url="postgresql://postgres:pw@db.ref.supabase.co:5432/postgres",
            db_connection_mode="transaction_pooler",
        )
        assert explicit_mode.resolve_db_statement_cache_size() == 0

        explicit_override = Settings(
            _env_file=None,
            database_url="postgresql://postgres:pw@aws-0-ap.pooler.supabase.com:6543/postgres",
            db_statement_cache_size=64,
        )
        assert explicit_override.resolve_db_statement_cache_size() == 64


class TestAsyncpgPoolLifecycle:
    """Unit and lifespan tests for asyncpg pool initialization, access, and cleanup."""

    @pytest.mark.anyio
    async def test_skips_pool_when_database_url_unconfigured_and_blocks_access(self) -> None:
        unconfigured = Settings(_env_file=None, database_url=None)
        result = await init_db_pool(unconfigured)
        assert result is None
        assert is_db_pool_ready() is False

        with pytest.raises(ServiceUnavailableError, match="unavailable"):
            get_db_pool()

    @pytest.mark.anyio
    async def test_successful_pool_init_configuration_reuse_and_no_secret_logs(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        mock_pool = SimpleNamespace(close=AsyncMock())
        create_pool_mock = AsyncMock(return_value=mock_pool)
        monkeypatch.setattr("app.db.pool.asyncpg.create_pool", create_pool_mock)

        secret_dsn = (
            "postgresql://postgres.proj:secret_pg_pass_987@aws-0-ap.pooler.supabase.com:6543/postgres"
        )
        db_settings = Settings(
            _env_file=None,
            database_url=secret_dsn,
            db_pool_min_size=2,
            db_pool_max_size=8,
            db_command_timeout=15.0,
            db_connection_mode="auto",
        )

        with caplog.at_level(logging.INFO):
            pool_one = await init_db_pool(db_settings)
            pool_two = await init_db_pool(db_settings)

        assert pool_one is mock_pool
        assert pool_two is mock_pool
        assert is_db_pool_ready() is True
        assert get_db_pool() is mock_pool
        assert create_pool_mock.await_count == 1
        assert create_pool_mock.await_args.kwargs == {
            "dsn": secret_dsn,
            "min_size": 2,
            "max_size": 8,
            "command_timeout": 15.0,
            "timeout": 15.0,
            "max_inactive_connection_lifetime": 180.0,
            "statement_cache_size": 0,
        }
        assert "secret_pg_pass_987" not in caplog.text
        assert secret_dsn not in caplog.text

        await close_db_pool()
        assert is_db_pool_ready() is False
        assert mock_pool.close.await_count == 1

    @pytest.mark.anyio
    async def test_connection_failure_raises_safe_error_and_hides_credentials(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        secret_pw = "hidden_db_secret_555"
        secret_dsn = f"postgresql://postgres:{secret_pw}@db.example.supabase.co:5432/postgres"
        create_pool_mock = AsyncMock(
            side_effect=OSError(f"Connection refused for {secret_dsn}")
        )
        monkeypatch.setattr("app.db.pool.asyncpg.create_pool", create_pool_mock)

        db_settings = Settings(_env_file=None, database_url=secret_dsn)

        with caplog.at_level(logging.ERROR):
            with pytest.raises(ServiceUnavailableError) as caught:
                await init_db_pool(db_settings)

        assert caught.value.status_code == 503
        assert secret_pw not in caught.value.message
        assert secret_pw not in caplog.text
        assert is_db_pool_ready() is False

        with pytest.raises(ServiceUnavailableError):
            get_db_pool()

    @pytest.mark.anyio
    async def test_close_db_pool_is_idempotent_and_handles_close_error(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        await close_db_pool()

        failing_pool = SimpleNamespace(close=AsyncMock(side_effect=RuntimeError("close error")))
        monkeypatch.setattr("app.db.pool.asyncpg.create_pool", AsyncMock(return_value=failing_pool))

        await init_db_pool(
            Settings(
                _env_file=None,
                database_url="postgresql://postgres:pw@db.example.supabase.co:5432/postgres",
            )
        )
        with caplog.at_level(logging.WARNING):
            await close_db_pool()
            await close_db_pool()

        assert is_db_pool_ready() is False
        assert failing_pool.close.await_count == 1
        assert "Failed to close database connection pool cleanly" in caplog.text


class TestFastAPILifespanWithDatabaseAndAI:
    """End-to-end lifespan tests verifying DB pool + Groq AI coexistence and failure cleanup."""

    def test_lifespan_initializes_and_closes_db_pool_alongside_ai_and_health(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        mock_pool = SimpleNamespace(close=AsyncMock())
        create_pool_mock = AsyncMock(return_value=mock_pool)
        monkeypatch.setattr("app.db.pool.asyncpg.create_pool", create_pool_mock)

        sample_text = "Need a portfolio site."
        analysis_payload = {
            "original_request": sample_text,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Portfolio site",
                    "description": "Build a portfolio website.",
                    "status": "CONFIRMED",
                    "source_text": "Need a portfolio site.",
                    "clarification_needed": False,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        mock_groq = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=AsyncMock(
                        return_value=SimpleNamespace(
                            choices=[
                                SimpleNamespace(
                                    message=SimpleNamespace(content=json.dumps(analysis_payload))
                                )
                            ]
                        )
                    )
                )
            ),
            close=AsyncMock(),
        )
        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_lifespan_db_test_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: mock_groq)

        app_settings = Settings(
            _env_file=None,
            database_url="postgresql://postgres.ref:pw@aws-0-ap.pooler.supabase.com:6543/postgres",
        )

        with TestClient(create_application(app_settings)) as test_client:
            assert is_db_pool_ready() is True
            assert get_db_pool() is mock_pool
            health = test_client.get("/health")
            assert health.status_code == 200
            analyze = test_client.post("/api/v1/analyze", json={"original_text": sample_text})
            assert analyze.status_code == 200

        assert create_pool_mock.await_count == 1
        assert mock_pool.close.await_count == 1
        assert mock_groq.close.await_count == 1
        assert is_db_pool_ready() is False

    def test_partial_startup_failure_cleans_up_existing_resources(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        close_ai_mock = AsyncMock()
        monkeypatch.setattr("app.main.close_analysis_resources", close_ai_mock)
        monkeypatch.setattr(
            "app.db.pool.asyncpg.create_pool",
            AsyncMock(side_effect=OSError("DB unreachable")),
        )

        failing_settings = Settings(
            _env_file=None,
            database_url="postgresql://postgres:pw@db.example.supabase.co:5432/postgres",
        )

        with pytest.raises(ServiceUnavailableError):
            with TestClient(create_application(failing_settings)):
                pass

        assert is_db_pool_ready() is False
        assert close_ai_mock.await_count == 1

    def test_shutdown_still_closes_ai_resources_if_db_pool_close_fails(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        failing_pool = SimpleNamespace(close=AsyncMock(side_effect=RuntimeError("DB close boom")))
        monkeypatch.setattr("app.db.pool.asyncpg.create_pool", AsyncMock(return_value=failing_pool))
        close_ai_mock = AsyncMock()
        monkeypatch.setattr("app.main.close_analysis_resources", close_ai_mock)

        app_settings = Settings(
            _env_file=None,
            database_url="postgresql://postgres:pw@db.example.supabase.co:5432/postgres",
        )

        with TestClient(create_application(app_settings)) as test_client:
            assert test_client.get("/health").status_code == 200

        assert failing_pool.close.await_count == 1
        assert close_ai_mock.await_count == 1
        assert is_db_pool_ready() is False
