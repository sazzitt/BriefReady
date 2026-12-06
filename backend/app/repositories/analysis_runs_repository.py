"""Repository for public.analysis_runs versioned snapshots."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import asyncpg

from app.repositories._base import (
    DbActor,
    decode_jsonb,
    lock_project_for_actor,
    scoped_connection,
)
from app.repositories.models import AnalysisRunRecord
from app.schemas.analysis import AnalysisResponse

_RUN_COLUMNS = (
    "id, project_id, version, model_name, total_requirements, "
    "confirmed_count, unclear_count, missing_count, response_snapshot, "
    "is_current, created_at, updated_at"
)


def _row_to_run(row: Mapping[str, Any]) -> AnalysisRunRecord:
    return AnalysisRunRecord(
        id=row["id"],
        project_id=row["project_id"],
        version=row["version"],
        model_name=row["model_name"],
        total_requirements=row["total_requirements"],
        confirmed_count=row["confirmed_count"],
        unclear_count=row["unclear_count"],
        missing_count=row["missing_count"],
        response_snapshot=decode_jsonb(
            row["response_snapshot"], expected_type=dict
        ),
        is_current=row["is_current"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class AnalysisRunsRepository:
    """Data-access operations for public.analysis_runs under Strategy B RLS."""

    def __init__(self, pool: asyncpg.Pool | None = None) -> None:
        self._pool = pool

    async def create_run(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        model_name: str,
        analysis: AnalysisResponse,
        connection: asyncpg.Connection | None = None,
    ) -> AnalysisRunRecord:
        """Persist a new current AnalysisResponse run and rotate previous is_current."""
        clean_model = model_name.strip()[:120]
        if not clean_model:
            raise ValueError("model_name must be a non-empty string.")

        snapshot_json = json.dumps(analysis.model_dump(mode="json"))

        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            await lock_project_for_actor(conn, project_id)
            next_version = await conn.fetchval(
                "SELECT COALESCE(MAX(version), 0) + 1 "
                "FROM public.analysis_runs WHERE project_id = $1",
                project_id,
            )
            await conn.execute(
                "UPDATE public.analysis_runs SET is_current = FALSE "
                "WHERE project_id = $1 AND is_current = TRUE",
                project_id,
            )
            row = await conn.fetchrow(
                f"""
                INSERT INTO public.analysis_runs (
                    project_id,
                    version,
                    model_name,
                    total_requirements,
                    confirmed_count,
                    unclear_count,
                    missing_count,
                    response_snapshot,
                    is_current
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, TRUE)
                RETURNING {_RUN_COLUMNS}
                """.strip(),
                project_id,
                next_version,
                clean_model,
                analysis.total_requirements,
                analysis.confirmed_count,
                analysis.unclear_count,
                analysis.missing_count,
                snapshot_json,
            )
        assert row is not None
        return _row_to_run(row)

    async def get_current_for_project(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> AnalysisRunRecord | None:
        """Fetch the active analysis run for a project."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_RUN_COLUMNS} FROM public.analysis_runs "
                "WHERE project_id = $1 AND is_current = TRUE",
                project_id,
            )
        return _row_to_run(row) if row is not None else None

    async def get_by_id(
        self,
        actor: DbActor,
        project_id: UUID,
        analysis_run_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> AnalysisRunRecord | None:
        """Fetch a specific analysis run scoped to project_id."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_RUN_COLUMNS} FROM public.analysis_runs "
                "WHERE project_id = $1 AND id = $2",
                project_id,
                analysis_run_id,
            )
        return _row_to_run(row) if row is not None else None

    async def list_for_project(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> list[AnalysisRunRecord]:
        """List all analysis runs for a project ordered newest version first."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            rows = await conn.fetch(
                f"SELECT {_RUN_COLUMNS} FROM public.analysis_runs "
                "WHERE project_id = $1 ORDER BY version DESC",
                project_id,
            )
        return [_row_to_run(row) for row in rows]
