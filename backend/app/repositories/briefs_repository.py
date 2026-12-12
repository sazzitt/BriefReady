"""Repository for versioned public.project_briefs rows."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import asyncpg

from app.repositories._base import (
    DbActor,
    decode_str_list,
    lock_project_for_actor,
    scoped_connection,
)
from app.repositories.models import (
    BriefSourceType,
    ProjectBriefRecord,
    VALID_BRIEF_SOURCE_TYPES,
)
from app.schemas.output_models import ProjectBrief

_BRIEF_COLUMNS = (
    "id, project_id, analysis_run_id, version, is_current, source_type, "
    "revision_note, restored_from_version, "
    "title, summary, objectives, scope_in, scope_out, target_users, "
    "constraints, assumptions, created_at, updated_at"
)


def _row_to_brief(row: Mapping[str, Any]) -> ProjectBriefRecord:
    return ProjectBriefRecord(
        id=row["id"],
        project_id=row["project_id"],
        analysis_run_id=row["analysis_run_id"],
        version=row["version"],
        is_current=row["is_current"],
        source_type=row["source_type"],
        revision_note=row.get("revision_note"),
        restored_from_version=row.get("restored_from_version"),
        title=row["title"],
        summary=row["summary"],
        objectives=decode_str_list(row["objectives"]),
        scope_in=decode_str_list(row["scope_in"]),
        scope_out=decode_str_list(row["scope_out"]),
        target_users=decode_str_list(row["target_users"]),
        constraints=decode_str_list(row["constraints"]),
        assumptions=decode_str_list(row["assumptions"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class BriefsRepository:
    """Data-access operations for public.project_briefs under Strategy B RLS."""

    def __init__(self, pool: asyncpg.Pool | None = None) -> None:
        self._pool = pool

    async def create_version(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        brief: ProjectBrief,
        analysis_run_id: UUID | None = None,
        source_type: BriefSourceType = "AI_GENERATED",
        revision_note: str | None = None,
        restored_from_version: int | None = None,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectBriefRecord:
        """Insert a new current ProjectBrief version and rotate prior is_current."""
        if source_type not in VALID_BRIEF_SOURCE_TYPES:
            raise ValueError(f"Unsupported brief source_type: {source_type!r}")
        clean_note = revision_note.strip()[:300] if isinstance(revision_note, str) and revision_note.strip() else None

        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            await lock_project_for_actor(conn, project_id)
            next_version = await conn.fetchval(
                "SELECT COALESCE(MAX(version), 0) + 1 "
                "FROM public.project_briefs WHERE project_id = $1",
                project_id,
            )
            await conn.execute(
                "UPDATE public.project_briefs SET is_current = FALSE "
                "WHERE project_id = $1 AND is_current = TRUE",
                project_id,
            )
            if clean_note is not None or restored_from_version is not None:
                row = await conn.fetchrow(
                    f"""
                    INSERT INTO public.project_briefs (
                        project_id,
                        analysis_run_id,
                        version,
                        is_current,
                        source_type,
                        revision_note,
                        restored_from_version,
                        title,
                        summary,
                        objectives,
                        scope_in,
                        scope_out,
                        target_users,
                        constraints,
                        assumptions
                    )
                    VALUES (
                        $1, $2, $3, TRUE, $4, $5, $6, $7, $8,
                        $9::jsonb, $10::jsonb, $11::jsonb, $12::jsonb, $13::jsonb, $14::jsonb
                    )
                    RETURNING {_BRIEF_COLUMNS}
                    """.strip(),
                    project_id,
                    analysis_run_id,
                    next_version,
                    source_type,
                    clean_note,
                    restored_from_version,
                    brief.title,
                    brief.summary,
                    json.dumps(brief.objectives),
                    json.dumps(brief.scope_in),
                    json.dumps(brief.scope_out),
                    json.dumps(brief.target_users),
                    json.dumps(brief.constraints),
                    json.dumps(brief.assumptions),
                )
            else:
                row = await conn.fetchrow(
                    f"""
                    INSERT INTO public.project_briefs (
                        project_id,
                        analysis_run_id,
                        version,
                        is_current,
                        source_type,
                        title,
                        summary,
                        objectives,
                        scope_in,
                        scope_out,
                        target_users,
                        constraints,
                        assumptions
                    )
                    VALUES (
                        $1, $2, $3, TRUE, $4, $5, $6,
                        $7::jsonb, $8::jsonb, $9::jsonb, $10::jsonb, $11::jsonb, $12::jsonb
                    )
                    RETURNING {_BRIEF_COLUMNS}
                    """.strip(),
                    project_id,
                    analysis_run_id,
                    next_version,
                    source_type,
                    brief.title,
                    brief.summary,
                    json.dumps(brief.objectives),
                    json.dumps(brief.scope_in),
                    json.dumps(brief.scope_out),
                    json.dumps(brief.target_users),
                    json.dumps(brief.constraints),
                    json.dumps(brief.assumptions),
                )
        assert row is not None
        return _row_to_brief(row)

    async def get_current_for_project(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectBriefRecord | None:
        """Fetch the active brief version for a project."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_BRIEF_COLUMNS} FROM public.project_briefs "
                "WHERE project_id = $1 AND is_current = TRUE",
                project_id,
            )
        return _row_to_brief(row) if row is not None else None

    async def get_by_id(
        self,
        actor: DbActor,
        project_id: UUID,
        brief_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectBriefRecord | None:
        """Fetch a specific brief version scoped to project_id."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_BRIEF_COLUMNS} FROM public.project_briefs "
                "WHERE project_id = $1 AND id = $2",
                project_id,
                brief_id,
            )
        return _row_to_brief(row) if row is not None else None

    async def list_versions_for_project(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> list[ProjectBriefRecord]:
        """List all brief versions for a project ordered newest version first."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            rows = await conn.fetch(
                f"SELECT {_BRIEF_COLUMNS} FROM public.project_briefs "
                "WHERE project_id = $1 ORDER BY version DESC",
                project_id,
            )
        return [_row_to_brief(row) for row in rows]

    async def get_by_version(
        self,
        actor: DbActor,
        project_id: UUID,
        version: int,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectBriefRecord | None:
        """Fetch a specific brief version number scoped to project_id."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_BRIEF_COLUMNS} FROM public.project_briefs "
                "WHERE project_id = $1 AND version = $2",
                project_id,
                version,
            )
        return _row_to_brief(row) if row is not None else None
