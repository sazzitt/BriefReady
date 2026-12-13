"""Service layer for generating prioritised client clarification questions."""

import inspect

from app.core.config import settings
from app.core.exceptions import ServiceUnavailableError
from app.schemas.generation import ClarificationsRequest, ClarificationsResponse
from app.schemas.requirement import RequirementStatus
from app.services.ai_analyzer import BaseClarificationGenerator
from app.services.analysis_service import _get_cached_groq_analyzer


class ClarificationService:
    """Coordinates clarification question generation outside the HTTP routing layer."""

    def __init__(self, generator: BaseClarificationGenerator | None = None) -> None:
        self._generator = generator

    async def generate_clarifications(
        self,
        request: ClarificationsRequest,
    ) -> ClarificationsResponse:
        """Generate prioritised questions for UNCLEAR and MISSING requirements."""
        has_clarifiable = any(
            item.status in {RequirementStatus.UNCLEAR, RequirementStatus.MISSING}
            for item in request.analysis.requirements
        )
        if not has_clarifiable:
            return ClarificationsResponse(
                questions=[],
                total_questions=0,
                high_priority_count=0,
                medium_priority_count=0,
                low_priority_count=0,
            )

        if self._generator is None:
            raise ServiceUnavailableError(
                message="AI clarification generator is not configured yet. Please try again once AI integration is enabled.",
            )

        if request.project_context:
            sig = inspect.signature(self._generator.generate_clarifications)
            if "project_context" in sig.parameters:
                return await self._generator.generate_clarifications(
                    request.analysis,
                    project_context=request.project_context,
                )
        return await self._generator.generate_clarifications(request.analysis)


def get_clarification_service() -> ClarificationService:
    """FastAPI dependency provider for ClarificationService."""
    if settings.groq_api_key is None:
        return ClarificationService(generator=None)

    api_key_value = settings.groq_api_key.get_secret_value().strip()
    if not api_key_value:
        return ClarificationService(generator=None)

    analyzer = _get_cached_groq_analyzer(
        api_key=api_key_value,
        model=settings.groq_model,
        timeout_seconds=settings.groq_timeout_seconds,
    )
    return ClarificationService(generator=analyzer)
