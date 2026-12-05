"""Consistent API error response schemas."""

from typing import Any

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """Structured error payload describing an API failure."""

    code: str = Field(..., description="Machine-readable error code.")
    message: str = Field(..., description="Human-readable summary of the error.")
    details: list[dict[str, Any]] | None = Field(
        default=None,
        description="Optional field-level or contextual error details.",
    )


class ErrorResponse(BaseModel):
    """Top-level wrapper for all API error responses."""

    error: ErrorDetail
