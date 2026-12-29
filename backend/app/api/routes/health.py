"""Health-check route definitions."""

from fastapi import APIRouter

from app.core.config import settings
from app.db.pool import is_db_pool_ready
from app.schemas.health import HealthResponse
from app.services.analysis_service import get_ai_readiness_summary

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse, summary="Service health check")
async def health_check() -> HealthResponse:
    """Return basic service status and non-secret readiness booleans."""
    ai_ready, ai_fallback_configured = get_ai_readiness_summary()
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        database_ready=is_db_pool_ready(),
        ai_ready=ai_ready,
        ai_fallback_configured=ai_fallback_configured,
    )
