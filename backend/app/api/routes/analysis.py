"""Analysis API route definitions."""

from fastapi import APIRouter, Depends, status

from app.schemas.analysis import AnalysisResponse
from app.schemas.error import ErrorResponse
from app.schemas.requirement import ClientRequest
from app.services.analysis_service import AnalysisService, get_analysis_service

router = APIRouter(tags=["Analysis"])


@router.post(
    "/analyze",
    response_model=AnalysisResponse,
    status_code=status.HTTP_200_OK,
    summary="Analyze an unstructured client request",
    responses={
        422: {
            "model": ErrorResponse,
            "description": "Validation error for malformed or empty client request.",
        },
        503: {
            "model": ErrorResponse,
            "description": "AI analysis engine is not configured yet.",
        },
    },
)
async def analyze_client_request(
    payload: ClientRequest,
    service: AnalysisService = Depends(get_analysis_service),
) -> AnalysisResponse:
    """Validate client request payload and delegate to the analysis service."""
    return await service.analyze_client_request(payload)
