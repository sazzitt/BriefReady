"""FastAPI application entry point for BriefReady."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.health import router as health_router
from app.api.v1.router import api_v1_router
from app.core.auth import get_jwt_verifier
from app.core.config import Settings, settings
from app.core.exceptions import UnhandledExceptionJSONMiddleware, register_exception_handlers
from app.db.pool import close_db_pool, init_db_pool
from app.services.analysis_service import close_analysis_resources, get_ai_readiness_summary

logger = logging.getLogger(__name__)


async def _shutdown_shared_resources() -> None:
    """Shut down database and AI resources independently so one failure never skips the other."""
    try:
        await close_db_pool()
    except Exception as exc:
        logger.warning(
            "Unexpected error closing database pool: error_type=%s",
            type(exc).__name__,
        )
    try:
        await close_analysis_resources()
    except Exception as exc:
        logger.warning(
            "Unexpected error closing AI resources: error_type=%s",
            type(exc).__name__,
        )


async def _prewarm_auth_jwks(resolved_settings: Settings) -> None:
    """Best-effort non-blocking JWKS pre-warm so first authenticated login skips cold key fetch."""
    if not resolved_settings.supabase_url:
        return
    try:
        verifier = get_jwt_verifier()
        await verifier._get_jwks_keys()
    except Exception:
        logger.debug("Non-blocking JWKS startup pre-warm skipped cleanly.")


def _build_lifespan(
    resolved_settings: Settings,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        """Manage application startup and graceful shutdown of shared resources."""
        warmup_task: asyncio.Task[None] | None = None
        try:
            await init_db_pool(resolved_settings)
            ai_ready, ai_fallback_configured = get_ai_readiness_summary()
            if not ai_ready:
                logger.warning(
                    "No AI provider is fully configured; analysis endpoints will return 503."
                )
            elif resolved_settings.ai_fallback_enabled and not ai_fallback_configured:
                logger.warning(
                    "AI fallback is enabled, but only one AI provider is configured. "
                    "Add a secondary provider key (e.g., GEMINI_API_KEY or GROQ_API_KEY) for automatic failover."
                )
            warmup_task = asyncio.create_task(_prewarm_auth_jwks(resolved_settings))
            yield
        finally:
            if warmup_task is not None and not warmup_task.done():
                warmup_task.cancel()
            await _shutdown_shared_resources()

    return lifespan


def create_application(app_settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = app_settings or settings

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description="Backend API for BriefReady.",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=_build_lifespan(resolved_settings),
    )

    application.add_middleware(UnhandledExceptionJSONMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_allowed_origins,
        allow_credentials=resolved_settings.cors_allow_credentials,
        allow_methods=resolved_settings.cors_allowed_methods,
        allow_headers=resolved_settings.cors_allowed_headers,
    )

    register_exception_handlers(application)
    application.include_router(health_router)
    application.include_router(api_v1_router)
    return application


app = create_application()
