"""Abstract interfaces for the AI analysis and generation engines."""

from collections.abc import Sequence
from typing import Protocol

from app.schemas.analysis import AnalysisResponse
from app.schemas.generation import (
    ClarificationsResponse,
    DeliverablesRequest,
    DeliverablesResponse,
    ProjectBriefRequest,
)
from app.schemas.output_models import ProjectBrief
from app.schemas.requirement import ClientRequest, DocumentAnalysisContext


class BaseAIAnalyzer(Protocol):
    """Contract that any AI requirement analysis engine implementation must satisfy."""

    async def analyze_request(
        self,
        request: ClientRequest,
        document_contexts: Sequence[DocumentAnalysisContext] | None = None,
    ) -> AnalysisResponse:
        """Analyze an unstructured client request and return structured requirements."""
        ...


class BaseClarificationGenerator(Protocol):
    """Contract for generating prioritised clarification questions from requirements."""

    async def generate_clarifications(
        self,
        analysis: AnalysisResponse,
        *,
        project_context: str | None = None,
    ) -> ClarificationsResponse:
        """Generate prioritised questions for UNCLEAR and MISSING requirements."""
        ...


class BaseBriefGenerator(Protocol):
    """Contract for generating a structured ProjectBrief from analysis and clarifications."""

    async def generate_brief(
        self,
        request: ProjectBriefRequest,
    ) -> ProjectBrief:
        """Generate a grounded, editable ProjectBrief."""
        ...


class BaseDeliverablesGenerator(Protocol):
    """Contract for generating an actionable deliverables checklist."""

    async def generate_deliverables(
        self,
        request: DeliverablesRequest,
    ) -> DeliverablesResponse:
        """Generate grounded deliverables aligned with requirements and optional brief."""
        ...
