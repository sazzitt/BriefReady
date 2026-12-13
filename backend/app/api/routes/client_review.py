"""Public token-isolated client review and approval routes (X-Share-Token)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status

from app.api.dependencies import get_share_token_hash
from app.schemas.error import ErrorResponse
from app.schemas.persistence import (
    SharedBriefResponse,
    SharedClarificationAnswerRequest,
    SharedClarificationItem,
    SharedClarificationListResponse,
    SharedClarificationRequestCreateRequest,
    SharedClarificationRequestItem,
    SharedClarificationRequestListResponse,
    SharedCommentCreateRequest,
    SharedCommentItem,
    SharedCommentListResponse,
    SharedReviewApprovalRequest,
    SharedReviewChangesRequest,
    SharedReviewSubmissionResponse,
    SharedReviewWorkspaceResponse,
)
from app.services.client_review_service import (
    ClientReviewService,
    get_client_review_service,
)

router = APIRouter(prefix="/shared-review", tags=["Client Review"])

_SHARED_ERROR_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Missing or malformed X-Share-Token header."},
    403: {"model": ErrorResponse, "description": "Operation disabled on this share link."},
    404: {"model": ErrorResponse, "description": "Share link invalid, expired, revoked, or item missing."},
    422: {"model": ErrorResponse, "description": "Request validation failed."},
    429: {"model": ErrorResponse, "description": "Too many public review requests."},
    503: {"model": ErrorResponse, "description": "Database unavailable."},
}


def _extract_client_ip(request: Request) -> str:
    """Extract normalized client IP for rate limiting without logging tokens."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first_hop = forwarded.split(",", 1)[0].strip()
        if first_hop:
            return first_hop[:128]
    if request.client is not None and request.client.host:
        return request.client.host[:128]
    return "unknown"


@router.get(
    "",
    response_model=SharedReviewWorkspaceResponse,
    summary="Retrieve read-only shared brief workspace, questions, and link reviews",
    responses=_SHARED_ERROR_RESPONSES,
)
async def get_shared_review_workspace(
    request: Request,
    share_token_hash: str = Depends(get_share_token_hash),
    service: ClientReviewService = Depends(get_client_review_service),
) -> SharedReviewWorkspaceResponse:
    """Retrieve sanitized client-facing review context for a valid share token."""
    return await service.get_shared_workspace(
        share_token_hash, client_ip=_extract_client_ip(request)
    )


@router.get(
    "/brief",
    response_model=SharedBriefResponse,
    summary="Retrieve read-only current brief for a valid share token",
    responses=_SHARED_ERROR_RESPONSES,
)
async def get_shared_brief(
    request: Request,
    share_token_hash: str = Depends(get_share_token_hash),
    service: ClientReviewService = Depends(get_client_review_service),
) -> SharedBriefResponse:
    """Return read-only current project brief without private request/owner fields."""
    return await service.get_shared_brief(
        share_token_hash, client_ip=_extract_client_ip(request)
    )


@router.get(
    "/clarifications",
    response_model=SharedClarificationListResponse,
    summary="List clarification questions permitted on the share link",
    responses=_SHARED_ERROR_RESPONSES,
)
async def list_shared_clarifications(
    request: Request,
    share_token_hash: str = Depends(get_share_token_hash),
    service: ClientReviewService = Depends(get_client_review_service),
) -> SharedClarificationListResponse:
    """List clarification questions for the current analysis run when enabled."""
    return await service.list_shared_clarifications(
        share_token_hash, client_ip=_extract_client_ip(request)
    )


@router.patch(
    "/clarifications/{clarification_id}",
    response_model=SharedClarificationItem,
    summary="Submit an answer to a permitted clarification question",
    responses=_SHARED_ERROR_RESPONSES,
)
async def answer_shared_clarification(
    clarification_id: UUID,
    payload: SharedClarificationAnswerRequest,
    request: Request,
    share_token_hash: str = Depends(get_share_token_hash),
    service: ClientReviewService = Depends(get_client_review_service),
) -> SharedClarificationItem:
    """Record a client's answer on one clarification question in the shared run."""
    return await service.answer_shared_clarification(
        share_token_hash,
        clarification_id=clarification_id,
        payload=payload,
        client_ip=_extract_client_ip(request),
    )


@router.post(
    "/approve",
    response_model=SharedReviewSubmissionResponse,
    summary="Approve the shared project brief",
    responses=_SHARED_ERROR_RESPONSES,
)
async def approve_shared_brief(
    payload: SharedReviewApprovalRequest,
    request: Request,
    share_token_hash: str = Depends(get_share_token_hash),
    service: ClientReviewService = Depends(get_client_review_service),
) -> SharedReviewSubmissionResponse:
    """Record an immutable APPROVED review against the current brief version."""
    return await service.submit_review(
        share_token_hash,
        decision="APPROVED",
        reviewer_name=payload.reviewer_name,
        reviewer_email=payload.reviewer_email,
        feedback=payload.feedback,
        client_ip=_extract_client_ip(request),
    )


@router.post(
    "/request-changes",
    response_model=SharedReviewSubmissionResponse,
    summary="Request changes with feedback on the shared project brief",
    responses=_SHARED_ERROR_RESPONSES,
)
async def request_changes_on_shared_brief(
    payload: SharedReviewChangesRequest,
    request: Request,
    share_token_hash: str = Depends(get_share_token_hash),
    service: ClientReviewService = Depends(get_client_review_service),
) -> SharedReviewSubmissionResponse:
    """Record an immutable CHANGES_REQUESTED review with required client feedback."""
    return await service.submit_review(
        share_token_hash,
        decision="CHANGES_REQUESTED",
        reviewer_name=payload.reviewer_name,
        reviewer_email=payload.reviewer_email,
        feedback=payload.feedback,
        client_ip=_extract_client_ip(request),
    )


@router.get(
    "/comments",
    response_model=SharedCommentListResponse,
    summary="List chronological comments scoped to the active share link",
    responses=_SHARED_ERROR_RESPONSES,
)
async def list_shared_comments(
    request: Request,
    share_token_hash: str = Depends(get_share_token_hash),
    service: ClientReviewService = Depends(get_client_review_service),
) -> SharedCommentListResponse:
    """List chronological client/owner conversation messages for the presenting link."""
    return await service.list_shared_comments(
        share_token_hash, client_ip=_extract_client_ip(request)
    )


@router.post(
    "/comments",
    response_model=SharedCommentItem,
    status_code=status.HTTP_201_CREATED,
    summary="Post a comment or reply on the active share link",
    responses=_SHARED_ERROR_RESPONSES,
)
async def create_shared_comment(
    payload: SharedCommentCreateRequest,
    request: Request,
    share_token_hash: str = Depends(get_share_token_hash),
    service: ClientReviewService = Depends(get_client_review_service),
) -> SharedCommentItem:
    """Post a client comment or reply onto the share-link thread."""
    return await service.create_shared_comment(
        share_token_hash,
        payload=payload,
        client_ip=_extract_client_ip(request),
    )


@router.get(
    "/clarification-requests",
    response_model=SharedClarificationRequestListResponse,
    summary="List client-initiated clarification requests for the active share link",
    responses=_SHARED_ERROR_RESPONSES,
)
async def list_shared_clarification_requests(
    request: Request,
    share_token_hash: str = Depends(get_share_token_hash),
    service: ClientReviewService = Depends(get_client_review_service),
) -> SharedClarificationRequestListResponse:
    """List client-initiated clarification questions permitted on this share link."""
    return await service.list_shared_clarification_requests(
        share_token_hash, client_ip=_extract_client_ip(request)
    )


@router.post(
    "/clarification-requests",
    response_model=SharedClarificationRequestItem,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a new client clarification request on the active share link",
    responses=_SHARED_ERROR_RESPONSES,
)
async def create_shared_clarification_request(
    payload: SharedClarificationRequestCreateRequest,
    request: Request,
    share_token_hash: str = Depends(get_share_token_hash),
    service: ClientReviewService = Depends(get_client_review_service),
) -> SharedClarificationRequestItem:
    """Allow the client reviewer to request clarification when permitted on the link."""
    return await service.create_shared_clarification_request(
        share_token_hash,
        payload=payload,
        client_ip=_extract_client_ip(request),
    )
