"""Authenticated and anonymous claim-scoped project persistence routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response, status

from app.api.dependencies import (
    ActorContext,
    AuthenticatedCaller,
    extract_claim_token_hash,
    get_actor_context,
    get_current_user,
    get_optional_actor_context,
)
from app.repositories import ProjectStatus
from app.schemas.error import ErrorResponse
from app.schemas.persistence import (
    BriefUpdateRequest,
    ClarificationAnswerRequest,
    DeliverableToggleRequest,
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
)
from app.schemas.requirement import ClientRequest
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
