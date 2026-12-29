"""Authenticated and anonymous claim-scoped project persistence routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Header, Query, Response, UploadFile, status

from app.api.dependencies import (
    ActorContext,
    AuthenticatedCaller,
    extract_claim_token_hash,
    get_actor_context,
    get_current_user,
    get_optional_actor_context,
)
from app.repositories import ClientClarificationStatus, ProjectStatus
from app.schemas.error import ErrorResponse
from app.schemas.persistence import (
    BriefRestoreRequest,
    BriefUpdateRequest,
    BriefVersionComparisonResponse,
    BriefVersionDetailResponse,
    BriefVersionListResponse,
    ClarificationAnswerRequest,
    DeliverableToggleRequest,
    DocumentContentResponse,
    DocumentListResponse,
    DocumentSummaryResponse,
    GenerationJobStatusResponse,
    OwnerClarificationRequestItem,
    OwnerClarificationRequestListResponse,
    OwnerClarificationRequestUpdateRequest,
    OwnerCommentCreateRequest,
    OwnerCommentItem,
    OwnerCommentListResponse,
    OwnerCommentMarkReadRequest,
    OwnerCommentMarkReadResponse,
    OwnerReviewListResponse,
    PersistedBriefResponse,
    PersistedClarificationItem,
    PersistedDeliverableItem,
    ProjectClaimResponse,
    ProjectCreateRequest,
    ProjectCreateResponse,
    ProjectGenerateResponse,
    ProjectListResponse,
    ProjectSummaryResponse,
    ProjectUpdateRequest,
    ProjectWorkspaceResponse,
    ShareLinkCreateRequest,
    ShareLinkCreateResponse,
    ShareLinkListResponse,
    ShareLinkSummaryResponse,
)
from app.schemas.requirement import ClientRequest
from app.services.client_review_service import (
    ClientReviewService,
    get_client_review_service,
)
from app.services.document_service import (
    DocumentIntelligenceService,
    get_document_intelligence_service,
)
from app.services.generation_job_service import (
    GenerationJobService,
    get_generation_job_service,
)
from app.services.project_service import (
    ProjectPersistenceService,
    get_project_persistence_service,
)

router = APIRouter(prefix="/projects", tags=["Projects"])

_COMMON_ERROR_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Missing or invalid authentication."},
    404: {"model": ErrorResponse, "description": "Project or artifact not found."},
    422: {"model": ErrorResponse, "description": "Request validation failed."},
    503: {"model": ErrorResponse, "description": "Database or upstream provider unavailable."},
}


@router.get(
    "",
    response_model=ProjectListResponse,
    status_code=status.HTTP_200_OK,
    summary="List projects belonging to the authenticated user or active claim token",
    responses=_COMMON_ERROR_RESPONSES,
)
async def list_projects(
    project_status: ProjectStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> ProjectListResponse:
    """List projects visible to the current caller under Strategy B RLS."""
    return await service.list_projects(
        actor_ctx.actor,
        status=project_status,
        limit=limit,
        offset=offset,
    )


@router.post(
    "",
    response_model=ProjectCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a persistent draft project (authenticated or anonymous with claim token)",
    responses=_COMMON_ERROR_RESPONSES,
)
async def create_project(
    payload: ProjectCreateRequest,
    actor_ctx: ActorContext = Depends(get_optional_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> ProjectCreateResponse:
    """Create a project owned by the authenticated user or backed by an anonymous claim token."""
    return await service.create_project(actor_ctx, payload)


@router.post(
    "/generate",
    response_model=ProjectGenerateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a project, run the full BriefReady AI pipeline, and persist all artifacts",
    responses={
        **_COMMON_ERROR_RESPONSES,
        429: {"model": ErrorResponse, "description": "AI provider rate limit exceeded."},
        502: {"model": ErrorResponse, "description": "AI provider output validation error."},
        504: {"model": ErrorResponse, "description": "AI provider request timed out."},
    },
)
async def create_and_generate_project(
    payload: ClientRequest,
    actor_ctx: ActorContext = Depends(get_optional_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> ProjectGenerateResponse:
    """Execute the full BriefReady pipeline and persist project + generated artifacts atomically."""
    return await service.create_and_generate_project(actor_ctx, payload)


@router.get(
    "/{project_id}",
    response_model=ProjectWorkspaceResponse,
    status_code=status.HTTP_200_OK,
    summary="Get full project workspace state (analysis, clarifications, brief, deliverables)",
    responses=_COMMON_ERROR_RESPONSES,
)
async def get_project_workspace(
    project_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> ProjectWorkspaceResponse:
    """Retrieve complete hydrated workspace state for an owned project."""
    return await service.get_workspace(actor_ctx.actor, project_id)


@router.patch(
    "/{project_id}",
    response_model=ProjectSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Update allowed metadata or status on an owned project",
    responses=_COMMON_ERROR_RESPONSES,
)
async def update_project(
    project_id: UUID,
    payload: ProjectUpdateRequest,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> ProjectSummaryResponse:
    """Update title, original_text, project_context, or status on an owned project."""
    return await service.update_project(actor_ctx.actor, project_id, payload)


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an owned project and all child artifacts",
    responses=_COMMON_ERROR_RESPONSES,
)
async def delete_project(
    project_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> Response:
    """Delete an owned project (uniform 404 if missing or unauthorized)."""
    await service.delete_project(actor_ctx.actor, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{project_id}/claim",
    response_model=ProjectClaimResponse,
    status_code=status.HTTP_200_OK,
    summary="Claim an unexpired anonymous project into the authenticated user's account",
    responses=_COMMON_ERROR_RESPONSES,
)
async def claim_project(
    project_id: UUID,
    caller: AuthenticatedCaller = Depends(get_current_user),
    x_claim_token: str | None = Header(default=None),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> ProjectClaimResponse:
    """Transfer ownership from an anonymous claim token to the authenticated Supabase user."""
    claim_hash = extract_claim_token_hash(x_claim_token)
    return await service.claim_project(caller, claim_hash, project_id)


@router.post(
    "/{project_id}/generate",
    response_model=ProjectWorkspaceResponse,
    status_code=status.HTTP_200_OK,
    summary="Re-run the BriefReady AI pipeline on an existing project and save a new snapshot",
    responses={
        **_COMMON_ERROR_RESPONSES,
        429: {"model": ErrorResponse, "description": "AI provider rate limit exceeded."},
        502: {"model": ErrorResponse, "description": "AI provider output validation error."},
        504: {"model": ErrorResponse, "description": "AI provider request timed out."},
    },
)
async def generate_for_project(
    project_id: UUID,
    payload: ClientRequest | None = None,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> ProjectWorkspaceResponse:
    """Generate and persist a new analysis run, clarifications, brief, and deliverables."""
    return await service.generate_for_existing_project(
        actor_ctx.actor, project_id, payload
    )


@router.post(
    "/{project_id}/generate-jobs",
    response_model=GenerationJobStatusResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start or reuse a background AI pipeline generation job for an existing project",
    responses=_COMMON_ERROR_RESPONSES,
)
async def start_project_generation_job(
    project_id: UUID,
    payload: ClientRequest | None = None,
    actor_ctx: ActorContext = Depends(get_actor_context),
    job_service: GenerationJobService = Depends(get_generation_job_service),
) -> GenerationJobStatusResponse:
    """Start an isolated background analysis run and return a pollable job handle promptly."""
    return await job_service.start_job(
        actor_ctx.actor, project_id=project_id, payload=payload
    )


@router.get(
    "/{project_id}/generate-jobs/{job_id}",
    response_model=GenerationJobStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Poll background AI generation job status and completed workspace",
    responses=_COMMON_ERROR_RESPONSES,
)
async def get_project_generation_job_status(
    project_id: UUID,
    job_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    job_service: GenerationJobService = Depends(get_generation_job_service),
) -> GenerationJobStatusResponse:
    """Retrieve tracked generation progress or completed workspace for the active caller."""
    return await job_service.get_status_async(
        actor_ctx.actor, project_id=project_id, job_id=job_id
    )


@router.patch(
    "/{project_id}/clarifications/{clarification_id}",
    response_model=PersistedClarificationItem,
    status_code=status.HTTP_200_OK,
    summary="Record or clear an answer for a persisted clarification question",
    responses=_COMMON_ERROR_RESPONSES,
)
async def answer_clarification(
    project_id: UUID,
    clarification_id: UUID,
    payload: ClarificationAnswerRequest,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> PersistedClarificationItem:
    """Save or clear the client answer on a persisted clarification item."""
    return await service.answer_clarification(
        actor_ctx.actor,
        project_id=project_id,
        clarification_id=clarification_id,
        payload=payload,
    )


@router.put(
    "/{project_id}/brief",
    response_model=PersistedBriefResponse,
    status_code=status.HTTP_200_OK,
    summary="Save an edited ProjectBrief as a new version",
    responses=_COMMON_ERROR_RESPONSES,
)
async def save_edited_brief(
    project_id: UUID,
    payload: BriefUpdateRequest,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> PersistedBriefResponse:
    """Save user-edited brief fields as a new current USER_EDITED version."""
    return await service.save_edited_brief(
        actor_ctx.actor,
        project_id=project_id,
        payload=payload,
    )


@router.post(
    "/{project_id}/brief/regenerate",
    response_model=PersistedBriefResponse,
    status_code=status.HTTP_200_OK,
    summary="Regenerate ProjectBrief incorporating answered clarifications",
    responses={
        **_COMMON_ERROR_RESPONSES,
        429: {"model": ErrorResponse, "description": "AI provider rate limit exceeded."},
        502: {"model": ErrorResponse, "description": "AI provider output validation error."},
        504: {"model": ErrorResponse, "description": "AI provider request timed out."},
    },
)
async def regenerate_brief(
    project_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> PersistedBriefResponse:
    """Re-synthesize ProjectBrief using current requirements and clarification answers."""
    return await service.regenerate_brief(actor_ctx.actor, project_id=project_id)


@router.get(
    "/{project_id}/brief/current",
    response_model=BriefVersionDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve the current ProjectBrief version snapshot",
    responses=_COMMON_ERROR_RESPONSES,
)
async def get_current_brief_version(
    project_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> BriefVersionDetailResponse:
    """Return the active brief version and its immutable snapshot artifacts."""
    return await service.get_current_brief_version(
        actor_ctx.actor, project_id=project_id
    )


@router.get(
    "/{project_id}/brief/versions",
    response_model=BriefVersionListResponse,
    status_code=status.HTTP_200_OK,
    summary="List brief version history for a project newest first",
    responses=_COMMON_ERROR_RESPONSES,
)
async def list_brief_versions(
    project_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> BriefVersionListResponse:
    """Return paginated immutable brief versions ordered newest first."""
    return await service.list_brief_versions(
        actor_ctx.actor,
        project_id=project_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{project_id}/brief/compare",
    response_model=BriefVersionComparisonResponse,
    status_code=status.HTTP_200_OK,
    summary="Compare two brief versions and return structured changes",
    responses=_COMMON_ERROR_RESPONSES,
)
async def compare_brief_versions(
    project_id: UUID,
    from_version: int = Query(..., ge=1),
    to_version: int = Query(..., ge=1),
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> BriefVersionComparisonResponse:
    """Compare two brief version snapshots for added, removed, and modified content."""
    return await service.compare_brief_versions(
        actor_ctx.actor,
        project_id=project_id,
        from_version=from_version,
        to_version=to_version,
    )


@router.get(
    "/{project_id}/brief/versions/{version_ref}",
    response_model=BriefVersionDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve a specific historical or current brief version",
    responses=_COMMON_ERROR_RESPONSES,
)
async def get_brief_version(
    project_id: UUID,
    version_ref: str,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> BriefVersionDetailResponse:
    """Retrieve a specific brief version by positive integer version number or UUID."""
    return await service.get_brief_version(
        actor_ctx.actor,
        project_id=project_id,
        version_ref=version_ref,
    )


@router.post(
    "/{project_id}/brief/versions/{version_ref}/restore",
    response_model=BriefVersionDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Restore a historical brief version as a new immutable current version",
    responses=_COMMON_ERROR_RESPONSES,
)
async def restore_brief_version(
    project_id: UUID,
    version_ref: str,
    payload: BriefRestoreRequest | None = None,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> BriefVersionDetailResponse:
    """Restore an older brief version without overwriting or deleting existing versions."""
    return await service.restore_brief_version(
        actor_ctx.actor,
        project_id=project_id,
        version_ref=version_ref,
        payload=payload,
    )


@router.patch(
    "/{project_id}/deliverables/{deliverable_id}",
    response_model=PersistedDeliverableItem,
    status_code=status.HTTP_200_OK,
    summary="Toggle completion status of an active deliverable item",
    responses=_COMMON_ERROR_RESPONSES,
)
async def toggle_deliverable(
    project_id: UUID,
    deliverable_id: UUID,
    payload: DeliverableToggleRequest,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ProjectPersistenceService = Depends(get_project_persistence_service),
) -> PersistedDeliverableItem:
    """Mark a persisted deliverable completed or incomplete."""
    return await service.toggle_deliverable(
        actor_ctx.actor,
        project_id=project_id,
        deliverable_id=deliverable_id,
        completed=payload.completed,
    )


@router.post(
    "/{project_id}/documents",
    response_model=DocumentSummaryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and extract text from a client PDF or DOCX document",
    responses={
        **_COMMON_ERROR_RESPONSES,
        413: {"model": ErrorResponse, "description": "Uploaded file exceeds maximum allowed size."},
        429: {"model": ErrorResponse, "description": "Upload rate limit exceeded."},
    },
)
async def upload_project_document(
    project_id: UUID,
    response: Response,
    file: UploadFile = File(...),
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: DocumentIntelligenceService = Depends(get_document_intelligence_service),
) -> DocumentSummaryResponse:
    """Validate, store privately, and extract text from a PDF or DOCX upload."""
    result = await service.upload_and_extract(
        actor_ctx.actor,
        project_id=project_id,
        upload=file,
    )
    if result.deduplicated:
        response.status_code = status.HTTP_200_OK
    return result


@router.get(
    "/{project_id}/documents",
    response_model=DocumentListResponse,
    status_code=status.HTTP_200_OK,
    summary="List client documents attached to an owned project",
    responses=_COMMON_ERROR_RESPONSES,
)
async def list_project_documents(
    project_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: DocumentIntelligenceService = Depends(get_document_intelligence_service),
) -> DocumentListResponse:
    """List documents attached to a project without exposing private storage keys."""
    return await service.list_documents(actor_ctx.actor, project_id=project_id)


@router.get(
    "/{project_id}/documents/{document_id}",
    response_model=DocumentSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve processing status and metadata for one project document",
    responses=_COMMON_ERROR_RESPONSES,
)
async def get_project_document_status(
    project_id: UUID,
    document_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: DocumentIntelligenceService = Depends(get_document_intelligence_service),
) -> DocumentSummaryResponse:
    """Retrieve extraction status, page counts, and error details for an owned document."""
    return await service.get_document(
        actor_ctx.actor, project_id=project_id, document_id=document_id
    )


@router.get(
    "/{project_id}/documents/{document_id}/content",
    response_model=DocumentContentResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve extracted text, page segments, and attributed requirements for a document",
    responses=_COMMON_ERROR_RESPONSES,
)
async def get_project_document_content(
    project_id: UUID,
    document_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: DocumentIntelligenceService = Depends(get_document_intelligence_service),
) -> DocumentContentResponse:
    """Return authorized extracted text and linked requirements for one project document."""
    return await service.get_document_content(
        actor_ctx.actor, project_id=project_id, document_id=document_id
    )


@router.post(
    "/{project_id}/documents/{document_id}/reprocess",
    response_model=DocumentSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Retry text extraction for an uploaded project document",
    responses={
        **_COMMON_ERROR_RESPONSES,
        429: {"model": ErrorResponse, "description": "Upload/reprocess rate limit exceeded."},
    },
)
async def reprocess_project_document(
    project_id: UUID,
    document_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: DocumentIntelligenceService = Depends(get_document_intelligence_service),
) -> DocumentSummaryResponse:
    """Re-run text extraction from private stored bytes cleanly."""
    return await service.reprocess_document(
        actor_ctx.actor, project_id=project_id, document_id=document_id
    )


@router.delete(
    "/{project_id}/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project document and its private stored file",
    responses=_COMMON_ERROR_RESPONSES,
)
async def delete_project_document(
    project_id: UUID,
    document_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: DocumentIntelligenceService = Depends(get_document_intelligence_service),
) -> Response:
    """Remove document metadata, extracted content, and private binary file."""
    await service.delete_document(
        actor_ctx.actor, project_id=project_id, document_id=document_id
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{project_id}/share-links",
    response_model=ShareLinkCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a time-limited client review share link (returns token once)",
    responses=_COMMON_ERROR_RESPONSES
    | {409: {"model": ErrorResponse, "description": "Brief missing or link cap reached."}},
)
async def create_project_share_link(
    project_id: UUID,
    payload: ShareLinkCreateRequest,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ClientReviewService = Depends(get_client_review_service),
) -> ShareLinkCreateResponse:
    """Create a secure shareable client review link; raw token is returned ONCE."""
    return await service.create_share_link(
        actor_ctx.actor, project_id=project_id, payload=payload
    )


@router.get(
    "/{project_id}/share-links",
    response_model=ShareLinkListResponse,
    summary="List client review share links for a project",
    responses=_COMMON_ERROR_RESPONSES,
)
async def list_project_share_links(
    project_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ClientReviewService = Depends(get_client_review_service),
) -> ShareLinkListResponse:
    """List active, expired, and revoked share links for an owned project."""
    return await service.list_share_links(actor_ctx.actor, project_id=project_id)


@router.get(
    "/{project_id}/share-links/{share_link_id}",
    response_model=ShareLinkSummaryResponse,
    summary="Get status and metadata for one share link",
    responses=_COMMON_ERROR_RESPONSES,
)
async def get_project_share_link(
    project_id: UUID,
    share_link_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ClientReviewService = Depends(get_client_review_service),
) -> ShareLinkSummaryResponse:
    """Retrieve status and metadata for an owned project share link."""
    return await service.get_share_link(
        actor_ctx.actor, project_id=project_id, share_link_id=share_link_id
    )


@router.post(
    "/{project_id}/share-links/{share_link_id}/revoke",
    response_model=ShareLinkSummaryResponse,
    summary="Revoke an active client review share link",
    responses=_COMMON_ERROR_RESPONSES,
)
async def revoke_project_share_link(
    project_id: UUID,
    share_link_id: UUID,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ClientReviewService = Depends(get_client_review_service),
) -> ShareLinkSummaryResponse:
    """Revoke a share link immediately without deleting immutable review history."""
    return await service.revoke_share_link(
        actor_ctx.actor, project_id=project_id, share_link_id=share_link_id
    )


@router.get(
    "/{project_id}/reviews",
    response_model=OwnerReviewListResponse,
    summary="List paginated client review submissions for a project",
    responses=_COMMON_ERROR_RESPONSES,
)
async def list_project_reviews(
    project_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ClientReviewService = Depends(get_client_review_service),
) -> OwnerReviewListResponse:
    """List immutable client approvals and change requests newest first."""
    return await service.list_project_reviews(
        actor_ctx.actor, project_id=project_id, limit=limit, offset=offset
    )


@router.get(
    "/{project_id}/comments",
    response_model=OwnerCommentListResponse,
    summary="List chronological client and owner comments for a project",
    responses=_COMMON_ERROR_RESPONSES,
)
async def list_project_comments(
    project_id: UUID,
    share_link_id: UUID | None = Query(default=None),
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ClientReviewService = Depends(get_client_review_service),
) -> OwnerCommentListResponse:
    """List chronological client/owner conversation messages and unread count."""
    return await service.list_project_comments(
        actor_ctx.actor, project_id=project_id, share_link_id=share_link_id
    )


@router.post(
    "/{project_id}/comments",
    response_model=OwnerCommentItem,
    status_code=status.HTTP_201_CREATED,
    summary="Post a project owner reply or comment to a share-link thread",
    responses=_COMMON_ERROR_RESPONSES
    | {409: {"model": ErrorResponse, "description": "Target share link is expired or revoked."}},
)
async def create_project_comment(
    project_id: UUID,
    payload: OwnerCommentCreateRequest,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ClientReviewService = Depends(get_client_review_service),
) -> OwnerCommentItem:
    """Post an authenticated project owner reply onto a share-link conversation."""
    default_name = actor_ctx.user.full_name if actor_ctx.user is not None else None
    return await service.create_owner_comment(
        actor_ctx.actor,
        project_id=project_id,
        payload=payload,
        default_author_name=default_name,
    )


@router.post(
    "/{project_id}/comments/mark-read",
    response_model=OwnerCommentMarkReadResponse,
    summary="Mark unread client comments as read for a project or share link",
    responses=_COMMON_ERROR_RESPONSES,
)
async def mark_project_comments_read(
    project_id: UUID,
    payload: OwnerCommentMarkReadRequest | None = None,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ClientReviewService = Depends(get_client_review_service),
) -> OwnerCommentMarkReadResponse:
    """Mark unread client comments as seen by the project owner."""
    share_link_id = payload.share_link_id if payload is not None else None
    return await service.mark_project_comments_read(
        actor_ctx.actor, project_id=project_id, share_link_id=share_link_id
    )


@router.get(
    "/{project_id}/clarification-requests",
    response_model=OwnerClarificationRequestListResponse,
    summary="List client-initiated clarification requests for a project",
    responses=_COMMON_ERROR_RESPONSES,
)
async def list_project_clarification_requests(
    project_id: UUID,
    request_status: ClientClarificationStatus | None = Query(
        default=None, alias="status"
    ),
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ClientReviewService = Depends(get_client_review_service),
) -> OwnerClarificationRequestListResponse:
    """List client-initiated clarification questions newest first with status counts."""
    return await service.list_project_clarification_requests(
        actor_ctx.actor, project_id=project_id, status=request_status
    )


@router.patch(
    "/{project_id}/clarification-requests/{request_id}",
    response_model=OwnerClarificationRequestItem,
    summary="Answer, resolve, or reopen a client-initiated clarification request",
    responses=_COMMON_ERROR_RESPONSES,
)
async def update_project_clarification_request(
    project_id: UUID,
    request_id: UUID,
    payload: OwnerClarificationRequestUpdateRequest,
    actor_ctx: ActorContext = Depends(get_actor_context),
    service: ClientReviewService = Depends(get_client_review_service),
) -> OwnerClarificationRequestItem:
    """Record an owner answer or status update on one client clarification request."""
    return await service.update_project_clarification_request(
        actor_ctx.actor,
        project_id=project_id,
        request_id=request_id,
        payload=payload,
    )
