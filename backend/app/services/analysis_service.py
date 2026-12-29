"""Service layer for client request analysis."""

import inspect
import logging
from collections.abc import Sequence
from typing import Any

from app.core.config import settings
from app.core.exceptions import ServiceUnavailableError
from app.schemas.analysis import AnalysisResponse
from app.schemas.requirement import ClientRequest, DocumentAnalysisContext
from app.services.ai_analyzer import BaseAIAnalyzer
from app.services.ai_provider import FailoverAIAnalyzer
from app.services.gemini_analyzer import GeminiAIAnalyzer
from app.services.groq_analyzer import GroqAIAnalyzer
from app.services.nvidia_analyzer import NvidiaNimAIAnalyzer

logger = logging.getLogger(__name__)

_analyzer_registry: dict[tuple[Any, ...], Any] = {}


class AnalysisService:
    """Coordinates client request analysis outside the HTTP routing layer."""

    def __init__(self, analyzer: BaseAIAnalyzer | None = None) -> None:
        self._analyzer = analyzer

    async def analyze_client_request(
        self,
        request: ClientRequest,
        *,
        document_contexts: Sequence[DocumentAnalysisContext] | None = None,
    ) -> AnalysisResponse:
        """Analyze a validated client request using the configured AI engine."""
        if self._analyzer is None:
            raise ServiceUnavailableError(
                message="AI analysis engine is not configured yet. Please try again once AI integration is enabled.",
            )
        if document_contexts:
            sig = inspect.signature(self._analyzer.analyze_request)
            if "document_contexts" in sig.parameters:
                return await self._analyzer.analyze_request(
                    request, document_contexts=document_contexts
                )
        return await self._analyzer.analyze_request(request)


def _get_cached_groq_analyzer(
    api_key: str,
    model: str,
    timeout_seconds: float,
    max_completion_tokens: int = 8192,
    reasoning_effort: str = "low",
    max_attempts: int = 2,
) -> GroqAIAnalyzer:
    """Create and reuse an open GroqAIAnalyzer client for the active configuration."""
    cache_key = (
        "groq",
        api_key,
        model,
        timeout_seconds,
        max_completion_tokens,
        reasoning_effort,
        max_attempts,
    )
    cached = _analyzer_registry.get(cache_key)
    if cached is not None and not cached.is_closed:
        return cached

    analyzer = GroqAIAnalyzer(
        api_key=api_key,
        model=model,
        timeout_seconds=timeout_seconds,
        max_completion_tokens=max_completion_tokens,
        reasoning_effort=reasoning_effort,
        max_attempts=max_attempts,
    )
    _analyzer_registry[cache_key] = analyzer
    return analyzer


def _get_cached_gemini_analyzer(
    api_key: str,
    model: str,
    timeout_seconds: float,
    max_output_tokens: int = 8192,
    max_attempts: int = 3,
) -> GeminiAIAnalyzer:
    """Create and reuse an open GeminiAIAnalyzer client for the active configuration."""
    cache_key = (
        "gemini",
        api_key,
        model,
        timeout_seconds,
        max_output_tokens,
        max_attempts,
    )
    cached = _analyzer_registry.get(cache_key)
    if cached is not None and not cached.is_closed:
        return cached

    analyzer = GeminiAIAnalyzer(
        api_key=api_key,
        model=model,
        timeout_seconds=timeout_seconds,
        max_output_tokens=max_output_tokens,
        max_attempts=max_attempts,
    )
    _analyzer_registry[cache_key] = analyzer
    return analyzer


def _get_cached_nvidia_analyzer(
    api_key: str,
    model_id: str,
    base_url: str,
    timeout_seconds: float,
    max_tokens: int = 8192,
    max_attempts: int = 3,
) -> NvidiaNimAIAnalyzer:
    """Create and reuse an open NvidiaNimAIAnalyzer client for the active configuration."""
    cache_key = (
        "nvidia",
        api_key,
        model_id,
        base_url,
        timeout_seconds,
        max_tokens,
        max_attempts,
    )
    cached = _analyzer_registry.get(cache_key)
    if cached is not None and not cached.is_closed:
        return cached

    analyzer = NvidiaNimAIAnalyzer(
        api_key=api_key,
        model_id=model_id,
        base_url=base_url,
        timeout_seconds=timeout_seconds,
        max_tokens=max_tokens,
        max_attempts=max_attempts,
    )
    _analyzer_registry[cache_key] = analyzer
    return analyzer


def clear_cached_analyzers() -> None:
    """Clear the analyzer registry without awaiting close (for synchronous test resets)."""
    _analyzer_registry.clear()


async def close_analysis_resources() -> None:
    """Close all cached AI analyzer clients safely during application shutdown."""
    analyzers = list(_analyzer_registry.values())
    _analyzer_registry.clear()
    for analyzer in analyzers:
        try:
            await analyzer.close()
        except Exception as exc:
            logger.warning(
                "Failed to close cached AI analyzer cleanly: error_type=%s",
                type(exc).__name__,
            )


def get_configured_groq_analyzer() -> GroqAIAnalyzer | None:
    """Return the shared cached GroqAIAnalyzer if GROQ_API_KEY is configured, else None."""
    if settings.groq_api_key is None:
        return None

    api_key_value = settings.groq_api_key.get_secret_value().strip()
    if not api_key_value:
        return None

    return _get_cached_groq_analyzer(
        api_key=api_key_value,
        model=settings.groq_model,
        timeout_seconds=settings.groq_timeout_seconds,
        max_completion_tokens=settings.groq_max_completion_tokens,
        reasoning_effort=settings.groq_reasoning_effort,
        max_attempts=settings.groq_retry_attempts,
    )


def get_configured_gemini_analyzer() -> GeminiAIAnalyzer | None:
    """Return the shared cached GeminiAIAnalyzer if GEMINI_API_KEY is configured, else None."""
    if settings.gemini_api_key is None:
        return None

    api_key_value = settings.gemini_api_key.get_secret_value().strip()
    if not api_key_value:
        return None

    return _get_cached_gemini_analyzer(
        api_key=api_key_value,
        model=settings.gemini_model,
        timeout_seconds=settings.gemini_timeout_seconds,
        max_output_tokens=settings.gemini_max_output_tokens,
        max_attempts=settings.gemini_retry_attempts,
    )


def get_configured_nvidia_analyzer() -> NvidiaNimAIAnalyzer | None:
    """Return the shared cached NvidiaNimAIAnalyzer if NVIDIA_API_KEY + NVIDIA_MODEL_ID exist."""
    if settings.nvidia_api_key is None:
        return None

    api_key_value = settings.nvidia_api_key.get_secret_value().strip()
    if not api_key_value:
        return None

    model_id_value = (settings.nvidia_model_id or "").strip()
    if not model_id_value:
        if settings.ai_primary_provider == "nvidia":
            raise ServiceUnavailableError(
                message="NVIDIA NIM is selected as the AI provider, but NVIDIA_MODEL_ID is not configured.",
            )
        logger.warning("NVIDIA_API_KEY is configured without NVIDIA_MODEL_ID; skipping NVIDIA provider.")
        return None

    return _get_cached_nvidia_analyzer(
        api_key=api_key_value,
        model_id=model_id_value,
        base_url=settings.nvidia_base_url,
        timeout_seconds=settings.nvidia_timeout_seconds,
        max_tokens=settings.nvidia_max_tokens,
        max_attempts=settings.nvidia_retry_attempts,
    )


def get_ai_readiness_summary() -> tuple[bool, bool]:
    """Return safe non-secret (ai_ready, ai_fallback_configured) booleans."""
    configured_count = 0
    if settings.gemini_api_key is not None and settings.gemini_api_key.get_secret_value().strip():
        configured_count += 1
    if settings.groq_api_key is not None and settings.groq_api_key.get_secret_value().strip():
        configured_count += 1
    if (
        settings.nvidia_api_key is not None
        and settings.nvidia_api_key.get_secret_value().strip()
        and (settings.nvidia_model_id or "").strip()
    ):
        configured_count += 1
    return (configured_count >= 1, settings.ai_fallback_enabled and configured_count >= 2)


def get_configured_ai_analyzer() -> Any | None:
    """Unified provider factory returning primary + automatic fallback AI analyzer."""
    nvidia_engine: Any | None = None
    try:
        nvidia_engine = get_configured_nvidia_analyzer()
    except ServiceUnavailableError:
        if not settings.ai_fallback_enabled:
            raise
        logger.warning(
            "Primary NVIDIA provider is misconfigured (missing NVIDIA_MODEL_ID); checking configured fallback providers."
        )

    engines_by_name: dict[str, Any | None] = {
        "gemini": get_configured_gemini_analyzer(),
        "groq": get_configured_groq_analyzer(),
        "nvidia": nvidia_engine,
    }

    primary_pref = settings.ai_primary_provider
    if primary_pref == "groq":
        priority_order = ["groq", "gemini", "nvidia"]
    elif primary_pref == "nvidia":
        priority_order = ["nvidia", "gemini", "groq"]
    else:
        priority_order = ["gemini", "groq", "nvidia"]

    if not settings.ai_fallback_enabled:
        return engines_by_name.get(primary_pref)

    configured: list[tuple[str, Any]] = [
        (name, engines_by_name[name])
        for name in priority_order
        if engines_by_name.get(name) is not None
    ]
    if not configured:
        return None
    if len(configured) == 1:
        return configured[0][1]

    p_name, primary = configured[0]
    f_name, fallback = configured[1]
    extra = configured[2:]
    composite_key = (
        "failover",
        tuple((name, id(eng)) for name, eng in configured),
    )
    cached = _analyzer_registry.get(composite_key)
    if cached is not None and not cached.is_closed:
        return cached

    wrapper = FailoverAIAnalyzer(
        primary=primary,
        fallback=fallback,
        primary_name=p_name,
        fallback_name=f_name,
        extra_fallbacks=extra,
    )
    _analyzer_registry[composite_key] = wrapper
    return wrapper


def get_analysis_service() -> AnalysisService:
    """FastAPI dependency provider for AnalysisService."""
    return AnalysisService(analyzer=get_configured_ai_analyzer())
