"""Failover AI provider wrapper routing between Gemini primary and Groq fallback."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from app.core.exceptions import (
    AIProviderTimeoutError,
    RateLimitExceededError,
    ServiceUnavailableError,
)
from app.schemas.analysis import AnalysisResponse
from app.schemas.generation import (
    ClarificationsResponse,
    DeliverablesRequest,
    DeliverablesResponse,
    ProjectBriefRequest,
)
from app.schemas.output_models import ProjectBrief
from app.schemas.requirement import ClientRequest, DocumentAnalysisContext
from app.services.groq_analyzer import StructuredJsonAIAnalyzer

logger = logging.getLogger(__name__)


class FailoverAIAnalyzer:
    """Executes primary AI provider calls with strict-grounding-preserving transport failover."""

    def __init__(
        self,
        *,
        primary: StructuredJsonAIAnalyzer,
        fallback: StructuredJsonAIAnalyzer | None = None,
        primary_name: str = "gemini",
        fallback_name: str = "groq",
        extra_fallbacks: Sequence[tuple[str, StructuredJsonAIAnalyzer]] = (),
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._primary_name = primary_name
        self._fallback_name = fallback_name
        self._extra_fallbacks: list[tuple[str, StructuredJsonAIAnalyzer]] = [
            *(([(fallback_name, fallback)] if fallback is not None else [])),
            *list(extra_fallbacks),
        ]
        self._last_used_model: str = getattr(primary, "model_name", primary_name)
        self._closed = False

    @property
    def model_name(self) -> str:
        """Return the model identifier most recently used by this failover analyzer."""
        return self._last_used_model

    @property
    def is_closed(self) -> bool:
        """Return True if the failover wrapper and primary client are closed."""
        return self._closed and self._primary.is_closed

    async def close(self) -> None:
        """Close primary and all fallback provider HTTP clients safely and idempotently."""
        self._closed = True
        seen: set[int] = set()
        for provider in (self._primary, *(item[1] for item in self._extra_fallbacks)):
            if provider is None or id(provider) in seen:
                continue
            seen.add(id(provider))
            try:
                await provider.close()
            except Exception as exc:
                logger.warning(
                    "Failed closing AI provider client cleanly: error_type=%s",
                    type(exc).__name__,
                )

    async def _invoke_with_fallback(self, operation: str, fn_name: str, *args: object, **kwargs: object):
        if self._closed:
            raise ServiceUnavailableError(
                message="AI analysis client is closed and unavailable.",
            )
        try:
            method = getattr(self._primary, fn_name)
            result = await method(*args, **kwargs)
            self._last_used_model = getattr(self._primary, "model_name", self._primary_name)
            return result
        except (RateLimitExceededError, ServiceUnavailableError, AIProviderTimeoutError) as exc:
            last_exc: Exception = exc
            prev_name = self._primary_name
            for fb_name, fb_engine in self._extra_fallbacks:
                if fb_engine.is_closed:
                    continue
                logger.warning(
                    "AI provider unavailable (%s); failing over: primary=%s fallback=%s op=%s",
                    type(last_exc).__name__,
                    prev_name,
                    fb_name,
                    operation,
                )
                try:
                    fallback_method = getattr(fb_engine, fn_name)
                    result = await fallback_method(*args, **kwargs)
                    self._last_used_model = getattr(fb_engine, "model_name", fb_name)
                    return result
                except (RateLimitExceededError, ServiceUnavailableError, AIProviderTimeoutError) as next_exc:
                    last_exc = next_exc
                    prev_name = fb_name
            raise last_exc

    async def analyze_request(
        self,
        request: ClientRequest,
        document_contexts: Sequence[DocumentAnalysisContext] | None = None,
    ) -> AnalysisResponse:
        return await self._invoke_with_fallback(
            "analyze_request",
            "analyze_request",
            request,
            document_contexts=document_contexts,
        )

    async def generate_clarifications(
        self,
        analysis: AnalysisResponse,
        *,
        project_context: str | None = None,
    ) -> ClarificationsResponse:
        return await self._invoke_with_fallback(
            "generate_clarifications",
            "generate_clarifications",
            analysis,
            project_context=project_context,
        )

    async def generate_brief(self, request: ProjectBriefRequest) -> ProjectBrief:
        return await self._invoke_with_fallback(
            "generate_brief",
            "generate_brief",
            request,
        )

    async def generate_deliverables(
        self, request: DeliverablesRequest
    ) -> DeliverablesResponse:
        return await self._invoke_with_fallback(
            "generate_deliverables",
            "generate_deliverables",
            request,
        )
