"""Application service orchestrating persistent projects and AI pipeline snapshots."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import inspect
import logging
import re
import time
from uuid import UUID

from fastapi import Depends

from app.api.dependencies import ActorContext, AuthenticatedCaller
from app.core.config import settings
from app.core.exceptions import AppException, NotFoundError
from app.db.context import generate_claim_token, hash_claim_token, tenant_transaction
from app.repositories import (
    AnalysisRunsRepository,
    BriefsRepository,
    BriefSourceType,
    BriefVersionsRepository,
    ClarificationsRepository,
    DbActor,
    DeliverablesRepository,
    DocumentsRepository,
    ProjectBriefRecord,
    ProjectBriefVersionRecord,
    ProjectDocumentRecord,
    ProjectRecord,
    ProjectsRepository,
    ProjectStatus,
    RequirementsRepository,
)
from app.schemas.generation import BriefReadyPipelineResponse, ProjectBriefRequest
from app.schemas.output_models import ProjectBrief
from app.schemas.persistence import (
    BriefRestoreRequest,
    BriefUpdateRequest,
    BriefVersionComparisonResponse,
    BriefVersionDetailResponse,
    BriefVersionListResponse,
    BriefVersionSummaryResponse,
    ClarificationAnswerRequest,
    DocumentSummaryResponse,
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
from app.schemas.requirement import (
    ClientRequest,
    DocumentAnalysisContext,
    DocumentSegmentInput,
)
from app.services.brief_diff_service import (
    apply_clarification_to_brief,
    are_briefs_equivalent,
    compare_brief_versions as build_brief_comparison,
    compute_version_content_hash,
    normalize_brief,
    serialize_clarifications_snapshot,
    serialize_deliverables_snapshot,
    serialize_requirements_snapshot,
)
from app.services.brief_service import BriefService, get_brief_service
from app.services.document_storage import PrivateDocumentStorage
from app.services.pipeline_service import PipelineService, get_pipeline_service

_INT_PATTERN = re.compile(r"^-?\d+$")
logger = logging.getLogger(__name__)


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
        brief_versions_repo: BriefVersionsRepository | None = None,
        documents_repo: DocumentsRepository | None = None,
        document_storage: PrivateDocumentStorage | None = None,
    ) -> None:
        self._pipeline_service = pipeline_service
        self._brief_service = brief_service
        self._projects_repo = projects_repo or ProjectsRepository()
        self._runs_repo = runs_repo or AnalysisRunsRepository()
        self._requirements_repo = requirements_repo or RequirementsRepository()
        self._clarifications_repo = clarifications_repo or ClarificationsRepository()
        self._briefs_repo = briefs_repo or BriefsRepository()
        self._deliverables_repo = deliverables_repo or DeliverablesRepository()
        self._brief_versions_repo = brief_versions_repo or BriefVersionsRepository()
        self._documents_repo = documents_repo
        self._document_storage = document_storage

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
        prefetched_project: ProjectRecord | None = None,
        prefetched_brief: ProjectBriefRecord | None = None,
        has_prefetched_brief: bool = False,
        prefetched_documents: list[ProjectDocumentRecord] | None = None,
    ) -> ProjectWorkspaceResponse:
        project = (
            prefetched_project
            if prefetched_project is not None
            else await self._projects_repo.get_by_id(
                actor, project_id, connection=connection
            )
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

        brief_record = (
            prefetched_brief
            if has_prefetched_brief
            else await self._briefs_repo.get_current_for_project(
                actor, project_id, connection=connection
            )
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
        if prefetched_documents is not None:
            documents = [
                DocumentSummaryResponse.from_record(doc)
                for doc in prefetched_documents
            ]
        elif self._documents_repo is not None:
            documents = [
                DocumentSummaryResponse.from_record(doc)
                for doc in await self._documents_repo.list_for_project(
                    actor, project_id, connection=connection
                )
            ]
        else:
            documents = []

        return ProjectWorkspaceResponse(
            project=ProjectSummaryResponse.from_record(project),
            current_analysis_run=run_response,
            clarifications=clarifications,
            current_brief=brief_response,
            deliverables=deliverables,
            documents=documents,
        )

    @staticmethod
    def _to_document_analysis_contexts(
        records: list[ProjectDocumentRecord],
    ) -> list[DocumentAnalysisContext]:
        contexts: list[DocumentAnalysisContext] = []
        for doc in records:
            if not doc.extracted_text:
                continue
            contexts.append(
                DocumentAnalysisContext(
                    document_id=doc.id,
                    filename=doc.filename,
                    file_format=doc.file_format,
                    page_count=doc.page_count,
                    extracted_text=doc.extracted_text,
                    page_segments=[
                        DocumentSegmentInput(
                            page=seg.page,
                            label=seg.label,
                            text=seg.text,
                        )
                        for seg in doc.page_segments
                    ],
                )
            )
        return contexts

    async def _persist_pipeline_snapshot(
        self,
        *,
        actor: DbActor,
        project: ProjectRecord,
        pipeline: BriefReadyPipelineResponse,
        used_document_ids: list[UUID] | None = None,
        is_initial_brief: bool | None = None,
        skip_documents_query: bool = False,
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

        resolved_model = getattr(self._pipeline_service, "last_used_model", None)
        if not (isinstance(resolved_model, str) and resolved_model.strip()):
            resolver = getattr(self._pipeline_service, "_resolve_active_model_name", None)
            resolved_model = resolver() if callable(resolver) else None
        effective_model_name = (
            resolved_model.strip()
            if isinstance(resolved_model, str) and resolved_model.strip()
            else settings.groq_model
        )
        run = await self._runs_repo.create_run(
            actor,
            project_id=project.id,
            model_name=effective_model_name,
            analysis=pipeline.analysis,
            connection=connection,
        )
        if self._documents_repo is not None and used_document_ids:
            await self._documents_repo.attach_analysis_run(
                actor,
                project.id,
                used_document_ids,
                analysis_run_id=run.id,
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
        if is_initial_brief is None:
            is_initial_brief = (
                await self._briefs_repo.get_current_for_project(
                    actor, project.id, connection=connection
                )
            ) is None
        brief_note = (
            "Initial project brief generated."
            if is_initial_brief
            else "Brief updated from new project analysis."
        )
        brief_record = await self._briefs_repo.create_version(
            actor,
            project_id=project.id,
            brief=pipeline.brief,
            analysis_run_id=run.id,
            source_type="AI_GENERATED",
            revision_note=brief_note,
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
        await self._record_brief_snapshot(
            actor=actor,
            brief_record=brief_record,
            requirements=req_records,
            clarifications=clr_records,
            deliverables=deliverable_records,
            connection=connection,
        )

        documents = (
            []
            if skip_documents_query or self._documents_repo is None
            else [
                DocumentSummaryResponse.from_record(doc)
                for doc in await self._documents_repo.list_for_project(
                    actor, project.id, connection=connection
                )
            ]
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
            documents=documents,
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
                is_initial_brief=True,
                skip_documents_query=True,
                connection=conn,
            )

        return ProjectGenerateResponse(workspace=workspace, claim_token=issued_token)

    async def generate_for_existing_project(
        self,
        actor: DbActor,
        project_id: UUID,
        payload: ClientRequest | None = None,
        *,
        stage_callback: Callable[[str], Awaitable[None] | None] | None = None,
    ) -> ProjectWorkspaceResponse:
        """Re-run AI pipeline on an owned project and save a new versioned snapshot."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            existing = await self._projects_repo.get_by_id(actor, project_id, connection=conn)
            if existing is None:
                raise NotFoundError(message="Project not found.")

            if self._documents_repo is not None:
                if hasattr(self._documents_repo, "list_for_project"):
                    all_docs = list(
                        await self._documents_repo.list_for_project(
                            actor, project_id, connection=conn
                        )
                    )
                    completed_docs = [
                        doc for doc in all_docs if doc.extraction_status == "COMPLETED"
                    ]
                else:
                    completed_docs = list(
                        await self._documents_repo.list_completed_for_project(
                            actor, project_id, connection=conn
                        )
                    )
            else:
                completed_docs = []

        effective_request = payload or ClientRequest(
            original_text=existing.original_text,
            project_context=existing.project_context,
        )
        doc_contexts = self._to_document_analysis_contexts(completed_docs)
        sig = inspect.signature(self._pipeline_service.run_pipeline)
        run_kwargs: dict[str, object] = {}
        if doc_contexts and "document_contexts" in sig.parameters:
            run_kwargs["document_contexts"] = doc_contexts
        if stage_callback is not None and "stage_callback" in sig.parameters:
            run_kwargs["stage_callback"] = stage_callback
        pipeline = await self._pipeline_service.run_pipeline(effective_request, **run_kwargs)

        t_persist = time.perf_counter()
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
                if refreshed_project is None:
                    raise NotFoundError(message="Project not found.")
            else:
                refreshed_project = existing

            workspace = await self._persist_pipeline_snapshot(
                actor=actor,
                project=refreshed_project,
                pipeline=pipeline,
                used_document_ids=[doc.id for doc in completed_docs],
                connection=conn,
            )
        logger.info(
            "Pipeline persistence completed: project_id=%s duration_ms=%.1f",
            project_id,
            (time.perf_counter() - t_persist) * 1000,
        )
        return workspace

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
        """Delete an owned project and associated private stored document files."""
        doc_keys: list[str] = []
        if self._documents_repo is not None:
            docs = await self._documents_repo.list_for_project(actor, project_id)
            doc_keys = [doc.storage_key for doc in docs if doc.storage_key]

        deleted = await self._projects_repo.delete_by_id(actor, project_id)
        if not deleted:
            raise NotFoundError(message="Project not found.")

        if self._document_storage is not None:
            for key in doc_keys:
                await self._document_storage.delete_object(key)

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

    async def _record_brief_snapshot(
        self,
        *,
        actor: DbActor,
        brief_record: ProjectBriefRecord,
        requirements: list,
        clarifications: list,
        deliverables: list,
        connection,
    ) -> ProjectBriefVersionRecord:
        """Persist an immutable version snapshot aligned with a created ProjectBriefRecord."""
        brief_schema = brief_record.to_schema()
        req_snap = serialize_requirements_snapshot(requirements)
        clr_snap = serialize_clarifications_snapshot(clarifications)
        del_snap = serialize_deliverables_snapshot(deliverables)
        content_hash = compute_version_content_hash(
            brief=brief_schema,
            requirements=req_snap,
            clarifications=clr_snap,
            deliverables=del_snap,
        )
        return await self._brief_versions_repo.create_snapshot(
            actor,
            project_id=brief_record.project_id,
            project_brief_id=brief_record.id,
            analysis_run_id=brief_record.analysis_run_id,
            version_number=brief_record.version,
            change_source=brief_record.source_type,
            change_reason=brief_record.revision_note,
            restored_from_version=brief_record.restored_from_version,
            content_hash=content_hash,
            brief_snapshot=normalize_brief(brief_schema).model_dump(),
            requirements_snapshot=req_snap,
            clarifications_snapshot=clr_snap,
            deliverables_snapshot=del_snap,
            connection=connection,
        )

    async def _load_current_context_artifacts(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        analysis_run_id: UUID | None,
        connection,
    ) -> tuple[list, list, list]:
        reqs: list = []
        clrs: list = []
        if analysis_run_id is not None:
            reqs = await self._requirements_repo.list_for_run(
                actor,
                project_id=project_id,
                analysis_run_id=analysis_run_id,
                connection=connection,
            )
            clrs = await self._clarifications_repo.list_for_run(
                actor,
                project_id=project_id,
                analysis_run_id=analysis_run_id,
                connection=connection,
            )
        deliverables = await self._deliverables_repo.list_active_for_project(
            actor, project_id, connection=connection
        )
        return reqs, clrs, deliverables

    async def _reconstruct_fallback_snapshot(
        self,
        actor: DbActor,
        *,
        brief_record: ProjectBriefRecord,
        connection,
    ) -> ProjectBriefVersionRecord:
        """Synthesize a snapshot view when reading legacy briefs without snapshot rows."""
        reqs, clrs, deliverables = await self._load_current_context_artifacts(
            actor,
            project_id=brief_record.project_id,
            analysis_run_id=brief_record.analysis_run_id,
            connection=connection,
        )
        brief_schema = brief_record.to_schema()
        req_snap = serialize_requirements_snapshot(reqs)
        clr_snap = serialize_clarifications_snapshot(clrs)
        del_snap = serialize_deliverables_snapshot(deliverables)
        content_hash = compute_version_content_hash(
            brief=brief_schema,
            requirements=req_snap,
            clarifications=clr_snap,
            deliverables=del_snap,
        )
        return ProjectBriefVersionRecord(
            id=brief_record.id,
            project_id=brief_record.project_id,
            project_brief_id=brief_record.id,
            analysis_run_id=brief_record.analysis_run_id,
            version_number=brief_record.version,
            change_source=brief_record.source_type,
            change_reason=brief_record.revision_note,
            restored_from_version=brief_record.restored_from_version,
            content_hash=content_hash,
            brief_snapshot=normalize_brief(brief_schema).model_dump(),
            requirements_snapshot=req_snap,
            clarifications_snapshot=clr_snap,
            deliverables_snapshot=del_snap,
            created_at=brief_record.created_at,
        )

    @staticmethod
    def _parse_version_identifier(version_ref: str) -> int | UUID:
        trimmed = version_ref.strip()
        if not trimmed:
            raise AppException(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Version identifier cannot be empty.",
            )
        if _INT_PATTERN.fullmatch(trimmed):
            parsed_num = int(trimmed)
            if parsed_num < 1:
                raise AppException(
                    status_code=422,
                    code="VALIDATION_ERROR",
                    message="Version number must be >= 1.",
                )
            return parsed_num
        try:
            return UUID(trimmed)
        except ValueError as exc:
            raise AppException(
                status_code=422,
                code="VALIDATION_ERROR",
                message="Version identifier must be a positive integer version or UUID.",
            ) from exc

    async def answer_clarification(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        clarification_id: UUID,
        payload: ClarificationAnswerRequest,
    ) -> PersistedClarificationItem:
        """Record or clear an answer on a persisted clarification question."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            updated = await self._clarifications_repo.update_answer(
                actor,
                project_id=project_id,
                clarification_id=clarification_id,
                answered=payload.answered,
                answer=payload.answer,
                connection=conn,
            )
            if updated is None:
                raise NotFoundError(message="Clarification question not found.")

            if payload.sync_brief:
                current_brief = await self._briefs_repo.get_current_for_project(
                    actor, project_id, connection=conn
                )
                if current_brief is not None:
                    synced_brief = apply_clarification_to_brief(
                        current_brief.to_schema(), updated
                    )
                    if not are_briefs_equivalent(current_brief.to_schema(), synced_brief):
                        reason = (
                            f"Brief updated from clarification {updated.question_code}."
                            if updated.answered
                            else f"Removed cleared clarification {updated.question_code} from brief."
                        )
                        created = await self._briefs_repo.create_version(
                            actor,
                            project_id=project_id,
                            brief=synced_brief,
                            analysis_run_id=updated.analysis_run_id,
                            source_type="CLARIFICATION_SYNC",
                            revision_note=reason,
                            connection=conn,
                        )
                        reqs, clrs, deliverables = await self._load_current_context_artifacts(
                            actor,
                            project_id=project_id,
                            analysis_run_id=updated.analysis_run_id,
                            connection=conn,
                        )
                        await self._record_brief_snapshot(
                            actor=actor,
                            brief_record=created,
                            requirements=reqs,
                            clarifications=clrs,
                            deliverables=deliverables,
                            connection=conn,
                        )
        return PersistedClarificationItem.from_record(updated)

    async def save_edited_brief(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        payload: BriefUpdateRequest,
    ) -> PersistedBriefResponse:
        """Persist user edits as a new current USER_EDITED brief version when changed."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(
                actor, project_id, connection=conn
            )
            if project is None:
                raise NotFoundError(message="Project not found.")

            current_brief = await self._briefs_repo.get_current_for_project(
                actor, project_id, connection=conn
            )
            if current_brief is not None and are_briefs_equivalent(
                current_brief.to_schema(), payload.brief
            ):
                return PersistedBriefResponse.from_record(current_brief)

            current_run = await self._runs_repo.get_current_for_project(
                actor, project_id, connection=conn
            )
            run_id = current_run.id if current_run is not None else None
            created = await self._briefs_repo.create_version(
                actor,
                project_id=project_id,
                brief=payload.brief,
                analysis_run_id=run_id,
                source_type="USER_EDITED",
                revision_note=payload.revision_note or "Manual brief edits saved.",
                connection=conn,
            )
            reqs, clrs, deliverables = await self._load_current_context_artifacts(
                actor,
                project_id=project_id,
                analysis_run_id=run_id,
                connection=conn,
            )
            await self._record_brief_snapshot(
                actor=actor,
                brief_record=created,
                requirements=reqs,
                clarifications=clrs,
                deliverables=deliverables,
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

        answered_codes = [item.question_code for item in clarification_records if item.answered]
        source_type: BriefSourceType = (
            "CLARIFICATION_SYNC" if answered_codes else "AI_GENERATED"
        )
        revision_note = (
            f"Regenerated brief incorporating clarification answers ({', '.join(answered_codes[:5])})."[:300]
            if answered_codes
            else "Regenerated brief from current analysis."
        )
        has_open_clarifications = any(not item.answered for item in clarification_records)
        next_status: ProjectStatus = (
            "IN_CLARIFICATION" if has_open_clarifications else "BRIEF_READY"
        )

        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            current_brief = await self._briefs_repo.get_current_for_project(
                actor, project_id, connection=conn
            )
            deliverables = await self._deliverables_repo.list_active_for_project(
                actor, project_id, connection=conn
            )
            latest_snapshot = await self._brief_versions_repo.get_latest_for_project(
                actor, project_id, connection=conn
            )
            next_hash = compute_version_content_hash(
                brief=new_brief,
                requirements=serialize_requirements_snapshot(req_records),
                clarifications=serialize_clarifications_snapshot(clarification_records),
                deliverables=serialize_deliverables_snapshot(deliverables),
            )
            if current_brief is not None and are_briefs_equivalent(
                current_brief.to_schema(), new_brief
            ):
                if latest_snapshot is None or latest_snapshot.content_hash == next_hash:
                    if project.status != next_status:
                        await self._projects_repo.update_fields(
                            actor,
                            project_id,
                            status=next_status,
                            connection=conn,
                        )
                    return PersistedBriefResponse.from_record(current_brief)

            created = await self._briefs_repo.create_version(
                actor,
                project_id=project_id,
                brief=new_brief,
                analysis_run_id=run.id,
                source_type=source_type,
                revision_note=revision_note,
                connection=conn,
            )
            await self._record_brief_snapshot(
                actor=actor,
                brief_record=created,
                requirements=req_records,
                clarifications=clarification_records,
                deliverables=deliverables,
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

    async def list_brief_versions(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> BriefVersionListResponse:
        """List immutable brief versions for an owned project, newest first."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(
                actor, project_id, connection=conn
            )
            if project is None:
                raise NotFoundError(message="Project not found.")

            current_brief = await self._briefs_repo.get_current_for_project(
                actor, project_id, connection=conn
            )
            current_version = current_brief.version if current_brief is not None else None
            snapshots, total = await self._brief_versions_repo.list_for_project(
                actor, project_id, limit=limit, offset=offset, connection=conn
            )
            if total == 0:
                legacy_briefs = await self._briefs_repo.list_versions_for_project(
                    actor, project_id, connection=conn
                )
                total = len(legacy_briefs)
                sliced = legacy_briefs[offset : offset + limit]
                snapshots = [
                    await self._reconstruct_fallback_snapshot(
                        actor, brief_record=item, connection=conn
                    )
                    for item in sliced
                ]

        return BriefVersionListResponse(
            project_id=project_id,
            current_version=current_version,
            versions=[
                BriefVersionSummaryResponse.from_records(
                    snap, is_current=(current_version == snap.version_number)
                )
                for snap in snapshots
            ],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_current_brief_version(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
    ) -> BriefVersionDetailResponse:
        """Retrieve the current brief version snapshot for an owned project."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(
                actor, project_id, connection=conn
            )
            if project is None:
                raise NotFoundError(message="Project not found.")

            current_brief = await self._briefs_repo.get_current_for_project(
                actor, project_id, connection=conn
            )
            if current_brief is None:
                raise NotFoundError(message="Project brief not found.")

            snapshot = await self._brief_versions_repo.get_by_version_number(
                actor, project_id, current_brief.version, connection=conn
            )
            if snapshot is None:
                snapshot = await self._reconstruct_fallback_snapshot(
                    actor, brief_record=current_brief, connection=conn
                )

        return BriefVersionDetailResponse.from_records(snapshot, is_current=True)

    async def _resolve_version_snapshot_on_connection(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        parsed_ref: int | UUID,
        connection,
    ) -> ProjectBriefVersionRecord:
        if isinstance(parsed_ref, int):
            snap = await self._brief_versions_repo.get_by_version_number(
                actor, project_id, parsed_ref, connection=connection
            )
            if snap is not None:
                return snap
            brief_rec = await self._briefs_repo.get_by_version(
                actor, project_id, parsed_ref, connection=connection
            )
        else:
            snap = await self._brief_versions_repo.get_by_id(
                actor, project_id, parsed_ref, connection=connection
            )
            if snap is not None:
                return snap
            brief_rec = await self._briefs_repo.get_by_id(
                actor, project_id, parsed_ref, connection=connection
            )

        if brief_rec is None:
            raise NotFoundError(message="Brief version not found.")
        return await self._reconstruct_fallback_snapshot(
            actor, brief_record=brief_rec, connection=connection
        )

    async def get_brief_version(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        version_ref: str,
    ) -> BriefVersionDetailResponse:
        """Retrieve a specific historical or current brief version by number or UUID."""
        parsed_ref = self._parse_version_identifier(version_ref)
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(
                actor, project_id, connection=conn
            )
            if project is None:
                raise NotFoundError(message="Project not found.")

            snapshot = await self._resolve_version_snapshot_on_connection(
                actor, project_id=project_id, parsed_ref=parsed_ref, connection=conn
            )
            current_brief = await self._briefs_repo.get_current_for_project(
                actor, project_id, connection=conn
            )
            is_current = (
                current_brief is not None
                and current_brief.version == snapshot.version_number
            )

        return BriefVersionDetailResponse.from_records(snapshot, is_current=is_current)

    async def compare_brief_versions(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        from_version: int,
        to_version: int,
    ) -> BriefVersionComparisonResponse:
        """Compare two brief versions and return structured field and artifact changes."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(
                actor, project_id, connection=conn
            )
            if project is None:
                raise NotFoundError(message="Project not found.")

            from_snap, to_snap = await self._brief_versions_repo.get_pair_by_versions(
                actor, project_id, from_version, to_version, connection=conn
            )
            if from_snap is None:
                from_snap = await self._resolve_version_snapshot_on_connection(
                    actor, project_id=project_id, parsed_ref=from_version, connection=conn
                )
            if to_snap is None:
                to_snap = await self._resolve_version_snapshot_on_connection(
                    actor, project_id=project_id, parsed_ref=to_version, connection=conn
                )

            current_brief = await self._briefs_repo.get_current_for_project(
                actor, project_id, connection=conn
            )
            current_version = current_brief.version if current_brief is not None else None

        return build_brief_comparison(
            project_id=project_id,
            from_record=from_snap,
            to_record=to_snap,
            current_version=current_version,
        )

    async def restore_brief_version(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        version_ref: str,
        payload: BriefRestoreRequest | None = None,
    ) -> BriefVersionDetailResponse:
        """Restore a historical brief version cleanly as a new immutable version."""
        parsed_ref = self._parse_version_identifier(version_ref)
        custom_note = payload.revision_note if payload is not None else None

        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(
                actor, project_id, connection=conn
            )
            if project is None:
                raise NotFoundError(message="Project not found.")

            target_snap = await self._resolve_version_snapshot_on_connection(
                actor, project_id=project_id, parsed_ref=parsed_ref, connection=conn
            )
            current_brief = await self._briefs_repo.get_current_for_project(
                actor, project_id, connection=conn
            )
            target_brief = target_snap.to_brief_schema()

            if current_brief is not None and are_briefs_equivalent(
                current_brief.to_schema(), target_brief
            ):
                current_snap = await self._resolve_version_snapshot_on_connection(
                    actor,
                    project_id=project_id,
                    parsed_ref=current_brief.version,
                    connection=conn,
                )
                return BriefVersionDetailResponse.from_records(
                    current_snap, is_current=True
                )

            note = custom_note or f"Restored from brief version {target_snap.version_number}."
            created = await self._briefs_repo.create_version(
                actor,
                project_id=project_id,
                brief=target_brief,
                analysis_run_id=target_snap.analysis_run_id,
                source_type="RESTORED",
                revision_note=note,
                restored_from_version=target_snap.version_number,
                connection=conn,
            )
            restored_snap = await self._brief_versions_repo.create_snapshot(
                actor,
                project_id=project_id,
                project_brief_id=created.id,
                analysis_run_id=created.analysis_run_id,
                version_number=created.version,
                change_source="RESTORED",
                change_reason=created.revision_note,
                restored_from_version=target_snap.version_number,
                content_hash=target_snap.content_hash,
                brief_snapshot=target_snap.brief_snapshot,
                requirements_snapshot=target_snap.requirements_snapshot,
                clarifications_snapshot=target_snap.clarifications_snapshot,
                deliverables_snapshot=target_snap.deliverables_snapshot,
                connection=conn,
            )
            await self._projects_repo.update_fields(
                actor,
                project_id,
                title=created.title[:200],
                connection=conn,
            )

        return BriefVersionDetailResponse.from_records(restored_snap, is_current=True)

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
        documents_repo=DocumentsRepository(),
        document_storage=PrivateDocumentStorage(),
    )
