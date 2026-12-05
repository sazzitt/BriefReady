"""Service layer for client request analysis."""

from app.core.exceptions import ServiceUnavailableError
from app.schemas.analysis import AnalysisResponse
from app.schemas.requirement import ClientRequest
from app.services.ai_analyzer import BaseAIAnalyzer


class AnalysisService:
    """Coordinates client request analysis outside the HTTP routing layer."""

    def __init__(self, analyzer: BaseAIAnalyzer | None = None) -> None:
        self._analyzer = analyzer

    async def analyze_client_request(self, request: ClientRequest) -> AnalysisResponse:
        """Analyze a validated client request using the configured AI engine."""
        if self._analyzer is None:
            raise ServiceUnavailableError(
                message="AI analysis engine is not configured yet. Please try again once AI integration is enabled.",
            )
        return await self._analyzer.analyze_request(request)


def get_analysis_service() -> AnalysisService:
    """FastAPI dependency provider for AnalysisService."""
    return AnalysisService(analyzer=None)
