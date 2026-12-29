"""NVIDIA NIM OpenAI-compatible chat completions adapter sharing BriefReady grounding & schemas."""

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
from app.services.groq_analyzer import (
    StructuredJsonAIAnalyzer,
    _compute_backoff_delay,
    build_openai_json_response_format,
)

logger = logging.getLogger(__name__)

DEFAULT_NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"


class NvidiaNimAIAnalyzer(StructuredJsonAIAnalyzer):
    """Async NVIDIA NIM adapter calling /chat/completions with OpenAI-compatible schemas."""

    def __init__(
        self,
        api_key: str,
        model_id: str,
        timeout_seconds: float = 45.0,
        client: httpx.AsyncClient | None = None,
        *,
        max_tokens: int = 8192,
        max_attempts: int = 3,
        retry_backoff_seconds: float = 0.5,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
        base_url: str = DEFAULT_NVIDIA_BASE_URL,
    ) -> None:
        cleaned_key = api_key.strip() if isinstance(api_key, str) else ""
        if not cleaned_key:
            raise ServiceUnavailableError(
                message="AI analysis engine is not configured. Missing NVIDIA API key.",
            )
        cleaned_model = model_id.strip() if isinstance(model_id, str) else ""
        if not cleaned_model:
            raise ServiceUnavailableError(
                message="AI analysis engine is not configured. Missing NVIDIA_MODEL_ID.",
            )
        super().__init__(
            model=cleaned_model,
            max_attempts=max_attempts,
            retry_backoff_seconds=retry_backoff_seconds,
            sleep_fn=sleep_fn,
        )
        self._api_key = cleaned_key
        self._timeout_seconds = max(1.0, timeout_seconds)
        self._max_tokens = max(1024, min(32768, max_tokens))
        self._base_url = base_url.strip().rstrip("/") or DEFAULT_NVIDIA_BASE_URL
        self._client = client or httpx.AsyncClient(
            timeout=self._timeout_seconds,
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
        )
        self.last_response_format_mode: str = "json_schema"
        self.unsupported_parameters: set[str] = set()
        self._disable_thinking_supported: bool = "qwen" in cleaned_model.lower()

    def _resolve_stage_max_tokens(self, schema_name: str) -> int:
        """Select stage-appropriate token ceiling to avoid reasoning truncation retries."""
        if self._max_tokens < 8192:
            return self._max_tokens
        if schema_name == "briefready_analysis_response":
            return min(32768, max(self._max_tokens, 12288))
        if schema_name == "briefready_project_brief":
            return min(32768, max(self._max_tokens, 10240))
        if schema_name in {"briefready_clarifications_response", "briefready_deliverables_response"}:
            return min(self._max_tokens, 6144)
        return self._max_tokens

    def __repr__(self) -> str:
        return (
            f"NvidiaNimAIAnalyzer(model={self._model!r}, "
            f"base_url={self._base_url!r}, timeout_seconds={self._timeout_seconds!r}, api_key='***')"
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
            return None, response.text[:500].lower() if response.text else ""
        if not isinstance(body, dict):
            return None, ""
        err = body.get("error")
        if isinstance(err, dict):
            code = err.get("code") or err.get("type")
            msg = err.get("message")
            return (
                str(code).strip().lower() if code else None,
                msg.lower() if isinstance(msg, str) else "",
            )
        detail = body.get("detail")
        if isinstance(detail, str):
            return None, detail.lower()
        return None, ""

    @staticmethod
    def _classify_4xx_error(err_code: str | None, err_msg: str) -> tuple[bool, bool, bool]:
        """Classify rate-limit, context-length, and response_format compatibility rejections."""
        is_rate_limit = (
            err_code in {"rate_limit_exceeded", "tokens_exceeded"}
            or "rate limit" in err_msg
            or "too many requests" in err_msg
        )
        is_context_limit = not is_rate_limit and (
            err_code == "context_length_exceeded"
            or "context length" in err_msg
            or "maximum context" in err_msg
            or "too many tokens" in err_msg
            or "request too large" in err_msg
        )
        is_format_unsupported = (
            "response_format" in err_msg
            or "json_schema" in err_msg
            or "json_object" in err_msg
            or "guided_json" in err_msg
            or err_code == "json_validate_failed"
            or ("schema" in err_msg and ("unsupported" in err_msg or "invalid" in err_msg))
        )
        return is_rate_limit, is_context_limit, is_format_unsupported

    async def _execute_json_completion(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_name: str,
        json_schema: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute NVIDIA NIM /chat/completions with strict JSON format downgrade & bounded retries."""
        if self._closed:
            raise ServiceUnavailableError(
                message="AI analysis client is closed and unavailable.",
            )

        endpoint = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        attempt_max_tokens = self._resolve_stage_max_tokens(schema_name)
        format_mode = "json_schema"  # "json_schema" -> "json_object" -> "none"

        for attempt in range(1, self._max_attempts + 1):
            has_next = attempt < self._max_attempts
            effective_timeout = clamp_request_timeout(self._timeout_seconds)
            if effective_timeout is None:
                raise AIProviderTimeoutError(
                    message="AI analysis deadline reached before finishing. Please retry.",
                )
            payload: dict[str, Any] = {
                "model": self._model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.1,
                "max_tokens": attempt_max_tokens,
            }
            if format_mode == "json_schema":
                payload["response_format"] = build_openai_json_response_format(
                    schema_name=schema_name,
                    json_schema=json_schema,
                    use_strict_schema=True,
                )
            elif format_mode == "json_object":
                payload["response_format"] = build_openai_json_response_format(
                    schema_name=schema_name,
                    json_schema=json_schema,
                    use_strict_schema=False,
                )
            if self._disable_thinking_supported:
                payload["chat_template_kwargs"] = {"enable_thinking": False}

            self.last_response_format_mode = format_mode

            try:
                response = await self._client.post(
                    endpoint,
                    headers=headers,
                    json=payload,
                    timeout=effective_timeout,
                )
            except httpx.TimeoutException as exc:
                logger.warning(
                    "NVIDIA NIM request timed out after %ss: model=%s attempt=%d/%d",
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
                    "NVIDIA NIM transport failure: model=%s error_type=%s attempt=%d/%d",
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
                    "Unexpected error calling NVIDIA NIM provider: model=%s error_type=%s",
                    self._model,
                    type(exc).__name__,
                )
                raise AIProviderError(
                    message="Unexpected error while communicating with AI analysis provider.",
                ) from exc

            if response.status_code in {401, 403}:
                logger.error(
                    "NVIDIA NIM authentication/permission failure: model=%s status=%d",
                    self._model,
                    response.status_code,
                )
                raise ServiceUnavailableError(
                    message="AI provider authentication or configuration error. Please contact the service administrator.",
                )

            if response.status_code == 404:
                logger.error("NVIDIA NIM model unavailable: model=%s status=404", self._model)
                raise ServiceUnavailableError(
                    message="Configured NVIDIA NIM model is currently unavailable.",
                )

            if response.status_code == 429:
                logger.warning(
                    "NVIDIA NIM rate limit exceeded: model=%s status=429 attempt=%d/%d",
                    self._model,
                    attempt,
                    self._max_attempts,
                )
                if has_next and has_budget_for_retry(3.0):
                    delay = _compute_backoff_delay(
                        attempt,
                        max(1.5, self._retry_backoff_seconds),
                        response.headers.get("retry-after"),
                        max_seconds=5.0,
                    )
                    if delay > 0:
                        await self._sleep(delay)
                    continue
                raise RateLimitExceededError()

            if response.status_code in {500, 502, 503, 504}:
                logger.warning(
                    "NVIDIA NIM server unavailable: model=%s status=%d attempt=%d/%d",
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
                err_code, err_msg = self._extract_error_details(response)
                is_rate_limit, is_context_limit, is_format_unsupported = (
                    self._classify_4xx_error(err_code, err_msg)
                )
                logger.error(
                    "NVIDIA NIM API error: model=%s status=%d err_code=%s mode=%s attempt=%d/%d",
                    self._model,
                    response.status_code,
                    err_code or "unknown",
                    format_mode,
                    attempt,
                    self._max_attempts,
                )
                if is_context_limit or response.status_code == 413:
                    raise AIProviderError(
                        message="Submitted request and documents exceed the AI model context limit. Shorten the input or remove oversized files and retry.",
                    )
                if is_rate_limit:
                    if has_next:
                        delay = _compute_backoff_delay(
                            attempt,
                            self._retry_backoff_seconds,
                            response.headers.get("retry-after"),
                        )
                        if delay > 0:
                            await self._sleep(delay)
                        continue
                    raise RateLimitExceededError()

                if has_next and response.status_code in {400, 422}:
                    if self._disable_thinking_supported and (
                        "chat_template_kwargs" in err_msg or "enable_thinking" in err_msg
                    ):
                        self._disable_thinking_supported = False
                        self.unsupported_parameters.add("chat_template_kwargs")
                        continue
                    if format_mode == "json_schema" and is_format_unsupported:
                        self.unsupported_parameters.add("response_format:json_schema")
                        format_mode = "json_object"
                        continue
                    if format_mode == "json_object" and is_format_unsupported:
                        self.unsupported_parameters.add("response_format:json_object")
                        format_mode = "none"
                        continue

                raise AIProviderError(
                    message="AI analysis provider could not produce a schema-valid JSON response for this input. Please retry analysis.",
                )

            try:
                resp_json = response.json()
            except ValueError as exc:
                logger.error("NVIDIA NIM returned non-JSON HTTP 200 body: model=%s", self._model)
                if has_next:
                    continue
                raise AIProviderError(
                    message="AI analysis provider returned invalid JSON output.",
                ) from exc

            choices = resp_json.get("choices") if isinstance(resp_json, dict) else None
            if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                logger.warning(
                    "NVIDIA NIM returned no choices: model=%s attempt=%d/%d",
                    self._model,
                    attempt,
                    self._max_attempts,
                )
                if has_next:
                    continue
                raise AIProviderError(message="AI analysis provider returned an empty response.")

            first_choice = choices[0]
            finish_reason = first_choice.get("finish_reason")
            message = first_choice.get("message")
            raw_content = message.get("content") if isinstance(message, dict) else None

            if not isinstance(raw_content, str) or not raw_content.strip():
                logger.warning(
                    "NVIDIA NIM returned empty message content: model=%s finish_reason=%s attempt=%d/%d",
                    self._model,
                    finish_reason,
                    attempt,
                    self._max_attempts,
                )
                if has_next:
                    attempt_max_tokens = min(32768, max(attempt_max_tokens * 2, 16384))
                    continue
                raise AIProviderError(message="AI analysis provider returned an empty response.")

            if finish_reason == "length":
                logger.warning(
                    "NVIDIA NIM completion hit finish_reason=length: model=%s tokens=%d attempt=%d/%d",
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

            try:
                return self._parse_json_object(raw_content)
            except json.JSONDecodeError as exc:
                logger.error(
                    "NVIDIA NIM returned invalid JSON text: model=%s error=%s attempt=%d/%d",
                    self._model,
                    exc.msg,
                    attempt,
                    self._max_attempts,
                )
                if has_next:
                    attempt_max_tokens = min(32768, max(attempt_max_tokens * 2, 16384))
                    if format_mode == "json_schema":
                        format_mode = "json_object"
                    continue
                raise AIProviderError(
                    message="AI analysis provider returned invalid JSON output.",
                ) from exc
            except ValueError as exc:
                logger.error(
                    "NVIDIA NIM returned non-object JSON payload: model=%s attempt=%d/%d",
                    self._model,
                    attempt,
                    self._max_attempts,
                )
                if has_next:
                    if format_mode == "json_schema":
                        format_mode = "json_object"
                    continue
                raise AIProviderError(
                    message="AI analysis provider returned an invalid JSON structure.",
                ) from exc

        raise AIProviderError()
