"""Structured ProjectBrief generation API route definitions."""

from fastapi import APIRouter, Depends, status

from app.schemas.error import ErrorResponse
from app.schemas.generation import ProjectBriefRequest
from app.schemas.output_models import ProjectBrief
from app.services.brief_service import BriefService, get_brief_service

router = APIRouter(tags=["Project Brief"])


@router.post(
    "/brief",
    response_model=ProjectBrief,
    status_code=status.HTTP_200_OK,
    summary="Generate a structured ProjectBrief",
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
            "description": "AI provider returned an invalid or ungrounded ProjectBrief.",
        },
        503: {
            "model": ErrorResponse,
            "description": "AI project brief generator is not configured or temporarily unavailable.",
        },
        504: {
            "model": ErrorResponse,
            "description": "AI provider request timed out.",
        },
    },
)
async def generate_project_brief(
    payload: ProjectBriefRequest,
    service: BriefService = Depends(get_brief_service),
) -> ProjectBrief:
    """Validate input analysis/clarifications and generate a structured ProjectBrief."""
    return await service.generate_brief(payload)
