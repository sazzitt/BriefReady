"""Abstract interface for the future AI analysis engine."""

from typing import Protocol

from app.schemas.analysis import AnalysisResponse
from app.schemas.requirement import ClientRequest


class BaseAIAnalyzer(Protocol):
    """Contract that any AI analysis engine implementation must satisfy."""

    async def analyze_request(self, request: ClientRequest) -> AnalysisResponse:
        """Analyze an unstructured client request and return structured requirements."""
        ...
