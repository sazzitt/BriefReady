"""Failover AI provider wrapper routing between Gemini primary and Groq fallback."""

from __future__ import annotations

import logging
import time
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

_TIMEOUT_COOLDOWN_SECONDS = 120.0
_RATE_LIMIT_COOLDOWN_SECONDS = 15.0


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
        self._cooldown_until: dict[str, float] = {}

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

    def _ordered_candidates(self) -> list[tuple[str, StructuredJsonAIAnalyzer]]:
        """Order configured providers with healthy entries first and cooling ones last."""
        all_candidates: list[tuple[str, StructuredJsonAIAnalyzer]] = [
            (self._primary_name, self._primary),
            *self._extra_fallbacks,
        ]
        now = time.monotonic()
        healthy: list[tuple[str, StructuredJsonAIAnalyzer]] = []
        cooling: list[tuple[float, int, str, StructuredJsonAIAnalyzer]] = []
        for idx, (name, engine) in enumerate(all_candidates):
            if engine is None or engine.is_closed:
                continue
            expires = self._cooldown_until.get(name, 0.0)
            if now >= expires:
                healthy.append((name, engine))
            else:
                cooling.append((expires, idx, name, engine))
        if healthy:
            return healthy + [(name, engine) for _, _, name, engine in sorted(cooling)]
        return [(name, engine) for _, _, name, engine in sorted(cooling)]

    def _record_provider_failure(self, provider_name: str, exc: Exception) -> None:
        cooldown = (
            _RATE_LIMIT_COOLDOWN_SECONDS
            if isinstance(exc, RateLimitExceededError)
            else _TIMEOUT_COOLDOWN_SECONDS
        )
        self._cooldown_until[provider_name] = time.monotonic() + cooldown

    async def _invoke_with_fallback(self, operation: str, fn_name: str, *args: object, **kwargs: object):
        if self._closed:
            raise ServiceUnavailableError(
                message="AI analysis client is closed and unavailable.",
            )
        candidates = self._ordered_candidates()
        if not candidates:
            raise ServiceUnavailableError(
                message="AI analysis client is closed and unavailable.",
            )
        last_exc: Exception | None = None
        for idx, (provider_name, engine) in enumerate(candidates):
            if idx > 0 and last_exc is not None:
                logger.warning(
                    "AI provider unavailable (%s); failing over: primary=%s fallback=%s op=%s",
                    type(last_exc).__name__,
                    candidates[idx - 1][0],
                    provider_name,
                    operation,
                )
            try:
                method = getattr(engine, fn_name)
                result = await method(*args, **kwargs)
                self._cooldown_until.pop(provider_name, None)
                self._last_used_model = getattr(engine, "model_name", provider_name)
                return result
            except (RateLimitExceededError, ServiceUnavailableError, AIProviderTimeoutError) as exc:
                self._record_provider_failure(provider_name, exc)
                last_exc = exc
        assert last_exc is not None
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
