"""Application exceptions and FastAPI exception handlers."""

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.schemas.error import ErrorDetail, ErrorResponse

logger = logging.getLogger(__name__)


class AppException(Exception):
    """Base application exception mapped to a structured ErrorResponse."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        details: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


class ServiceUnavailableError(AppException):
    """Raised when a required backend capability or external engine is unavailable."""

    def __init__(
        self,
        message: str = "Service is temporarily unavailable.",
        details: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="SERVICE_UNAVAILABLE",
            message=message,
            details=details,
        )


class RateLimitExceededError(AppException):
    """Raised when an upstream AI provider enforces a rate limit (HTTP 429)."""

    def __init__(
        self,
        message: str = "AI provider rate limit exceeded. Please try again shortly.",
        details: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="RATE_LIMIT_EXCEEDED",
            message=message,
            details=details,
        )


class AIProviderTimeoutError(AppException):
    """Raised when an upstream AI provider request times out."""

    def __init__(
        self,
        message: str = "AI analysis request timed out. Please try again.",
        details: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            code="AI_PROVIDER_TIMEOUT",
            message=message,
            details=details,
        )


class AIProviderError(AppException):
    """Raised when the AI provider returns an invalid, unusable, or unexpected response."""

    def __init__(
        self,
        message: str = "AI analysis provider returned an invalid or unexpected response.",
        details: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="AI_PROVIDER_ERROR",
            message=message,
            details=details,
        )


class UnauthorizedError(AppException):
    """Raised when authentication credentials are missing, invalid, or expired."""

    def __init__(
        self,
        message: str = "Authentication required.",
        details: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="UNAUTHORIZED",
            message=message,
            details=details,
        )


class ForbiddenError(AppException):
    """Raised when the caller lacks permission for the requested operation."""

    def __init__(
        self,
        message: str = "Access denied.",
        details: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message=message,
            details=details,
        )


class NotFoundError(AppException):
    """Raised when a requested resource does not exist or is not accessible to the caller."""

    def __init__(
        self,
        message: str = "Resource not found.",
        details: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            code="NOT_FOUND",
            message=message,
            details=details,
        )


class ConflictError(AppException):
    """Raised when an operation conflicts with existing database or state constraints."""

    def __init__(
        self,
        message: str = "Resource conflict.",
        details: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            code="CONFLICT",
            message=message,
            details=details,
        )


class DocumentValidationError(AppException):
    """Raised when an uploaded document fails format, signature, or content validation."""

    def __init__(
        self,
        message: str = "Invalid or unsupported document upload.",
        details: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="INVALID_DOCUMENT",
            message=message,
            details=details,
        )


class PayloadTooLargeError(AppException):
    """Raised when an uploaded file exceeds configured maximum byte limits."""

    def __init__(
        self,
        message: str = "Uploaded file exceeds maximum allowed size.",
        details: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            code="PAYLOAD_TOO_LARGE",
            message=message,
            details=details,
        )


def _error_json_response(
    *,
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, object]] | None = None,
) -> JSONResponse:
    payload = ErrorResponse(
        error=ErrorDetail(code=code, message=message, details=details)
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump())


def register_exception_handlers(app: FastAPI) -> None:
    """Register consistent JSON error handlers on the FastAPI application."""

    @app.exception_handler(AppException)
    async def handle_app_exception(_: Request, exc: AppException) -> JSONResponse:
        return _error_json_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        formatted_details: list[dict[str, object]] = [
            {
                "field": ".".join(str(part) for part in err.get("loc", ())),
                "message": err.get("msg", "Invalid value"),
                "type": err.get("type", "validation_error"),
            }
            for err in exc.errors()
        ]
        return _error_json_response(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="VALIDATION_ERROR",
            message="Request validation failed.",
            details=formatted_details,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "HTTP error occurred."
        return _error_json_response(
            status_code=exc.status_code,
            code=f"HTTP_{exc.status_code}",
            message=message,
        )


class UnhandledExceptionJSONMiddleware:
    """Catch unexpected non-AppException errors *inside* CORSMiddleware.

    Starlette routes `@app.exception_handler(Exception)` to ServerErrorMiddleware
    outside CORSMiddleware, which strips Access-Control-Allow-Origin headers on 500s.
    """

    def __init__(self, app: object) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: object, send: object) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)  # type: ignore[misc]
            return

        response_started = False

        async def _guarded_send(message: dict) -> None:
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)  # type: ignore[misc]

        try:
            await self.app(scope, receive, _guarded_send)  # type: ignore[misc]
        except Exception as exc:
            if response_started:
                raise
            logger.error(
                "Unhandled application error: error_type=%s path=%s",
                type(exc).__name__,
                scope.get("path", ""),
            )
            response = _error_json_response(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="INTERNAL_SERVER_ERROR",
                message="An unexpected server error occurred. Please try again.",
            )
            await response(scope, receive, send)  # type: ignore[arg-type]
