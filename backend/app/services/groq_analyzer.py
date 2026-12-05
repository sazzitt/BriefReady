"""Groq AI provider adapter implementing BaseAIAnalyzer."""

import inspect
import json
import logging
from typing import Any

import groq
from groq import AsyncGroq
from pydantic import ValidationError

from app.core.exceptions import (
    AIProviderError,
    AIProviderTimeoutError,
    RateLimitExceededError,
    ServiceUnavailableError,
)
from app.schemas.analysis import AnalysisResponse
from app.schemas.requirement import ClientRequest, RequirementStatus

logger = logging.getLogger(__name__)

# Models on Groq supporting response_format={"type": "json_schema", "strict": True}
_STRICT_JSON_SCHEMA_MODEL_PREFIXES: tuple[str, ...] = (
    "openai/gpt-oss-",
    "moonshotai/kimi-k2-",
    "meta-llama/llama-4-",
)

# Deterministic clarification_needed mapping per requirement status
_STATUS_CLARIFICATION_MAP: dict[RequirementStatus, bool] = {
    RequirementStatus.CONFIRMED: False,
    RequirementStatus.UNCLEAR: True,
    RequirementStatus.MISSING: True,
}

# Strict-mode compatible JSON schema aligned with AnalysisResponse
ANALYSIS_RESPONSE_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "original_request": {"type": "string"},
        "requirements": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["CONFIRMED", "UNCLEAR", "MISSING"],
                    },
                    "source_text": {
                        "anyOf": [
                            {"type": "string"},
                            {"type": "null"},
                        ]
                    },
                    "clarification_needed": {"type": "boolean"},
                },
                "required": [
                    "id",
                    "title",
                    "description",
                    "status",
                    "source_text",
                    "clarification_needed",
                ],
            },
        },
        "total_requirements": {"type": "integer"},
        "confirmed_count": {"type": "integer"},
        "unclear_count": {"type": "integer"},
        "missing_count": {"type": "integer"},
    },
    "required": [
        "original_request",
        "requirements",
        "total_requirements",
        "confirmed_count",
        "unclear_count",
        "missing_count",
    ],
}

BRIEFREADY_SYSTEM_PROMPT = """You are the BriefReady Requirements Analyst.
Your task is to extract and classify project requirements from an unstructured client request into a single JSON object.

CLASSIFICATION RULES (strictly enforce):
1. CONFIRMED: The client explicitly provided the requirement or information with sufficient clarity and concrete intent.
   - Set clarification_needed to false (unless a minor implementation detail remains ambiguous).
   - Set source_text to the exact supporting excerpt from the client's original_text.
2. UNCLEAR: The client explicitly mentioned the topic, requirement, or decision, but it remains incomplete, vague, approximate, undecided, tentative, or insufficiently specific.
   - Examples of UNCLEAR:
     * "I have not decided the deadline yet." (deadline is mentioned, but undecided)
     * "I want a modern-looking website." (subjective styling, no concrete criteria)
     * "My budget is around ₹25,000." (approximate budget requiring exact confirmation if fixed pricing is needed)
     * "I may need payment integration." (tentative or optional requirement)
     * "I want good performance." (no measurable latency or load target)
   - Set clarification_needed to true.
   - Set source_text to the exact supporting excerpt from the client's original_text.
3. MISSING: Important information required for a complete, actionable project brief that the client did NOT mention anywhere in the request (for example: deadline, budget, payment integration, authentication, or hosting when omitted completely).
   - Set source_text to null.
   - Set clarification_needed to true.

CRITICAL DISTINCTION BETWEEN UNCLEAR AND MISSING:
- Explicitly mentioned by the client, even if undecided, approximate, or lacking an exact value = UNCLEAR (with source_text quoting the client's mention).
- Not mentioned anywhere in the client's text = MISSING (with source_text set to null).
- Never classify a topic as MISSING merely because its exact value is unavailable or undecided when the client explicitly referred to it.

GROUNDING AND INTEGRITY RULES:
- Never invent client requirements or features the client did not ask for.
- Never convert an assumption or best guess into a CONFIRMED requirement.
- Preserve the client's original wording and meaning.
- Include source_text ONLY when an actual supporting passage exists verbatim in the client's original_text; use null for all MISSING requirements.
- Missing information must NOT be presented as something the client explicitly requested.
- Keep requirement id values sequential (e.g., "REQ-001", "REQ-002") and keep title and description clear and concise.
- The original_request field in your JSON response MUST match the submitted client request verbatim.
- Ensure total_requirements equals len(requirements), and confirmed_count, unclear_count, and missing_count match the exact counts of requirements in each status.
- Respond ONLY with valid JSON matching the required schema."""


def _normalize_whitespace_lower(text: str) -> str:
    """Collapse internal whitespace and lowercase for resilient substring evidence checks."""
    return " ".join(text.split()).lower()


class GroqAIAnalyzer:
    """Async Groq adapter translating ClientRequest into validated AnalysisResponse."""

    def __init__(
        self,
        api_key: str,
        model: str = "openai/gpt-oss-120b",
        timeout_seconds: float = 30.0,
        client: AsyncGroq | None = None,
    ) -> None:
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise ServiceUnavailableError(
                message="AI analysis engine is not configured. Missing Groq API key.",
            )
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._client = client or AsyncGroq(
            api_key=cleaned_key,
            timeout=timeout_seconds,
        )
        self._closed = False

    @property
    def is_closed(self) -> bool:
        """Return whether this analyzer's underlying HTTP client has been closed."""
        return self._closed

    async def close(self) -> None:
        """Close the underlying AsyncGroq HTTP client idempotently."""
        if self._closed:
            return
        self._closed = True
        close_fn = getattr(self._client, "close", None)
        if close_fn is None:
            return
        result = close_fn()
        if inspect.isawaitable(result):
            await result

    def _build_response_format(self) -> dict[str, Any]:
        """Select strict json_schema when supported, otherwise json_object mode."""
        if self._model.startswith(_STRICT_JSON_SCHEMA_MODEL_PREFIXES):
            return {
                "type": "json_schema",
                "json_schema": {
                    "name": "briefready_analysis_response",
                    "strict": True,
                    "schema": ANALYSIS_RESPONSE_JSON_SCHEMA,
                },
            }
        return {"type": "json_object"}

    @staticmethod
    def _build_user_prompt(request: ClientRequest) -> str:
        """Format the client request and optional project context for the model."""
        parts = [
            "Analyze the following client request and return a JSON object.",
            "",
            f"CLIENT_REQUEST:\n{request.original_text}",
        ]
        if request.project_context:
            parts.extend(["", f"PROJECT_CONTEXT:\n{request.project_context}"])
        return "\n".join(parts)

    def _validate_source_grounding(
        self,
        response: AnalysisResponse,
        submitted_original_text: str,
    ) -> None:
        """Ensure MISSING items have null source_text and all evidence exists in submitted text."""
        normalized_original = _normalize_whitespace_lower(submitted_original_text)
        for item in response.requirements:
            if item.status == RequirementStatus.MISSING and item.source_text is not None:
                logger.warning(
                    "Groq returned non-null source_text for MISSING requirement: model=%s req_id=%s",
                    self._model,
                    item.id,
                )
                raise AIProviderError(
                    message="AI analysis provider returned invalid evidence for a missing requirement.",
                )

            if item.source_text is not None:
                normalized_source = _normalize_whitespace_lower(item.source_text)
                if normalized_source not in normalized_original:
                    logger.warning(
                        "Groq returned ungrounded source_text not found in client request: model=%s req_id=%s",
                        self._model,
                        item.id,
                    )
                    raise AIProviderError(
                        message="AI analysis provider returned ungrounded source evidence.",
                    )

    def _normalize_clarification_flags(
        self,
        response: AnalysisResponse,
        submitted_original_text: str,
    ) -> AnalysisResponse:
        """Deterministically align clarification_needed with requirement status without altering status."""
        normalized_items = []
        for item in response.requirements:
            expected_clarification = _STATUS_CLARIFICATION_MAP[item.status]
            if item.clarification_needed != expected_clarification:
                logger.info(
                    "Corrected inconsistent clarification_needed flag: model=%s req_id=%s status=%s",
                    self._model,
                    item.id,
                    item.status.value,
                )
                normalized_items.append(
                    item.model_copy(update={"clarification_needed": expected_clarification})
                )
            else:
                normalized_items.append(item)

        return response.model_copy(
            update={
                "original_request": submitted_original_text,
                "requirements": normalized_items,
            }
        )

    async def analyze_request(self, request: ClientRequest) -> AnalysisResponse:
        """Call Groq chat completions and validate the response with Pydantic."""
        if self._closed:
            raise ServiceUnavailableError(
                message="AI analysis client is closed and unavailable.",
            )

        try:
            completion = await self._client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": BRIEFREADY_SYSTEM_PROMPT},
                    {"role": "user", "content": self._build_user_prompt(request)},
                ],
                temperature=0.1,
                response_format=self._build_response_format(),
            )
        except (groq.AuthenticationError, groq.PermissionDeniedError) as exc:
            logger.error(
                "Groq authentication/permission failure: model=%s status=%s",
                self._model,
                getattr(exc, "status_code", "unknown"),
            )
            raise ServiceUnavailableError(
                message="AI provider authentication or configuration error. Please contact the service administrator.",
            ) from exc
        except groq.RateLimitError as exc:
            logger.warning(
                "Groq rate limit exceeded: model=%s status=%s",
                self._model,
                getattr(exc, "status_code", 429),
            )
            raise RateLimitExceededError() from exc
        except groq.APITimeoutError as exc:
            logger.warning(
                "Groq request timed out after %ss: model=%s",
                self._timeout_seconds,
                self._model,
            )
            raise AIProviderTimeoutError() from exc
        except (groq.APIConnectionError, groq.InternalServerError) as exc:
            logger.warning(
                "Groq provider unavailable: model=%s error_type=%s",
                self._model,
                type(exc).__name__,
            )
            raise ServiceUnavailableError(
                message="AI analysis provider is temporarily unavailable. Please try again shortly.",
            ) from exc
        except groq.GroqError as exc:
            logger.error(
                "Groq provider error: model=%s error_type=%s status=%s",
                self._model,
                type(exc).__name__,
                getattr(exc, "status_code", "unknown"),
            )
            raise AIProviderError() from exc
        except Exception as exc:
            logger.error(
                "Unexpected error calling Groq provider: model=%s error_type=%s",
                self._model,
                type(exc).__name__,
            )
            raise AIProviderError(
                message="Unexpected error while communicating with AI analysis provider.",
            ) from exc

        choices = getattr(completion, "choices", None)
        if not choices:
            logger.error("Groq completion returned no choices: model=%s", self._model)
            raise AIProviderError(
                message="AI analysis provider returned an empty response.",
            )

        raw_content = getattr(choices[0].message, "content", None)
        if not isinstance(raw_content, str) or not raw_content.strip():
            logger.error("Groq completion message content was empty: model=%s", self._model)
            raise AIProviderError(
                message="AI analysis provider returned an empty response.",
            )

        try:
            parsed_payload = json.loads(raw_content)
        except json.JSONDecodeError as exc:
            logger.error(
                "Groq returned invalid JSON: model=%s error=%s",
                self._model,
                exc.msg,
            )
            raise AIProviderError(
                message="AI analysis provider returned invalid JSON output.",
            ) from exc

        if not isinstance(parsed_payload, dict):
            logger.error(
                "Groq returned non-object JSON payload: model=%s type=%s",
                self._model,
                type(parsed_payload).__name__,
            )
            raise AIProviderError(
                message="AI analysis provider returned an invalid JSON structure.",
            )

        try:
            validated = AnalysisResponse.model_validate(parsed_payload)
        except ValidationError as exc:
            logger.error(
                "Groq response failed AnalysisResponse validation: model=%s error_count=%d",
                self._model,
                exc.error_count(),
            )
            raise AIProviderError(
                message="AI analysis provider response failed schema validation.",
            ) from exc

        self._validate_source_grounding(validated, request.original_text)
        return self._normalize_clarification_flags(validated, request.original_text)
