"""Deliverables checklist generation API route definitions."""

from fastapi import APIRouter, Depends, status

from app.schemas.error import ErrorResponse
from app.schemas.generation import DeliverablesRequest, DeliverablesResponse
from app.services.deliverables_service import (
    DeliverablesService,
    get_deliverables_service,
)

router = APIRouter(tags=["Deliverables"])


@router.post(
    "/deliverables",
    response_model=DeliverablesResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate an actionable deliverables checklist",
    responses={
        422: {
            "model": ErrorResponse,
            "description": "Validation error for malformed or inconsistent request payload.",
        },
        429: {
            "model": ErrorResponse,
            "description": "AI provider rate limit exceeded.",
        },
        502: {
            "model": ErrorResponse,
            "description": "AI provider returned an invalid or ungrounded deliverables response.",
        },
        503: {
            "model": ErrorResponse,
            "description": "AI deliverables generator is not configured or temporarily unavailable.",
        },
        504: {
            "model": ErrorResponse,
            "description": "AI provider request timed out.",
        },
    },
)
async def generate_deliverables(
    payload: DeliverablesRequest,
    service: DeliverablesService = Depends(get_deliverables_service),
) -> DeliverablesResponse:
    """Validate analysis and optional ProjectBrief and generate a deliverables checklist."""
    return await service.generate_deliverables(payload)
