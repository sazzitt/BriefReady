"""FastAPI application entry point for BriefReady."""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.health import router as health_router
from app.api.v1.router import api_v1_router
from app.core.config import Settings, settings
from app.core.exceptions import UnhandledExceptionJSONMiddleware, register_exception_handlers
from app.db.pool import close_db_pool, init_db_pool
from app.services.analysis_service import close_analysis_resources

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


def _build_lifespan(
    resolved_settings: Settings,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        """Manage application startup and graceful shutdown of shared resources."""
        try:
            await init_db_pool(resolved_settings)
            yield
        finally:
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
