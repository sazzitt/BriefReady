"""Service layer for structured ProjectBrief generation."""

from app.core.config import settings
from app.core.exceptions import ServiceUnavailableError
from app.schemas.generation import ProjectBriefRequest
from app.schemas.output_models import ProjectBrief
from app.services.ai_analyzer import BaseBriefGenerator
from app.services.analysis_service import _get_cached_groq_analyzer


class BriefService:
    """Coordinates ProjectBrief generation outside the HTTP routing layer."""

    def __init__(self, generator: BaseBriefGenerator | None = None) -> None:
        self._generator = generator

    async def generate_brief(self, request: ProjectBriefRequest) -> ProjectBrief:
        """Generate a grounded ProjectBrief from validated analysis and optional clarifications."""
        if self._generator is None:
            raise ServiceUnavailableError(
                message="AI project brief generator is not configured yet. Please try again once AI integration is enabled.",
            )
        return await self._generator.generate_brief(request)


def get_brief_service() -> BriefService:
    """FastAPI dependency provider for BriefService."""
    if settings.groq_api_key is None:
        return BriefService(generator=None)

    api_key_value = settings.groq_api_key.get_secret_value().strip()
    if not api_key_value:
        return BriefService(generator=None)

    analyzer = _get_cached_groq_analyzer(
        api_key=api_key_value,
        model=settings.groq_model,
        timeout_seconds=settings.groq_timeout_seconds,
    )
    return BriefService(generator=analyzer)
