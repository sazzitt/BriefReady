"""Unified end-to-end BriefReady pipeline API route definitions."""

from fastapi import APIRouter, Depends, status

from app.schemas.error import ErrorResponse
from app.schemas.generation import BriefReadyPipelineResponse
from app.schemas.requirement import ClientRequest
from app.services.pipeline_service import PipelineService, get_pipeline_service

router = APIRouter(tags=["Pipeline"])


@router.post(
    "/generate",
    response_model=BriefReadyPipelineResponse,
    status_code=status.HTTP_200_OK,
    summary="Execute the complete BriefReady generation workflow",
    responses={
        422: {
            "model": ErrorResponse,
            "description": "Validation error for malformed or empty client request.",
        },
        429: {
            "model": ErrorResponse,
            "description": "AI provider rate limit exceeded.",
        },
        502: {
            "model": ErrorResponse,
            "description": "AI provider returned invalid, ungrounded, or inconsistent pipeline output.",
        },
        503: {
            "model": ErrorResponse,
            "description": "AI provider is not configured or temporarily unavailable.",
        },
        504: {
            "model": ErrorResponse,
            "description": "AI provider request timed out.",
        },
    },
)
async def generate_full_brief(
    payload: ClientRequest,
    service: PipelineService = Depends(get_pipeline_service),
) -> BriefReadyPipelineResponse:
    """Run requirement analysis, clarifications, ProjectBrief, and deliverables generation."""
    return await service.run_pipeline(payload)
