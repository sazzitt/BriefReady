"""Clarification questions generation API route definitions."""

from fastapi import APIRouter, Depends, status

from app.schemas.error import ErrorResponse
from app.schemas.generation import ClarificationsRequest, ClarificationsResponse
from app.services.clarification_service import (
    ClarificationService,
    get_clarification_service,
)

router = APIRouter(tags=["Clarifications"])


@router.post(
    "/clarifications",
    response_model=ClarificationsResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate prioritised clarification questions",
    responses={
        422: {
            "model": ErrorResponse,
            "description": "Validation error for malformed or inconsistent analysis payload.",
        },
        429: {
            "model": ErrorResponse,
            "description": "AI provider rate limit exceeded.",
        },
        502: {
            "model": ErrorResponse,
            "description": "AI provider returned an invalid or unusable clarification response.",
        },
        503: {
            "model": ErrorResponse,
            "description": "AI clarification engine is not configured or temporarily unavailable.",
        },
        504: {
            "model": ErrorResponse,
            "description": "AI provider request timed out.",
        },
    },
)
async def generate_clarifications(
    payload: ClarificationsRequest,
    service: ClarificationService = Depends(get_clarification_service),
) -> ClarificationsResponse:
    """Validate AnalysisResponse input and generate prioritised clarification questions."""
    return await service.generate_clarifications(payload)
