"""Repository for persistent public.generation_jobs rows under Strategy B RLS."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

import asyncpg

from app.repositories._base import DbActor, scoped_connection
from app.repositories.models import GenerationJobRecord

_JOB_COLUMNS = (
    "id, project_id, status, stage, error_code, error_message, "
    "started_at, updated_at, completed_at"
)

_INSERT_JOB_SQL = f"""
INSERT INTO public.generation_jobs (id, project_id, status, stage)
VALUES ($1, $2, $3, $4)
RETURNING {_JOB_COLUMNS}
""".strip()

_SELECT_JOB_SQL = f"""
SELECT {_JOB_COLUMNS}
FROM public.generation_jobs
WHERE id = $1 AND project_id = $2
""".strip()

_SELECT_ACTIVE_JOB_SQL = f"""
SELECT {_JOB_COLUMNS}
FROM public.generation_jobs
WHERE project_id = $1 AND status IN ('PENDING', 'RUNNING')
ORDER BY updated_at DESC
LIMIT 1
""".strip()

_UPDATE_JOB_STAGE_SQL = f"""
UPDATE public.generation_jobs
SET stage = $3,
    updated_at = now()
WHERE id = $1 AND project_id = $2 AND status IN ('PENDING', 'RUNNING')
RETURNING {_JOB_COLUMNS}
""".strip()

_MARK_JOB_COMPLETED_SQL = f"""
UPDATE public.generation_jobs
SET status = 'COMPLETED',
    stage = 'completed',
    error_code = NULL,
    error_message = NULL,
    completed_at = now(),
    updated_at = now()
WHERE id = $1 AND project_id = $2
RETURNING {_JOB_COLUMNS}
""".strip()

_MARK_JOB_FAILED_SQL = f"""
UPDATE public.generation_jobs
SET status = 'FAILED',
    stage = 'failed',
    error_code = $3,
    error_message = $4,
    completed_at = now(),
    updated_at = now()
WHERE id = $1 AND project_id = $2
RETURNING {_JOB_COLUMNS}
""".strip()


def _row_to_job(row: Mapping[str, Any]) -> GenerationJobRecord:
    return GenerationJobRecord(
        id=row["id"],
        project_id=row["project_id"],
        status=str(row["status"]),
        stage=str(row["stage"]),
        error_code=row["error_code"],
        error_message=row["error_message"],
        started_at=row["started_at"],
        updated_at=row["updated_at"],
        completed_at=row["completed_at"],
    )


class GenerationJobsRepository:
    """Data-access operations for persistent background AI generation jobs."""

    def __init__(self, pool: asyncpg.Pool | None = None) -> None:
        self._pool = pool

    async def create_job(
        self,
        actor: DbActor,
        *,
        job_id: UUID,
        project_id: UUID,
        status: str = "RUNNING",
        stage: str = "analyzing_requirements",
        connection: asyncpg.Connection | None = None,
    ) -> GenerationJobRecord:
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(_INSERT_JOB_SQL, job_id, project_id, status, stage)
        assert row is not None
        return _row_to_job(row)

    async def get_by_id(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        job_id: UUID,
        connection: asyncpg.Connection | None = None,
    ) -> GenerationJobRecord | None:
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(_SELECT_JOB_SQL, job_id, project_id)
        return _row_to_job(row) if row is not None else None

    async def get_active_for_project(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        connection: asyncpg.Connection | None = None,
    ) -> GenerationJobRecord | None:
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(_SELECT_ACTIVE_JOB_SQL, project_id)
        return _row_to_job(row) if row is not None else None

    async def update_stage(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        job_id: UUID,
        stage: str,
        connection: asyncpg.Connection | None = None,
    ) -> GenerationJobRecord | None:
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(_UPDATE_JOB_STAGE_SQL, job_id, project_id, stage)
        return _row_to_job(row) if row is not None else None

    async def mark_completed(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        job_id: UUID,
        connection: asyncpg.Connection | None = None,
    ) -> GenerationJobRecord | None:
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(_MARK_JOB_COMPLETED_SQL, job_id, project_id)
        return _row_to_job(row) if row is not None else None

    async def mark_failed(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        job_id: UUID,
        error_code: str,
        error_message: str,
        connection: asyncpg.Connection | None = None,
    ) -> GenerationJobRecord | None:
        safe_code = (error_code or "INTERNAL_SERVER_ERROR").strip()[:64]
        safe_message = (error_message or "Analysis failed.").strip()[:500]
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                _MARK_JOB_FAILED_SQL, job_id, project_id, safe_code, safe_message
            )
        return _row_to_job(row) if row is not None else None
