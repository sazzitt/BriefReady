"""Service layer for deliverables checklist generation."""

from app.core.config import settings
from app.core.exceptions import ServiceUnavailableError
from app.schemas.generation import DeliverablesRequest, DeliverablesResponse
from app.services.ai_analyzer import BaseDeliverablesGenerator
from app.services.analysis_service import _get_cached_groq_analyzer


class DeliverablesService:
    """Coordinates deliverables checklist generation outside the HTTP routing layer."""

    def __init__(self, generator: BaseDeliverablesGenerator | None = None) -> None:
        self._generator = generator

    async def generate_deliverables(
        self,
        request: DeliverablesRequest,
    ) -> DeliverablesResponse:
        """Generate grounded deliverables from validated analysis and optional ProjectBrief."""
        if self._generator is None:
            raise ServiceUnavailableError(
                message="AI deliverables generator is not configured yet. Please try again once AI integration is enabled.",
            )
        return await self._generator.generate_deliverables(request)


def get_deliverables_service() -> DeliverablesService:
    """FastAPI dependency provider for DeliverablesService."""
    if settings.groq_api_key is None:
        return DeliverablesService(generator=None)

    api_key_value = settings.groq_api_key.get_secret_value().strip()
    if not api_key_value:
        return DeliverablesService(generator=None)

    analyzer = _get_cached_groq_analyzer(
        api_key=api_key_value,
        model=settings.groq_model,
        timeout_seconds=settings.groq_timeout_seconds,
    )
    return DeliverablesService(generator=analyzer)
