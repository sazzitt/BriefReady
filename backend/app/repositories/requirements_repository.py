"""Repository for public.requirements extracted within an analysis run."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

import asyncpg

from app.repositories._base import DbActor, scoped_connection
from app.repositories.models import RequirementRecord
from app.schemas.requirement import Requirement, RequirementStatus

_REQ_COLUMNS = (
    "id, project_id, analysis_run_id, req_code, title, description, "
    "status, source_text, clarification_needed, display_order, created_at, updated_at"
)


def _row_to_requirement(row: Mapping[str, Any]) -> RequirementRecord:
    return RequirementRecord(
        id=row["id"],
        project_id=row["project_id"],
        analysis_run_id=row["analysis_run_id"],
        req_code=row["req_code"],
        title=row["title"],
        description=row["description"],
        status=RequirementStatus(row["status"]),
        source_text=row["source_text"],
        clarification_needed=row["clarification_needed"],
        display_order=row["display_order"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class RequirementsRepository:
    """Data-access operations for public.requirements under Strategy B RLS."""

    def __init__(self, pool: asyncpg.Pool | None = None) -> None:
        self._pool = pool

    async def create_batch(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        analysis_run_id: UUID,
        requirements: list[Requirement],
        connection: asyncpg.Connection | None = None,
    ) -> list[RequirementRecord]:
        """Insert ordered requirements for an analysis run and return persisted records."""
        if not requirements:
            return []

        records: list[RequirementRecord] = []
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            for idx, item in enumerate(requirements):
                source_text = None if item.status == RequirementStatus.MISSING else item.source_text
                clarification_needed = item.status != RequirementStatus.CONFIRMED
                row = await conn.fetchrow(
                    f"""
                    INSERT INTO public.requirements (
                        project_id,
                        analysis_run_id,
                        req_code,
                        title,
                        description,
                        status,
                        source_text,
                        clarification_needed,
                        display_order
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                    RETURNING {_REQ_COLUMNS}
                    """.strip(),
                    project_id,
                    analysis_run_id,
                    item.id,
                    item.title,
                    item.description,
                    item.status.value,
                    source_text,
                    clarification_needed,
                    idx,
                )
                assert row is not None
                records.append(_row_to_requirement(row))
        return records

    async def list_for_run(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        analysis_run_id: UUID,
        connection: asyncpg.Connection | None = None,
    ) -> list[RequirementRecord]:
        """List all requirements for an analysis run in display_order."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            rows = await conn.fetch(
                f"SELECT {_REQ_COLUMNS} FROM public.requirements "
                "WHERE project_id = $1 AND analysis_run_id = $2 "
                "ORDER BY display_order ASC, created_at ASC",
                project_id,
                analysis_run_id,
            )
        return [_row_to_requirement(row) for row in rows]
