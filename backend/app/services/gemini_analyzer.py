"""Google Gemini native generateContent adapter sharing BriefReady grounding & schemas."""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from app.core.exceptions import (
    AIProviderError,
    AIProviderTimeoutError,
    RateLimitExceededError,
    ServiceUnavailableError,
)
from app.services.ai_deadline import clamp_request_timeout, has_budget_for_retry
from app.services.groq_analyzer import StructuredJsonAIAnalyzer, _compute_backoff_delay

logger = logging.getLogger(__name__)

_DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_BLOCKED_FINISH_REASONS: frozenset[str] = frozenset(
    {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "LANGUAGE"}
)


def _normalize_gemini_model_id(model: str) -> str:
    cleaned = model.strip()
    if cleaned.startswith("models/"):
        cleaned = cleaned[len("models/") :]
    return cleaned or "gemini-3.8-flash"


class GeminiAIAnalyzer(StructuredJsonAIAnalyzer):
    """Async Google Gemini REST adapter using native responseJsonSchema structured outputs."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.8-flash",
        timeout_seconds: float = 30.0,
        client: httpx.AsyncClient | None = None,
        *,
        max_output_tokens: int = 8192,
        thinking_level: str = "LOW",
        max_attempts: int = 3,
        retry_backoff_seconds: float = 0.5,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
        base_url: str = _DEFAULT_GEMINI_BASE_URL,
    ) -> None:
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise ServiceUnavailableError(
                message="AI analysis engine is not configured. Missing Gemini API key.",
            )
        normalized_model = _normalize_gemini_model_id(model)
        super().__init__(
            model=normalized_model,
            max_attempts=max_attempts,
            retry_backoff_seconds=retry_backoff_seconds,
            sleep_fn=sleep_fn,
        )
        self._api_key = cleaned_key
        self._timeout_seconds = max(1.0, timeout_seconds)
        self._max_output_tokens = max(1024, min(65536, max_output_tokens))
        self._thinking_level = thinking_level.upper() if thinking_level else "LOW"
        self._base_url = base_url.rstrip("/")
        self._client = client or httpx.AsyncClient(timeout=self._timeout_seconds)

    def __repr__(self) -> str:
        return (
            f"GeminiAIAnalyzer(model={self._model!r}, "
            f"timeout_seconds={self._timeout_seconds!r}, api_key='***')"
        )

    async def close(self) -> None:
        """Close the underlying httpx.AsyncClient idempotently."""
        if self._closed:
            return
        self._closed = True
        close_fn = getattr(self._client, "aclose", None) or getattr(self._client, "close", None)
        if close_fn is None:
            return
        result = close_fn()
        if hasattr(result, "__await__"):
            await result

    @staticmethod
    def _extract_error_details(response: httpx.Response) -> tuple[str | None, str]:
        try:
            body = response.json()
        except ValueError:
            return None, ""
        if not isinstance(body, dict):
            return None, ""
        err = body.get("error")
        if not isinstance(err, dict):
            return None, ""
        status = err.get("status")
        msg = err.get("message")
        return (
            status.strip().lower() if isinstance(status, str) and status.strip() else None,
            msg.lower() if isinstance(msg, str) else "",
        )

    async def _execute_json_completion(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        json_schema: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute native Gemini generateContent with responseJsonSchema and bounded retries."""
        del schema_name
        if self._closed:
            raise ServiceUnavailableError(
                message="AI analysis client is closed and unavailable.",
            )

        endpoint = f"{self._base_url}/models/{self._model}:generateContent"
        headers = {
            "x-goog-api-key": self._api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        attempt_max_tokens = self._max_output_tokens
        use_thinking_config = self._model.startswith("gemini-3")
        omit_json_schema = False

        for attempt in range(1, self._max_attempts + 1):
            has_next = attempt < self._max_attempts
            effective_timeout = clamp_request_timeout(self._timeout_seconds)
            if effective_timeout is None:
                raise AIProviderTimeoutError(
                    message="AI analysis deadline reached before finishing. Please retry.",
                )
            generation_config: dict[str, Any] = {
                "temperature": 0.1,
                "maxOutputTokens": attempt_max_tokens,
                "responseMimeType": "application/json",
            }
            if not omit_json_schema:
                generation_config["responseJsonSchema"] = json_schema
            if use_thinking_config:
                generation_config["thinkingConfig"] = {"thinkingLevel": self._thinking_level}

            payload: dict[str, Any] = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": generation_config,
            }

            try:
                response = await self._client.post(
                    endpoint,
                    headers=headers,
                    json=payload,
                    timeout=effective_timeout,
                )
            except httpx.TimeoutException as exc:
                logger.warning(
                    "Gemini request timed out after %ss: model=%s attempt=%d/%d",
                    effective_timeout,
                    self._model,
                    attempt,
                    self._max_attempts,
                )
                if has_next and has_budget_for_retry(3.0):
                    delay = _compute_backoff_delay(attempt, self._retry_backoff_seconds)
                    if delay > 0:
                        await self._sleep(delay)
                    continue
                raise AIProviderTimeoutError() from exc
            except httpx.HTTPError as exc:
                logger.warning(
                    "Gemini transport failure: model=%s error_type=%s attempt=%d/%d",
                    self._model,
                    type(exc).__name__,
                    attempt,
                    self._max_attempts,
                )
                if has_next and has_budget_for_retry(3.0):
                    delay = _compute_backoff_delay(attempt, self._retry_backoff_seconds)
                    if delay > 0:
                        await self._sleep(delay)
                    continue
                raise ServiceUnavailableError(
                    message="AI analysis provider is temporarily unavailable. Please try again shortly.",
                ) from exc
            except Exception as exc:
                logger.error(
                    "Unexpected error calling Gemini provider: model=%s error_type=%s",
                    self._model,
                    type(exc).__name__,
                )
                raise AIProviderError(
                    message="Unexpected error while communicating with AI analysis provider.",
                ) from exc

            if response.status_code in {401, 403}:
                logger.error(
                    "Gemini authentication/permission failure: model=%s status=%d",
                    self._model,
                    response.status_code,
                )
                raise ServiceUnavailableError(
                    message="AI provider authentication or configuration error. Please contact the service administrator.",
                )

            if response.status_code == 404:
                logger.error("Gemini model unavailable: model=%s status=404", self._model)
                raise ServiceUnavailableError(
                    message="Configured Gemini model is currently unavailable.",
                )

            if response.status_code == 429:
                logger.warning(
                    "Gemini rate limit exceeded: model=%s status=429 attempt=%d/%d",
                    self._model,
                    attempt,
                    self._max_attempts,
                )
                if has_next and has_budget_for_retry(3.0):
                    delay = _compute_backoff_delay(
                        attempt,
                        self._retry_backoff_seconds,
                        response.headers.get("retry-after"),
                    )
                    if delay > 0:
                        await self._sleep(delay)
                    continue
                raise RateLimitExceededError()

            if response.status_code in {500, 502, 503, 504}:
                logger.warning(
                    "Gemini server unavailable: model=%s status=%d attempt=%d/%d",
                    self._model,
                    response.status_code,
                    attempt,
                    self._max_attempts,
                )
                if has_next and has_budget_for_retry(3.0):
                    delay = _compute_backoff_delay(attempt, self._retry_backoff_seconds)
                    if delay > 0:
                        await self._sleep(delay)
                    continue
                raise ServiceUnavailableError(
                    message="AI analysis provider is temporarily unavailable. Please try again shortly.",
                )

            if response.status_code != 200:
                err_status, err_msg = self._extract_error_details(response)
                logger.error(
                    "Gemini API error: model=%s status=%d err_status=%s attempt=%d/%d",
                    self._model,
                    response.status_code,
                    err_status or "unknown",
                    attempt,
                    self._max_attempts,
                )
                if (
                    response.status_code == 413
                    or "exceeds the maximum number of tokens" in err_msg
                    or "context length" in err_msg
                    or "request too large" in err_msg
                ):
                    raise AIProviderError(
                        message="Submitted request and documents exceed the AI model context limit. Shorten the input or remove oversized files and retry.",
                    )
                if has_next and response.status_code == 400:
                    if use_thinking_config and "thinking" in err_msg:
                        use_thinking_config = False
                        continue
                    if not omit_json_schema and (
                        "schema" in err_msg
                        or "responsejsonschema" in err_msg
                        or "nesting" in err_msg
                    ):
                        omit_json_schema = True
                        continue
                raise AIProviderError(
                    message="AI analysis provider could not produce a schema-valid JSON response for this input. Please retry analysis.",
                )

            try:
                resp_json = response.json()
            except ValueError as exc:
                logger.error("Gemini returned non-JSON HTTP 200 body: model=%s", self._model)
                if has_next:
                    continue
                raise AIProviderError(
                    message="AI analysis provider returned invalid JSON output.",
                ) from exc

            if not isinstance(resp_json, dict):
                raise AIProviderError(message="AI analysis provider returned an invalid response.")

            prompt_feedback = resp_json.get("promptFeedback")
            if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
                logger.warning(
                    "Gemini blocked prompt output: model=%s block_reason=%s",
                    self._model,
                    prompt_feedback.get("blockReason"),
                )
                raise AIProviderError(
                    message="AI analysis provider declined to process the generated response safely.",
                )

            candidates = resp_json.get("candidates")
            if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
                logger.warning(
                    "Gemini returned no candidates: model=%s attempt=%d/%d",
                    self._model,
                    attempt,
                    self._max_attempts,
                )
                if has_next:
                    continue
                raise AIProviderError(message="AI analysis provider returned an empty response.")

            candidate = candidates[0]
            finish_reason = candidate.get("finishReason")
            if isinstance(finish_reason, str) and finish_reason in _BLOCKED_FINISH_REASONS:
                logger.warning(
                    "Gemini candidate blocked: model=%s finish_reason=%s",
                    self._model,
                    finish_reason,
                )
                raise AIProviderError(
                    message="AI analysis provider declined or filtered the generated output.",
                )

            if finish_reason == "MAX_TOKENS":
                logger.warning(
                    "Gemini completion hit MAX_TOKENS: model=%s tokens=%d attempt=%d/%d",
                    self._model,
                    attempt_max_tokens,
                    attempt,
                    self._max_attempts,
                )
                if has_next:
                    attempt_max_tokens = min(32768, max(attempt_max_tokens * 2, 16384))
                    continue
                raise AIProviderError(
                    message="AI analysis output exceeded completion token limit before finishing. Please retry analysis or split large specifications into smaller documents.",
                )

            content = candidate.get("content")
            parts = content.get("parts") if isinstance(content, dict) else None
            text_chunks: list[str] = []
            if isinstance(parts, list):
                for part in parts:
                    if isinstance(part, dict) and not part.get("thought"):
                        txt = part.get("text")
                        if isinstance(txt, str) and txt.strip():
                            text_chunks.append(txt)

            raw_content = "\n".join(text_chunks).strip()
            if not raw_content:
                logger.warning(
                    "Gemini returned empty text parts: model=%s finish_reason=%s attempt=%d/%d",
                    self._model,
                    finish_reason,
                    attempt,
                    self._max_attempts,
                )
                if has_next:
                    attempt_max_tokens = min(32768, max(attempt_max_tokens * 2, 16384))
                    continue
                raise AIProviderError(message="AI analysis provider returned an empty response.")

            try:
                return self._parse_json_object(raw_content)
            except json.JSONDecodeError as exc:
                logger.error(
                    "Gemini returned invalid JSON text: model=%s error=%s attempt=%d/%d",
                    self._model,
                    exc.msg,
                    attempt,
                    self._max_attempts,
                )
                if has_next:
                    attempt_max_tokens = min(32768, max(attempt_max_tokens * 2, 16384))
                    omit_json_schema = True
                    continue
                raise AIProviderError(
                    message="AI analysis provider returned invalid JSON output.",
                ) from exc
            except ValueError as exc:
                logger.error(
                    "Gemini returned non-object JSON payload: model=%s attempt=%d/%d",
                    self._model,
                    attempt,
                    self._max_attempts,
                )
                if has_next:
                    continue
                raise AIProviderError(
                    message="AI analysis provider returned an invalid JSON structure.",
                ) from exc

        raise AIProviderError()
