"""Asynchronous tracked generation job orchestration to prevent HTTP request timeouts."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import time
from uuid import UUID, uuid4

import asyncpg
from fastapi import Depends

from app.core.exceptions import AppException, NotFoundError
from app.db.pool import is_db_pool_ready
from app.repositories import DbActor, GenerationJobRecord, GenerationJobsRepository
from app.schemas.persistence import (
    GenerationJobStage,
    GenerationJobStatus,
    GenerationJobStatusResponse,
    ProjectWorkspaceResponse,
)
from app.schemas.requirement import ClientRequest
from app.services.ai_deadline import pipeline_deadline_scope
from app.services.project_service import (
    ProjectPersistenceService,
    get_project_persistence_service,
)

logger = logging.getLogger(__name__)

_JOB_RETENTION_SECONDS = 900.0
_MAX_RETAINED_FINISHED_JOBS = 200
_DEFAULT_MAX_JOB_DURATION_SECONDS = 210.0
_PIPELINE_BUDGET_SECONDS = 180.0
_STALE_PERSISTED_JOB_GRACE_SECONDS = 30.0
_VALID_STAGES: frozenset[str] = frozenset(
    {
        "queued",
        "analyzing_requirements",
        "identifying_artifacts",
        "generating_brief",
        "preparing_results",
        "completed",
        "failed",
    }
)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _actor_key(actor: DbActor) -> str:
    if actor.user_id is not None:
        return f"user:{actor.user_id}"
    return f"claim:{actor.claim_token_hash or ''}"


@dataclass(slots=True)
class _TrackedGenerationJob:
    job_id: UUID
    project_id: UUID
    actor_key: str
    status: GenerationJobStatus = "RUNNING"
    stage: GenerationJobStage = "queued"
    started_at: datetime = field(default_factory=_now_utc)
    updated_at: datetime = field(default_factory=_now_utc)
    finished_monotonic: float | None = None
    workspace: ProjectWorkspaceResponse | None = None
    error_code: str | None = None
    error_message: str | None = None
    task: asyncio.Task[None] | None = None

    def to_response(self) -> GenerationJobStatusResponse:
        return GenerationJobStatusResponse(
            job_id=self.job_id,
            project_id=self.project_id,
            status=self.status,
            stage=self.stage,
            started_at=self.started_at,
            updated_at=self.updated_at,
            workspace=self.workspace if self.status == "COMPLETED" else None,
            error_code=self.error_code if self.status == "FAILED" else None,
            error_message=self.error_message if self.status == "FAILED" else None,
        )


class GenerationJobManager:
    """Tracks in-flight and recently completed analysis jobs per tenant & project."""

    def __init__(
        self,
        *,
        max_job_duration_seconds: float = _DEFAULT_MAX_JOB_DURATION_SECONDS,
        jobs_repo: GenerationJobsRepository | None = None,
    ) -> None:
        self._jobs: dict[UUID, _TrackedGenerationJob] = {}
        self._active_by_project: dict[tuple[str, UUID], UUID] = {}
        self._max_job_duration_seconds = max(0.01, max_job_duration_seconds)
        self._jobs_repo = jobs_repo or GenerationJobsRepository()
        self._persistent_table_missing = False

    def _can_persist_jobs(self) -> bool:
        return is_db_pool_ready() and not self._persistent_table_missing

    def _handle_persistence_error(self, operation: str, exc: Exception) -> None:
        if isinstance(exc, asyncpg.UndefinedTableError):
            if not self._persistent_table_missing:
                self._persistent_table_missing = True
                logger.warning(
                    "public.generation_jobs migration not yet applied; falling back to in-memory tracking: op=%s",
                    operation,
                )
            return
        logger.warning(
            "Generation job persistence failed (continuing safely): op=%s error_type=%s",
            operation,
            type(exc).__name__,
        )

    def _is_persisted_job_stale(self, record: GenerationJobRecord) -> bool:
        if record.status not in {"PENDING", "RUNNING"}:
            return False
        age_seconds = (_now_utc() - record.updated_at).total_seconds()
        return age_seconds > (self._max_job_duration_seconds + _STALE_PERSISTED_JOB_GRACE_SECONDS)

    @staticmethod
    def _record_to_response(
        record: GenerationJobRecord,
        *,
        workspace: ProjectWorkspaceResponse | None = None,
    ) -> GenerationJobStatusResponse:
        status: GenerationJobStatus = (
            record.status
            if record.status in {"PENDING", "RUNNING", "COMPLETED", "FAILED"}
            else "FAILED"
        )  # type: ignore[assignment]
        stage: GenerationJobStage = (
            record.stage if record.stage in _VALID_STAGES else "failed"
        )  # type: ignore[assignment]
        return GenerationJobStatusResponse(
            job_id=record.id,
            project_id=record.project_id,
            status=status,
            stage=stage,
            started_at=record.started_at,
            updated_at=record.updated_at,
            workspace=workspace if status == "COMPLETED" else None,
            error_code=record.error_code if status == "FAILED" else None,
            error_message=record.error_message if status == "FAILED" else None,
        )

    def _prune_finished(self) -> None:
        now_mono = time.monotonic()
        expired = [
            job_id
            for job_id, job in self._jobs.items()
            if job.finished_monotonic is not None
            and (now_mono - job.finished_monotonic) > _JOB_RETENTION_SECONDS
        ]
        for job_id in expired:
            self._jobs.pop(job_id, None)

        finished = [
            (job.finished_monotonic or 0.0, job_id)
            for job_id, job in self._jobs.items()
            if job.finished_monotonic is not None
        ]
        if len(finished) > _MAX_RETAINED_FINISHED_JOBS:
            finished.sort()
            for _, job_id in finished[: len(finished) - _MAX_RETAINED_FINISHED_JOBS]:
                self._jobs.pop(job_id, None)

    async def start_or_reuse_job(
        self,
        *,
        actor: DbActor,
        project_id: UUID,
        payload: ClientRequest | None,
        project_service: ProjectPersistenceService,
    ) -> GenerationJobStatusResponse:
        """Start a new background generation job or return the active in-flight job."""
        self._prune_finished()
        owner_key = _actor_key(actor)
        active_key = (owner_key, project_id)

        # Verify ownership synchronously up front before queuing/reusing a job.
        existing = await project_service._projects_repo.get_by_id(actor, project_id)
        if existing is None:
            raise NotFoundError(message="Project not found.")

        existing_job_id = self._active_by_project.get(active_key)
        if existing_job_id is not None:
            existing_job = self._jobs.get(existing_job_id)
            if existing_job is not None and existing_job.status in {"PENDING", "RUNNING"}:
                logger.info(
                    "Reusing active generation job: project_id=%s job_id=%s stage=%s",
                    project_id,
                    existing_job_id,
                    existing_job.stage,
                )
                return existing_job.to_response()
            self._active_by_project.pop(active_key, None)

        if self._can_persist_jobs():
            try:
                persisted_active = await self._jobs_repo.get_active_for_project(
                    actor, project_id=project_id
                )
                if persisted_active is not None:
                    if not self._is_persisted_job_stale(persisted_active):
                        logger.info(
                            "Reusing persisted active generation job: project_id=%s job_id=%s stage=%s",
                            project_id,
                            persisted_active.id,
                            persisted_active.stage,
                        )
                        return self._record_to_response(persisted_active)
                    await self._jobs_repo.mark_failed(
                        actor,
                        project_id=project_id,
                        job_id=persisted_active.id,
                        error_code="SERVICE_UNAVAILABLE",
                        error_message=(
                            "The previous analysis job was interrupted by a server restart. "
                            "Your project and documents are intact; starting a fresh run."
                        ),
                    )
            except Exception as exc:
                self._handle_persistence_error("get_active_for_project", exc)

        job_id = uuid4()
        job = _TrackedGenerationJob(
            job_id=job_id,
            project_id=project_id,
            actor_key=owner_key,
            status="RUNNING",
            stage="analyzing_requirements",
        )
        self._jobs[job_id] = job
        self._active_by_project[active_key] = job_id

        if self._can_persist_jobs():
            try:
                await self._jobs_repo.create_job(
                    actor,
                    job_id=job_id,
                    project_id=project_id,
                    status="RUNNING",
                    stage="analyzing_requirements",
                )
            except Exception as exc:
                self._handle_persistence_error("create_job", exc)

        async def _persist_stage(stage: str) -> None:
            if not self._can_persist_jobs():
                return
            try:
                await self._jobs_repo.update_stage(
                    actor, project_id=project_id, job_id=job_id, stage=stage
                )
            except Exception as exc:
                self._handle_persistence_error("update_stage", exc)

        async def _persist_completed() -> None:
            if not self._can_persist_jobs():
                return
            try:
                await self._jobs_repo.mark_completed(
                    actor, project_id=project_id, job_id=job_id
                )
            except Exception as exc:
                self._handle_persistence_error("mark_completed", exc)

        async def _persist_failed(error_code: str, error_message: str) -> None:
            if not self._can_persist_jobs():
                return
            try:
                await self._jobs_repo.mark_failed(
                    actor,
                    project_id=project_id,
                    job_id=job_id,
                    error_code=error_code,
                    error_message=error_message,
                )
            except Exception as exc:
                self._handle_persistence_error("mark_failed", exc)

        async def _on_stage(stage: str) -> None:
            if stage in _VALID_STAGES and job.status == "RUNNING":
                job.stage = stage  # type: ignore[assignment]
                job.updated_at = _now_utc()
                await _persist_stage(stage)

        async def _run_job() -> None:
            started_mono = time.monotonic()
            logger.info(
                "Generation job started: project_id=%s job_id=%s stage=%s",
                project_id,
                job_id,
                job.stage,
            )
            effective_budget = min(_PIPELINE_BUDGET_SECONDS, self._max_job_duration_seconds)
            try:
                with pipeline_deadline_scope(effective_budget):
                    workspace = await asyncio.wait_for(
                        project_service.generate_for_existing_project(
                            actor,
                            project_id,
                            payload,
                            stage_callback=_on_stage,
                        ),
                        timeout=self._max_job_duration_seconds,
                    )
                job.workspace = workspace
                job.stage = "completed"
                job.status = "COMPLETED"
                job.updated_at = _now_utc()
                await _persist_completed()
                logger.info(
                    "Generation job completed: project_id=%s job_id=%s duration_ms=%.1f",
                    project_id,
                    job_id,
                    (time.monotonic() - started_mono) * 1000,
                )
            except TimeoutError:
                failed_stage = job.stage
                job.status = "FAILED"
                job.stage = "failed"
                job.error_code = "AI_PROVIDER_TIMEOUT"
                job.error_message = (
                    "Analysis timed out before finishing all stages. "
                    "Your existing project and documents are intact; please retry."
                )
                job.updated_at = _now_utc()
                await _persist_failed(job.error_code, job.error_message)
                logger.warning(
                    "Generation job hit watchdog timeout: project_id=%s job_id=%s failed_stage=%s duration_ms=%.1f",
                    project_id,
                    job_id,
                    failed_stage,
                    (time.monotonic() - started_mono) * 1000,
                )
            except AppException as exc:
                failed_stage = job.stage
                job.status = "FAILED"
                job.stage = "failed"
                job.error_code = exc.code
                job.error_message = exc.message
                job.updated_at = _now_utc()
                await _persist_failed(job.error_code, job.error_message)
                logger.warning(
                    "Generation job failed cleanly: project_id=%s job_id=%s failed_stage=%s code=%s duration_ms=%.1f",
                    project_id,
                    job_id,
                    failed_stage,
                    exc.code,
                    (time.monotonic() - started_mono) * 1000,
                )
            except asyncpg.PostgresError as exc:
                failed_stage = job.stage
                job.status = "FAILED"
                job.stage = "failed"
                job.error_code = "SERVICE_UNAVAILABLE"
                job.error_message = (
                    "Database persistence was temporarily unavailable. "
                    "No incomplete results were saved; please retry."
                )
                job.updated_at = _now_utc()
                await _persist_failed(job.error_code, job.error_message)
                logger.error(
                    "Generation job database failure: project_id=%s job_id=%s failed_stage=%s error_type=%s duration_ms=%.1f",
                    project_id,
                    job_id,
                    failed_stage,
                    type(exc).__name__,
                    (time.monotonic() - started_mono) * 1000,
                )
            except Exception as exc:
                failed_stage = job.stage
                job.status = "FAILED"
                job.stage = "failed"
                job.error_code = "INTERNAL_SERVER_ERROR"
                job.error_message = "Failed to generate project analysis. Please retry."
                job.updated_at = _now_utc()
                await _persist_failed(job.error_code, job.error_message)
                logger.error(
                    "Unexpected generation job failure: project_id=%s job_id=%s failed_stage=%s error_type=%s duration_ms=%.1f",
                    project_id,
                    job_id,
                    failed_stage,
                    type(exc).__name__,
                    (time.monotonic() - started_mono) * 1000,
                )
            finally:
                job.finished_monotonic = time.monotonic()
                if self._active_by_project.get(active_key) == job_id:
                    self._active_by_project.pop(active_key, None)

        job.task = asyncio.create_task(_run_job(), name=f"briefready-gen-{job_id}")
        return job.to_response()

    def get_job_status(
        self,
        *,
        actor: DbActor,
        project_id: UUID,
        job_id: UUID,
    ) -> GenerationJobStatusResponse:
        """Retrieve tracked job status strictly scoped to owning actor & project."""
        self._prune_finished()
        owner_key = _actor_key(actor)
        job = self._jobs.get(job_id)
        if job is None or job.project_id != project_id or job.actor_key != owner_key:
            raise NotFoundError(message="Generation job was not found.")
        return job.to_response()

    async def get_job_status_async(
        self,
        *,
        actor: DbActor,
        project_id: UUID,
        job_id: UUID,
        project_service: ProjectPersistenceService | None = None,
    ) -> GenerationJobStatusResponse:
        """Retrieve in-memory job status fast, falling back to PostgreSQL after restarts."""
        self._prune_finished()
        owner_key = _actor_key(actor)
        job = self._jobs.get(job_id)
        if job is not None:
            if job.project_id != project_id or job.actor_key != owner_key:
                raise NotFoundError(message="Generation job was not found.")
            return job.to_response()

        if self._can_persist_jobs():
            try:
                record = await self._jobs_repo.get_by_id(
                    actor, project_id=project_id, job_id=job_id
                )
            except Exception as exc:
                self._handle_persistence_error("get_by_id", exc)
                record = None

            if record is not None:
                if self._is_persisted_job_stale(record):
                    err_code = "SERVICE_UNAVAILABLE"
                    err_msg = (
                        "The server restarted while running analysis. "
                        "Your project and documents are intact; please retry."
                    )
                    try:
                        updated = await self._jobs_repo.mark_failed(
                            actor,
                            project_id=project_id,
                            job_id=job_id,
                            error_code=err_code,
                            error_message=err_msg,
                        )
                        if updated is not None:
                            record = updated
                    except Exception as exc:
                        self._handle_persistence_error("mark_failed_stale", exc)
                        return GenerationJobStatusResponse(
                            job_id=record.id,
                            project_id=record.project_id,
                            status="FAILED",
                            stage="failed",
                            started_at=record.started_at,
                            updated_at=_now_utc(),
                            workspace=None,
                            error_code=err_code,
                            error_message=err_msg,
                        )
                    return self._record_to_response(record)

                workspace: ProjectWorkspaceResponse | None = None
                if record.status == "COMPLETED" and project_service is not None:
                    workspace = await project_service.get_workspace(actor, project_id)
                return self._record_to_response(record, workspace=workspace)

        raise NotFoundError(message="Generation job was not found.")

    def clear_for_tests(self) -> None:
        """Cancel pending tasks cleanly and clear in-memory registry for unit tests."""
        for job in list(self._jobs.values()):
            if job.task is not None and not job.task.done():
                job.task.cancel()
        self._jobs.clear()
        self._active_by_project.clear()
        self._persistent_table_missing = False


_default_job_manager = GenerationJobManager()


def get_generation_job_manager() -> GenerationJobManager:
    """FastAPI dependency returning the process-wide GenerationJobManager."""
    return _default_job_manager


class GenerationJobService:
    """Coordinates async project generation job startup and status polling."""

    def __init__(
        self,
        *,
        project_service: ProjectPersistenceService,
        job_manager: GenerationJobManager | None = None,
    ) -> None:
        self._project_service = project_service
        self._manager = job_manager or get_generation_job_manager()

    async def start_job(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        payload: ClientRequest | None = None,
    ) -> GenerationJobStatusResponse:
        return await self._manager.start_or_reuse_job(
            actor=actor,
            project_id=project_id,
            payload=payload,
            project_service=self._project_service,
        )

    def get_status(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        job_id: UUID,
    ) -> GenerationJobStatusResponse:
        return self._manager.get_job_status(
            actor=actor,
            project_id=project_id,
            job_id=job_id,
        )

    async def get_status_async(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        job_id: UUID,
    ) -> GenerationJobStatusResponse:
        return await self._manager.get_job_status_async(
            actor=actor,
            project_id=project_id,
            job_id=job_id,
            project_service=self._project_service,
        )


def get_generation_job_service(
    project_service: ProjectPersistenceService = Depends(get_project_persistence_service),
    job_manager: GenerationJobManager = Depends(get_generation_job_manager),
) -> GenerationJobService:
    """FastAPI dependency provider for GenerationJobService."""
    return GenerationJobService(project_service=project_service, job_manager=job_manager)
