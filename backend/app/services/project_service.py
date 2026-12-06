"""Application service orchestrating persistent projects and AI pipeline snapshots."""

from __future__ import annotations

from uuid import UUID

from fastapi import Depends

from app.api.dependencies import ActorContext, AuthenticatedCaller
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.db.context import generate_claim_token, hash_claim_token, tenant_transaction
from app.repositories import (
    AnalysisRunsRepository,
    BriefsRepository,
    ClarificationsRepository,
    DbActor,
    DeliverablesRepository,
    ProjectRecord,
    ProjectsRepository,
    ProjectStatus,
    RequirementsRepository,
)
from app.schemas.generation import BriefReadyPipelineResponse, ProjectBriefRequest
from app.schemas.persistence import (
    BriefUpdateRequest,
    ClarificationAnswerRequest,
    PersistedAnalysisRunResponse,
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
from app.services.brief_service import BriefService, get_brief_service
from app.services.pipeline_service import PipelineService, get_pipeline_service


def _derive_project_title(original_text: str, explicit_title: str | None = None) -> str:
    """Derive a clean 1..200-char project title from explicit input or prompt text."""
    if explicit_title and explicit_title.strip():
        return explicit_title.strip()[:200]
    first_line = " ".join(original_text.strip().splitlines()[:1]).strip()
    condensed = " ".join(first_line.split())
    if not condensed:
        return "Untitled Project"
    if len(condensed) <= 80:
        return condensed
    return condensed[:77].rstrip() + "..."


def _resolve_status_for_pipeline(pipeline: BriefReadyPipelineResponse) -> ProjectStatus:
    """Choose project status based on unresolved clarifications vs ready brief."""
    return "IN_CLARIFICATION" if pipeline.clarifications else "BRIEF_READY"


class ProjectPersistenceService:
    """Coordinates BriefReady AI services and Strategy B PostgreSQL repositories."""

    def __init__(
        self,
        *,
        pipeline_service: PipelineService,
        brief_service: BriefService,
        projects_repo: ProjectsRepository | None = None,
        runs_repo: AnalysisRunsRepository | None = None,
        requirements_repo: RequirementsRepository | None = None,
        clarifications_repo: ClarificationsRepository | None = None,
        briefs_repo: BriefsRepository | None = None,
        deliverables_repo: DeliverablesRepository | None = None,
    ) -> None:
        self._pipeline_service = pipeline_service
        self._brief_service = brief_service
        self._projects_repo = projects_repo or ProjectsRepository()
        self._runs_repo = runs_repo or AnalysisRunsRepository()
        self._requirements_repo = requirements_repo or RequirementsRepository()
        self._clarifications_repo = clarifications_repo or ClarificationsRepository()
        self._briefs_repo = briefs_repo or BriefsRepository()
        self._deliverables_repo = deliverables_repo or DeliverablesRepository()

    async def create_project(
        self,
        actor_ctx: ActorContext,
        payload: ProjectCreateRequest,
    ) -> ProjectCreateResponse:
        """Create an authenticated or anonymous draft project."""
        title = _derive_project_title(payload.original_text, payload.title)
        if actor_ctx.is_authenticated and actor_ctx.user is not None:
            record = await self._projects_repo.create_authenticated(
                user_id=actor_ctx.user.id,
                title=title,
                original_text=payload.original_text,
                project_context=payload.project_context,
            )
            return ProjectCreateResponse(
                project=ProjectSummaryResponse.from_record(record),
                claim_token=None,
            )

        issued_token: str | None = None
        if actor_ctx.claim_token_hash is not None:
            claim_hash = actor_ctx.claim_token_hash
        else:
            issued_token = generate_claim_token()
            claim_hash = hash_claim_token(issued_token)

        record = await self._projects_repo.create_anonymous(
            claim_token_hash=claim_hash,
            title=title,
            original_text=payload.original_text,
            project_context=payload.project_context,
        )
        return ProjectCreateResponse(
            project=ProjectSummaryResponse.from_record(record),
            claim_token=issued_token,
        )

    async def list_projects(
        self,
        actor: DbActor,
        *,
        status: ProjectStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> ProjectListResponse:
        """List projects owned by the active authenticated or anonymous actor."""
        records = await self._projects_repo.list_for_actor(
            actor,
            status=status,
            limit=limit,
            offset=offset,
        )
        summaries = [ProjectSummaryResponse.from_record(item) for item in records]
        return ProjectListResponse(projects=summaries, total=len(summaries))

    async def get_workspace(
        self,
        actor: DbActor,
        project_id: UUID,
    ) -> ProjectWorkspaceResponse:
        """Load complete hydrated workspace state for an owned project."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            return await self._load_workspace_on_connection(
                actor, project_id, connection=conn
            )

    async def _load_workspace_on_connection(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection,
    ) -> ProjectWorkspaceResponse:
        project = await self._projects_repo.get_by_id(
            actor, project_id, connection=connection
        )
        if project is None:
            raise NotFoundError(message="Project not found.")

        run = await self._runs_repo.get_current_for_project(
            actor, project_id, connection=connection
        )
        run_response: PersistedAnalysisRunResponse | None = None
        clarifications: list[PersistedClarificationItem] = []

        if run is not None:
            req_records = await self._requirements_repo.list_for_run(
                actor,
                project_id=project_id,
                analysis_run_id=run.id,
                connection=connection,
            )
            run_response = PersistedAnalysisRunResponse.from_records(run, req_records)
            clr_records = await self._clarifications_repo.list_for_run(
                actor,
                project_id=project_id,
                analysis_run_id=run.id,
                connection=connection,
            )
            clarifications = [
                PersistedClarificationItem.from_record(item) for item in clr_records
            ]

        brief_record = await self._briefs_repo.get_current_for_project(
            actor, project_id, connection=connection
        )
        brief_response = (
            PersistedBriefResponse.from_record(brief_record)
            if brief_record is not None
            else None
        )

        deliverable_records = await self._deliverables_repo.list_active_for_project(
            actor, project_id, connection=connection
        )
        deliverables = [
            PersistedDeliverableItem.from_record(item) for item in deliverable_records
        ]

        return ProjectWorkspaceResponse(
            project=ProjectSummaryResponse.from_record(project),
            current_analysis_run=run_response,
            clarifications=clarifications,
            current_brief=brief_response,
            deliverables=deliverables,
        )

    async def _persist_pipeline_snapshot(
        self,
        *,
        actor: DbActor,
        project: ProjectRecord,
        pipeline: BriefReadyPipelineResponse,
        connection,
    ) -> ProjectWorkspaceResponse:
        target_status = _resolve_status_for_pipeline(pipeline)
        next_title = _derive_project_title(project.original_text, pipeline.brief.title)
        updated_project = await self._projects_repo.update_fields(
            actor,
            project.id,
            title=next_title,
            status=target_status,
            connection=connection,
        )
        assert updated_project is not None

        run = await self._runs_repo.create_run(
            actor,
            project_id=project.id,
            model_name=settings.groq_model,
            analysis=pipeline.analysis,
            connection=connection,
        )
        req_records = await self._requirements_repo.create_batch(
            actor,
            project_id=project.id,
            analysis_run_id=run.id,
            requirements=pipeline.analysis.requirements,
            connection=connection,
        )
        req_id_by_code = {req.req_code: req.id for req in req_records}

        clr_records = await self._clarifications_repo.create_batch(
            actor,
            project_id=project.id,
            analysis_run_id=run.id,
            questions=pipeline.clarifications,
            requirement_id_by_code=req_id_by_code,
            connection=connection,
        )
        brief_record = await self._briefs_repo.create_version(
            actor,
            project_id=project.id,
            brief=pipeline.brief,
            analysis_run_id=run.id,
            source_type="AI_GENERATED",
            connection=connection,
        )
        deliverable_records = await self._deliverables_repo.replace_active_deliverables(
            actor,
            project_id=project.id,
            deliverables=pipeline.deliverables,
            project_brief_id=brief_record.id,
            requirement_id_by_code=req_id_by_code,
            connection=connection,
        )

        return ProjectWorkspaceResponse(
            project=ProjectSummaryResponse.from_record(updated_project),
            current_analysis_run=PersistedAnalysisRunResponse.from_records(
                run, req_records
            ),
            clarifications=[
                PersistedClarificationItem.from_record(item) for item in clr_records
            ],
            current_brief=PersistedBriefResponse.from_record(brief_record),
            deliverables=[
                PersistedDeliverableItem.from_record(item)
                for item in deliverable_records
            ],
        )

    async def create_and_generate_project(
        self,
        actor_ctx: ActorContext,
        payload: ClientRequest,
    ) -> ProjectGenerateResponse:
        """Run AI pipeline before TX, then atomically persist project and artifacts."""
        pipeline = await self._pipeline_service.run_pipeline(payload)

        issued_token: str | None = None
        if actor_ctx.is_authenticated and actor_ctx.user is not None:
            actor = DbActor.authenticated(actor_ctx.user.id)
        elif actor_ctx.claim_token_hash is not None:
            actor = DbActor.anonymous(actor_ctx.claim_token_hash)
        else:
            issued_token = generate_claim_token()
            actor = DbActor.anonymous(hash_claim_token(issued_token))

        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            initial_title = _derive_project_title(
                payload.original_text, pipeline.brief.title
            )
            if actor.user_id is not None:
                project = await self._projects_repo.create_authenticated(
                    user_id=actor.user_id,
                    title=initial_title,
                    original_text=payload.original_text,
                    project_context=payload.project_context,
                    connection=conn,
                )
            else:
                assert actor.claim_token_hash is not None
                project = await self._projects_repo.create_anonymous(
                    claim_token_hash=actor.claim_token_hash,
                    title=initial_title,
                    original_text=payload.original_text,
                    project_context=payload.project_context,
                    connection=conn,
                )
            workspace = await self._persist_pipeline_snapshot(
                actor=actor,
                project=project,
                pipeline=pipeline,
                connection=conn,
            )

        return ProjectGenerateResponse(workspace=workspace, claim_token=issued_token)

    async def generate_for_existing_project(
        self,
        actor: DbActor,
        project_id: UUID,
        payload: ClientRequest | None = None,
    ) -> ProjectWorkspaceResponse:
        """Re-run AI pipeline on an owned project and save a new versioned snapshot."""
        existing = await self._projects_repo.get_by_id(actor, project_id)
        if existing is None:
            raise NotFoundError(message="Project not found.")

        effective_request = payload or ClientRequest(
            original_text=existing.original_text,
            project_context=existing.project_context,
        )
        pipeline = await self._pipeline_service.run_pipeline(effective_request)

        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            if payload is not None:
                refreshed_project = await self._projects_repo.update_fields(
                    actor,
                    project_id,
                    original_text=payload.original_text,
                    project_context=payload.project_context,
                    connection=conn,
                )
            else:
                refreshed_project = await self._projects_repo.get_by_id(
                    actor, project_id, connection=conn
                )
            if refreshed_project is None:
                raise NotFoundError(message="Project not found.")

            return await self._persist_pipeline_snapshot(
                actor=actor,
                project=refreshed_project,
                pipeline=pipeline,
                connection=conn,
            )

    async def update_project(
        self,
        actor: DbActor,
        project_id: UUID,
        payload: ProjectUpdateRequest,
    ) -> ProjectSummaryResponse:
        """Update permitted mutable project fields."""
        kwargs: dict[str, object] = {}
        fields = payload.model_fields_set
        if "title" in fields and payload.title is not None:
            kwargs["title"] = payload.title
        if "original_text" in fields and payload.original_text is not None:
            kwargs["original_text"] = payload.original_text
        if "project_context" in fields:
            kwargs["project_context"] = payload.project_context
        if "status" in fields and payload.status is not None:
            kwargs["status"] = payload.status

        updated = await self._projects_repo.update_fields(actor, project_id, **kwargs)
        if updated is None:
            raise NotFoundError(message="Project not found.")
        return ProjectSummaryResponse.from_record(updated)

    async def delete_project(self, actor: DbActor, project_id: UUID) -> None:
        """Delete an owned project cleanly or raise uniform NotFoundError."""
        deleted = await self._projects_repo.delete_by_id(actor, project_id)
        if not deleted:
            raise NotFoundError(message="Project not found.")

    async def claim_project(
        self,
        caller: AuthenticatedCaller,
        claim_token_hash: str | None,
        project_id: UUID,
    ) -> ProjectClaimResponse:
        """Atomically transfer ownership of an unexpired anonymous project."""
        if claim_token_hash is None:
            raise NotFoundError(message="Project not found.")

        dual_actor = DbActor.claiming(caller.user.id, claim_token_hash)
        async with tenant_transaction(
            actor_user_id=dual_actor.user_id,
            claim_token_hash=dual_actor.claim_token_hash,
        ) as conn:
            claimed_id = await self._projects_repo.claim_anonymous_project(
                user_id=caller.user.id,
                claim_token_hash=claim_token_hash,
                project_id=project_id,
                connection=conn,
            )
            if claimed_id is None:
                raise NotFoundError(message="Project not found.")
            project = await self._projects_repo.get_by_id(
                caller.actor, project_id, connection=conn
            )
            if project is None:
                raise NotFoundError(message="Project not found.")

        return ProjectClaimResponse(project=ProjectSummaryResponse.from_record(project))

    async def answer_clarification(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        clarification_id: UUID,
        payload: ClarificationAnswerRequest,
    ) -> PersistedClarificationItem:
        """Record or clear an answer on a persisted clarification question."""
        updated = await self._clarifications_repo.update_answer(
            actor,
            project_id=project_id,
            clarification_id=clarification_id,
            answered=payload.answered,
            answer=payload.answer,
        )
        if updated is None:
            raise NotFoundError(message="Clarification question not found.")
        return PersistedClarificationItem.from_record(updated)

    async def save_edited_brief(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        payload: BriefUpdateRequest,
    ) -> PersistedBriefResponse:
        """Persist user edits as a new current USER_EDITED brief version."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            current_run = await self._runs_repo.get_current_for_project(
                actor, project_id, connection=conn
            )
            created = await self._briefs_repo.create_version(
                actor,
                project_id=project_id,
                brief=payload.brief,
                analysis_run_id=current_run.id if current_run is not None else None,
                source_type="USER_EDITED",
                connection=conn,
            )
            await self._projects_repo.update_fields(
                actor,
                project_id,
                title=created.title[:200],
                connection=conn,
            )
        return PersistedBriefResponse.from_record(created)

    async def regenerate_brief(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
    ) -> PersistedBriefResponse:
        """Regenerate ProjectBrief from current analysis run and answered clarifications."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(
                actor, project_id, connection=conn
            )
            if project is None:
                raise NotFoundError(message="Project not found.")
            run = await self._runs_repo.get_current_for_project(
                actor, project_id, connection=conn
            )
            if run is None:
                raise NotFoundError(message="No analysis run found for this project.")
            req_records = await self._requirements_repo.list_for_run(
                actor,
                project_id=project_id,
                analysis_run_id=run.id,
                connection=conn,
            )
            clarification_records = await self._clarifications_repo.list_for_run(
                actor,
                project_id=project_id,
                analysis_run_id=run.id,
                connection=conn,
            )

        analysis = run.to_schema(req_records)
        clarification_schemas = [item.to_schema() for item in clarification_records]
        new_brief = await self._brief_service.generate_brief(
            ProjectBriefRequest(
                analysis=analysis,
                project_context=project.project_context,
                clarifications=clarification_schemas,
            )
        )

        has_open_clarifications = any(not item.answered for item in clarification_records)
        next_status: ProjectStatus = (
            "IN_CLARIFICATION" if has_open_clarifications else "BRIEF_READY"
        )

        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            created = await self._briefs_repo.create_version(
                actor,
                project_id=project_id,
                brief=new_brief,
                analysis_run_id=run.id,
                source_type="AI_GENERATED",
                connection=conn,
            )
            await self._projects_repo.update_fields(
                actor,
                project_id,
                title=new_brief.title[:200],
                status=next_status,
                connection=conn,
            )
        return PersistedBriefResponse.from_record(created)

    async def toggle_deliverable(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        deliverable_id: UUID,
        completed: bool,
    ) -> PersistedDeliverableItem:
        """Toggle completion status on an active deliverable item."""
        updated = await self._deliverables_repo.set_completed(
            actor,
            project_id=project_id,
            deliverable_id=deliverable_id,
            completed=completed,
        )
        if updated is None:
            raise NotFoundError(message="Deliverable not found.")
        return PersistedDeliverableItem.from_record(updated)


def get_project_persistence_service(
    pipeline_service: PipelineService = Depends(get_pipeline_service),
    brief_service: BriefService = Depends(get_brief_service),
) -> ProjectPersistenceService:
    """FastAPI dependency provider for ProjectPersistenceService."""
    return ProjectPersistenceService(
        pipeline_service=pipeline_service,
        brief_service=brief_service,
    )
