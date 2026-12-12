"""Repository for immutable public.project_brief_versions snapshots."""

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
from app.repositories.models import (
    BriefSourceType,
    ProjectBriefVersionRecord,
    VALID_BRIEF_SOURCE_TYPES,
)

_VERSION_COLUMNS = (
    "id, project_id, project_brief_id, analysis_run_id, version_number, "
    "change_source, change_reason, restored_from_version, content_hash, "
    "brief_snapshot, requirements_snapshot, clarifications_snapshot, "
    "deliverables_snapshot, created_at"
)


def _decode_dict_list(value: object) -> list[dict[str, Any]]:
    raw_list = decode_jsonb(value, expected_type=list)
    return [dict(item) for item in raw_list if isinstance(item, dict)]


def _row_to_version(row: Mapping[str, Any]) -> ProjectBriefVersionRecord:
    return ProjectBriefVersionRecord(
        id=row["id"],
        project_id=row["project_id"],
        project_brief_id=row["project_brief_id"],
        analysis_run_id=row["analysis_run_id"],
        version_number=row["version_number"],
        change_source=row["change_source"],
        change_reason=row.get("change_reason"),
        restored_from_version=row.get("restored_from_version"),
        content_hash=row["content_hash"],
        brief_snapshot=decode_jsonb(row["brief_snapshot"], expected_type=dict),
        requirements_snapshot=_decode_dict_list(row["requirements_snapshot"]),
        clarifications_snapshot=_decode_dict_list(row["clarifications_snapshot"]),
        deliverables_snapshot=_decode_dict_list(row["deliverables_snapshot"]),
        created_at=row["created_at"],
    )


class BriefVersionsRepository:
    """Data-access operations for public.project_brief_versions under Strategy B RLS."""

    def __init__(self, pool: asyncpg.Pool | None = None) -> None:
        self._pool = pool

    async def create_snapshot(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        project_brief_id: UUID,
        analysis_run_id: UUID | None,
        version_number: int,
        change_source: BriefSourceType,
        change_reason: str | None,
        restored_from_version: int | None,
        content_hash: str,
        brief_snapshot: dict[str, Any],
        requirements_snapshot: list[dict[str, Any]],
        clarifications_snapshot: list[dict[str, Any]],
        deliverables_snapshot: list[dict[str, Any]],
        connection: asyncpg.Connection | None = None,
    ) -> ProjectBriefVersionRecord:
        """Persist an immutable version snapshot linked to project_briefs."""
        if change_source not in VALID_BRIEF_SOURCE_TYPES:
            raise ValueError(f"Unsupported brief change_source: {change_source!r}")
        clean_reason = (
            change_reason.strip()[:300]
            if isinstance(change_reason, str) and change_reason.strip()
            else None
        )

        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            await lock_project_for_actor(conn, project_id)
            row = await conn.fetchrow(
                f"""
                INSERT INTO public.project_brief_versions (
                    project_id,
                    project_brief_id,
                    analysis_run_id,
                    version_number,
                    change_source,
                    change_reason,
                    restored_from_version,
                    content_hash,
                    brief_snapshot,
                    requirements_snapshot,
                    clarifications_snapshot,
                    deliverables_snapshot
                )
                VALUES (
                    $1, $2, $3, $4, $5, $6, $7, $8,
                    $9::jsonb, $10::jsonb, $11::jsonb, $12::jsonb
                )
                RETURNING {_VERSION_COLUMNS}
                """.strip(),
                project_id,
                project_brief_id,
                analysis_run_id,
                version_number,
                change_source,
                clean_reason,
                restored_from_version,
                content_hash,
                json.dumps(brief_snapshot),
                json.dumps(requirements_snapshot),
                json.dumps(clarifications_snapshot),
                json.dumps(deliverables_snapshot),
            )
        assert row is not None
        return _row_to_version(row)

    async def get_latest_for_project(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectBriefVersionRecord | None:
        """Fetch the newest immutable brief snapshot for a project."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_VERSION_COLUMNS} FROM public.project_brief_versions "
                "WHERE project_id = $1 ORDER BY version_number DESC LIMIT 1",
                project_id,
            )
        return _row_to_version(row) if row is not None else None

    async def get_by_version_number(
        self,
        actor: DbActor,
        project_id: UUID,
        version_number: int,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectBriefVersionRecord | None:
        """Fetch a snapshot by sequential version number scoped to project_id."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_VERSION_COLUMNS} FROM public.project_brief_versions "
                "WHERE project_id = $1 AND version_number = $2",
                project_id,
                version_number,
            )
        return _row_to_version(row) if row is not None else None

    async def get_by_id(
        self,
        actor: DbActor,
        project_id: UUID,
        identifier: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectBriefVersionRecord | None:
        """Fetch a snapshot by snapshot id or project_brief_id scoped to project_id."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_VERSION_COLUMNS} FROM public.project_brief_versions "
                "WHERE project_id = $1 AND (id = $2 OR project_brief_id = $2)",
                project_id,
                identifier,
            )
        return _row_to_version(row) if row is not None else None

    async def get_pair_by_versions(
        self,
        actor: DbActor,
        project_id: UUID,
        from_version: int,
        to_version: int,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> tuple[ProjectBriefVersionRecord | None, ProjectBriefVersionRecord | None]:
        """Fetch two version snapshots in a single query for comparison."""
        target_versions = list({from_version, to_version})
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            rows = await conn.fetch(
                f"SELECT {_VERSION_COLUMNS} FROM public.project_brief_versions "
                "WHERE project_id = $1 AND version_number = ANY($2::int[])",
                project_id,
                target_versions,
            )
        by_version = {row["version_number"]: _row_to_version(row) for row in rows}
        return by_version.get(from_version), by_version.get(to_version)

    async def list_for_project(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        limit: int = 20,
        offset: int = 0,
        connection: asyncpg.Connection | None = None,
    ) -> tuple[list[ProjectBriefVersionRecord], int]:
        """List snapshots newest first with total count without N+1 queries."""
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100.")
        if offset < 0:
            raise ValueError("offset must be >= 0.")

        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            rows = await conn.fetch(
                f"SELECT {_VERSION_COLUMNS}, COUNT(*) OVER() AS total_count "
                "FROM public.project_brief_versions "
                "WHERE project_id = $1 "
                "ORDER BY version_number DESC "
                "LIMIT $2 OFFSET $3",
                project_id,
                limit,
                offset,
            )
            if rows:
                total = int(rows[0]["total_count"])
                return [_row_to_version(row) for row in rows], total

            if offset > 0:
                total = int(
                    await conn.fetchval(
                        "SELECT COUNT(*) FROM public.project_brief_versions WHERE project_id = $1",
                        project_id,
                    )
                    or 0
                )
                return [], total

        return [], 0
