"""Repository for public.projects CRUD and atomic anonymous project claiming."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import asyncpg

from app.db.context import validate_claim_token_hash
from app.repositories._base import DbActor, scoped_connection
from app.repositories.models import (
    ApprovalStatus,
    ProjectRecord,
    ProjectStatus,
    VALID_APPROVAL_STATUSES,
    VALID_PROJECT_STATUSES,
)

_PROJECT_COLUMNS = (
    "id, user_id, claim_expires_at, title, original_text, "
    "project_context, status, approval_status, created_at, updated_at"
)

_UNSET = object()
DEFAULT_ANONYMOUS_CLAIM_TTL_DAYS = 7


def _validate_status(status: str) -> ProjectStatus:
    if status not in VALID_PROJECT_STATUSES:
        raise ValueError(f"Unsupported project status: {status!r}")
    return status  # type: ignore[return-value]


def _validate_approval_status(approval_status: str) -> ApprovalStatus:
    if approval_status not in VALID_APPROVAL_STATUSES:
        raise ValueError(f"Unsupported project approval status: {approval_status!r}")
    return approval_status  # type: ignore[return-value]


def _normalize_required_text(value: str, *, field_name: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string.")
    trimmed = value.strip()
    if not trimmed or len(trimmed) > max_length:
        raise ValueError(f"{field_name} must be between 1 and {max_length} characters.")
    return trimmed


def _normalize_optional_context(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("project_context must be a string or None.")
    trimmed = value.strip()
    if not trimmed:
        return None
    if len(trimmed) > 5000:
        raise ValueError("project_context must be at most 5000 characters.")
    return trimmed


def _row_to_project(row: Mapping[str, Any]) -> ProjectRecord:
    return ProjectRecord(
        id=row["id"],
        user_id=row["user_id"],
        claim_expires_at=row["claim_expires_at"],
        title=row["title"],
        original_text=row["original_text"],
        project_context=row["project_context"],
        status=row["status"],
        approval_status=row.get("approval_status") or "NONE",
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class ProjectsRepository:
    """Data-access operations for public.projects under Strategy B RLS."""

    def __init__(self, pool: asyncpg.Pool | None = None) -> None:
        self._pool = pool

    async def create_authenticated(
        self,
        *,
        user_id: UUID,
        title: str,
        original_text: str,
        project_context: str | None = None,
        status: ProjectStatus = "DRAFT",
        connection: asyncpg.Connection | None = None,
    ) -> ProjectRecord:
        """Create a project owned by an authenticated user."""
        clean_title = _normalize_required_text(title, field_name="title", max_length=200)
        clean_text = _normalize_required_text(
            original_text, field_name="original_text", max_length=20000
        )
        clean_context = _normalize_optional_context(project_context)
        valid_status = _validate_status(status)

        actor = DbActor.authenticated(user_id)
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"""
                INSERT INTO public.projects (user_id, title, original_text, project_context, status)
                VALUES ($1, $2, $3, $4, $5)
                RETURNING {_PROJECT_COLUMNS}
                """.strip(),
                user_id,
                clean_title,
                clean_text,
                clean_context,
                valid_status,
            )
        assert row is not None
        return _row_to_project(row)

    async def create_anonymous(
        self,
        *,
        claim_token_hash: str,
        title: str,
        original_text: str,
        project_context: str | None = None,
        status: ProjectStatus = "DRAFT",
        claim_expires_at: datetime | None = None,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectRecord:
        """Create an anonymous project protected by a SHA-256 claim token hash."""
        valid_hash = validate_claim_token_hash(claim_token_hash)
        clean_title = _normalize_required_text(title, field_name="title", max_length=200)
        clean_text = _normalize_required_text(
            original_text, field_name="original_text", max_length=20000
        )
        clean_context = _normalize_optional_context(project_context)
        valid_status = _validate_status(status)
        expires_at = claim_expires_at or (
            datetime.now(timezone.utc) + timedelta(days=DEFAULT_ANONYMOUS_CLAIM_TTL_DAYS)
        )

        actor = DbActor.anonymous(valid_hash)
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"""
                INSERT INTO public.projects (
                    user_id,
                    claim_token_hash,
                    claim_expires_at,
                    title,
                    original_text,
                    project_context,
                    status
                )
                VALUES (NULL, $1, $2, $3, $4, $5, $6)
                RETURNING {_PROJECT_COLUMNS}
                """.strip(),
                valid_hash,
                expires_at,
                clean_title,
                clean_text,
                clean_context,
                valid_status,
            )
        assert row is not None
        return _row_to_project(row)

    async def list_for_actor(
        self,
        actor: DbActor,
        *,
        status: ProjectStatus | None = None,
        limit: int = 50,
        offset: int = 0,
        connection: asyncpg.Connection | None = None,
    ) -> list[ProjectRecord]:
        """List projects owned by the active authenticated or anonymous actor."""
        if limit < 1 or limit > 200:
            raise ValueError("limit must be between 1 and 200.")
        if offset < 0:
            raise ValueError("offset must be >= 0.")

        params: list[object] = []
        where_clause = ""
        if status is not None:
            valid_status = _validate_status(status)
            params.append(valid_status)
            where_clause = f"WHERE status = ${len(params)}"

        params.extend([limit, offset])
        limit_param = f"${len(params) - 1}"
        offset_param = f"${len(params)}"

        query = f"""
        SELECT {_PROJECT_COLUMNS}
        FROM public.projects
        {where_clause}
        ORDER BY updated_at DESC, created_at DESC
        LIMIT {limit_param} OFFSET {offset_param}
        """.strip()

        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            rows = await conn.fetch(query, *params)
        return [_row_to_project(row) for row in rows]

    async def get_by_id(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectRecord | None:
        """Fetch a single project if owned by the active actor, else None."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_PROJECT_COLUMNS} FROM public.projects WHERE id = $1",
                project_id,
            )
        return _row_to_project(row) if row is not None else None

    async def update_fields(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        title: str | object = _UNSET,
        original_text: str | object = _UNSET,
        project_context: str | None | object = _UNSET,
        status: ProjectStatus | object = _UNSET,
        approval_status: ApprovalStatus | object = _UNSET,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectRecord | None:
        """Update permitted mutable columns on public.projects (respecting column grants)."""
        assignments: list[str] = []
        params: list[object] = []

        if title is not _UNSET:
            clean_title = _normalize_required_text(
                title, field_name="title", max_length=200  # type: ignore[arg-type]
            )
            params.append(clean_title)
            assignments.append(f"title = ${len(params)}")
        if original_text is not _UNSET:
            clean_text = _normalize_required_text(
                original_text,  # type: ignore[arg-type]
                field_name="original_text",
                max_length=20000,
            )
            params.append(clean_text)
            assignments.append(f"original_text = ${len(params)}")
        if project_context is not _UNSET:
            clean_context = _normalize_optional_context(project_context)  # type: ignore[arg-type]
            params.append(clean_context)
            assignments.append(f"project_context = ${len(params)}")
        if status is not _UNSET:
            valid_status = _validate_status(status)  # type: ignore[arg-type]
            params.append(valid_status)
            assignments.append(f"status = ${len(params)}")
        if approval_status is not _UNSET:
            valid_approval = _validate_approval_status(approval_status)  # type: ignore[arg-type]
            params.append(valid_approval)
            assignments.append(f"approval_status = ${len(params)}")

        if not assignments:
            return await self.get_by_id(actor, project_id, connection=connection)

        params.append(project_id)
        id_param = f"${len(params)}"
        query = f"""
        UPDATE public.projects
        SET {", ".join(assignments)}
        WHERE id = {id_param}
        RETURNING {_PROJECT_COLUMNS}
        """.strip()

        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(query, *params)
        return _row_to_project(row) if row is not None else None

    async def delete_by_id(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> bool:
        """Delete a project owned by the active actor; returns True if deleted."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                "DELETE FROM public.projects WHERE id = $1 RETURNING id",
                project_id,
            )
        return row is not None

    async def claim_anonymous_project(
        self,
        *,
        user_id: UUID,
        claim_token_hash: str,
        project_id: UUID,
        connection: asyncpg.Connection | None = None,
    ) -> UUID | None:
        """Atomically claim an unexpired anonymous project via public.claim_anonymous_project."""
        actor = DbActor.claiming(user_id, claim_token_hash)
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            claimed_id = await conn.fetchval(
                "SELECT public.claim_anonymous_project($1)",
                project_id,
            )
        return claimed_id
