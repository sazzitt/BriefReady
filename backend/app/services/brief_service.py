"""Service layer for structured ProjectBrief generation."""

from app.core.exceptions import ServiceUnavailableError
from app.schemas.generation import ProjectBriefRequest
from app.schemas.output_models import ProjectBrief
from app.services.ai_analyzer import BaseBriefGenerator
from app.services.analysis_service import get_configured_ai_analyzer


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
    return BriefService(generator=get_configured_ai_analyzer())
