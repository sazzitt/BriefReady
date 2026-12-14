"""Repository for owner share-link management and isolated public client-review RPCs."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg

from app.core.exceptions import ServiceUnavailableError
from app.db.context import share_transaction, validate_share_token_hash
from app.repositories._base import DbActor, decode_jsonb, decode_str_list, scoped_connection
from app.repositories.models import (
    ApprovalStatus,
    BriefSourceType,
    ClientClarificationRequestRecord,
    ClientClarificationStatus,
    ProjectBriefReviewRecord,
    ProjectCommentRecord,
    ProjectShareLinkRecord,
    ReviewDecision,
    SharedBriefRecord,
    SharedClarificationRecord,
    SharedClarificationRequestRecord,
    SharedCommentRecord,
    SharedProjectContextRecord,
    SharedReviewRecord,
)
from app.schemas.output_models import ClarificationPriority

_SHARE_LINK_COLUMNS = (
    "id, project_id, label, allow_clarifications, is_active, "
    "expires_at, revoked_at, created_at, updated_at"
)
_OWNER_REVIEW_COLUMNS = (
    "id, project_id, project_brief_id, share_link_id, brief_version, "
    "decision, reviewer_name, reviewer_email, feedback, created_at"
)
_CLIENT_COLLAB_MIGRATION_MESSAGE = (
    "Client comment threads and clarification requests are temporarily unavailable "
    "while database migration 20261213180000_client_collaboration_enhancements.sql is pending."
)


@asynccontextmanager
async def _collaboration_schema_guard(conn: Any) -> AsyncIterator[None]:
    """Use a savepoint so missing collaboration tables/RPCs map cleanly to HTTP 503."""
    try:
        if hasattr(conn, "transaction"):
            async with conn.transaction():
                yield
        else:
            yield
    except (asyncpg.UndefinedTableError, asyncpg.UndefinedFunctionError) as exc:
        raise ServiceUnavailableError(message=_CLIENT_COLLAB_MIGRATION_MESSAGE) from exc


def _row_to_share_link(row: Mapping[str, Any]) -> ProjectShareLinkRecord:
    return ProjectShareLinkRecord(
        id=row["id"],
        project_id=row["project_id"],
        label=row.get("label"),
        allow_clarifications=bool(row["allow_clarifications"]),
        is_active=bool(row["is_active"]),
        expires_at=row["expires_at"],
        revoked_at=row.get("revoked_at"),
        created_at=row["created_at"],
        updated_at=row.get("updated_at") or row["created_at"],
    )


def _row_to_owner_review(row: Mapping[str, Any]) -> ProjectBriefReviewRecord:
    return ProjectBriefReviewRecord(
        id=row["id"],
        project_id=row["project_id"],
        project_brief_id=row["project_brief_id"],
        share_link_id=row.get("share_link_id"),
        brief_version=int(row["brief_version"]),
        decision=row["decision"],
        reviewer_name=row["reviewer_name"],
        reviewer_email=row.get("reviewer_email"),
        feedback=row.get("feedback"),
        created_at=row["created_at"],
    )


def _parse_pg_uuid(value: Any) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _parse_pg_optional_uuid(value: Any) -> UUID | None:
    if value is None:
        return None
    return _parse_pg_uuid(value)


def _parse_pg_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _parse_pg_optional_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    return _parse_pg_dt(value)


def _row_to_shared_context(row: Mapping[str, Any]) -> SharedProjectContextRecord:
    return SharedProjectContextRecord(
        project_id=_parse_pg_uuid(row["project_id"]),
        title=row["title"],
        approval_status=row["approval_status"],
        allow_clarifications=bool(row["allow_clarifications"]),
        expires_at=_parse_pg_dt(row["expires_at"]),
    )


def _row_to_shared_brief(row: Mapping[str, Any]) -> SharedBriefRecord:
    return SharedBriefRecord(
        id=_parse_pg_uuid(row["id"]),
        version=int(row["version"]),
        source_type=row["source_type"],  # type: ignore[arg-type]
        title=row["title"],
        summary=row["summary"],
        objectives=decode_str_list(row["objectives"]),
        scope_in=decode_str_list(row["scope_in"]),
        scope_out=decode_str_list(row["scope_out"]),
        target_users=decode_str_list(row["target_users"]),
        constraints=decode_str_list(row["constraints"]),
        assumptions=decode_str_list(row["assumptions"]),
        revision_note=row.get("revision_note"),
        restored_from_version=row.get("restored_from_version"),
        created_at=_parse_pg_dt(row["created_at"]),
        updated_at=_parse_pg_optional_dt(row.get("updated_at")) or _parse_pg_dt(row["created_at"]),
    )


def _row_to_shared_clarification(row: Mapping[str, Any]) -> SharedClarificationRecord:
    return SharedClarificationRecord(
        id=_parse_pg_uuid(row["id"]),
        question_code=row["question_code"],
        question=row["question"],
        priority=ClarificationPriority(row["priority"]),
        reason=row["reason"],
        answered=bool(row["answered"]),
        answer=row.get("answer"),
        answered_at=_parse_pg_optional_dt(row.get("answered_at")),
        display_order=int(row["display_order"]),
    )


def _row_to_shared_review(row: Mapping[str, Any]) -> SharedReviewRecord:
    return SharedReviewRecord(
        id=_parse_pg_uuid(row["id"]),
        project_brief_id=_parse_pg_uuid(row["project_brief_id"]),
        brief_version=int(row["brief_version"]),
        decision=row["decision"],
        reviewer_name=row["reviewer_name"],
        feedback=row.get("feedback"),
        created_at=_parse_pg_dt(row["created_at"]),
    )


def _row_to_owner_comment(row: Mapping[str, Any]) -> ProjectCommentRecord:
    return ProjectCommentRecord(
        id=row["id"],
        project_id=row["project_id"],
        share_link_id=row["share_link_id"],
        share_link_label=row.get("share_link_label"),
        parent_comment_id=row.get("parent_comment_id"),
        author_role=row["author_role"],
        author_name=row["author_name"],
        body=row["body"],
        owner_read_at=row.get("owner_read_at"),
        created_at=row["created_at"],
    )


def _row_to_shared_comment(row: Mapping[str, Any]) -> SharedCommentRecord:
    return SharedCommentRecord(
        id=_parse_pg_uuid(row["id"]),
        parent_comment_id=_parse_pg_optional_uuid(row.get("parent_comment_id")),
        author_role=row["author_role"],
        author_name=row["author_name"],
        body=row["body"],
        created_at=_parse_pg_dt(row["created_at"]),
    )


def _row_to_owner_clarification_request(
    row: Mapping[str, Any],
) -> ClientClarificationRequestRecord:
    return ClientClarificationRequestRecord(
        id=row["id"],
        project_id=row["project_id"],
        share_link_id=row["share_link_id"],
        share_link_label=row.get("share_link_label"),
        requester_name=row["requester_name"],
        question=row["question"],
        context_note=row.get("context_note"),
        status=row["status"],
        owner_response=row.get("owner_response"),
        responded_at=row.get("responded_at"),
        resolved_at=row.get("resolved_at"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_shared_clarification_request(
    row: Mapping[str, Any],
) -> SharedClarificationRequestRecord:
    return SharedClarificationRequestRecord(
        id=_parse_pg_uuid(row["id"]),
        requester_name=row["requester_name"],
        question=row["question"],
        context_note=row.get("context_note"),
        status=row["status"],
        owner_response=row.get("owner_response"),
        responded_at=_parse_pg_optional_dt(row.get("responded_at")),
        resolved_at=_parse_pg_optional_dt(row.get("resolved_at")),
        created_at=_parse_pg_dt(row["created_at"]),
        updated_at=_parse_pg_dt(row["updated_at"]),
    )


class ClientReviewRepository:
    """Data access for owner share links/reviews and public SECURITY DEFINER share RPCs."""

    def __init__(self, pool: asyncpg.Pool | None = None) -> None:
        self._pool = pool

    # ------------------------------------------------------------------
    # Authenticated / Claim-Scoped Owner Operations (Strategy B RLS)
    # ------------------------------------------------------------------

    async def count_share_links(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> int:
        """Count existing share links for a project."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            count = await conn.fetchval(
                "SELECT COUNT(*) FROM public.project_share_links WHERE project_id = $1",
                project_id,
            )
        return int(count or 0)

    async def create_share_link(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        token_hash: str,
        label: str | None,
        allow_clarifications: bool,
        expires_at: datetime,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectShareLinkRecord:
        """Persist a hashed share link record under owner RLS (never returns token_hash)."""
        validated_hash = validate_share_token_hash(token_hash)
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"""
                INSERT INTO public.project_share_links (
                    project_id,
                    token_hash,
                    label,
                    allow_clarifications,
                    is_active,
                    expires_at
                )
                VALUES ($1, $2, $3, $4, TRUE, $5)
                RETURNING {_SHARE_LINK_COLUMNS}
                """.strip(),
                project_id,
                validated_hash,
                label,
                allow_clarifications,
                expires_at,
            )
        assert row is not None
        return _row_to_share_link(row)

    async def list_share_links(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> list[ProjectShareLinkRecord]:
        """List all share links belonging to an owned project newest first."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            rows = await conn.fetch(
                f"SELECT {_SHARE_LINK_COLUMNS} FROM public.project_share_links "
                "WHERE project_id = $1 "
                "ORDER BY created_at DESC, id DESC",
                project_id,
            )
        return [_row_to_share_link(row) for row in rows]

    async def get_share_link(
        self,
        actor: DbActor,
        project_id: UUID,
        share_link_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectShareLinkRecord | None:
        """Fetch one share link owned by the active project actor."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_SHARE_LINK_COLUMNS} FROM public.project_share_links "
                "WHERE project_id = $1 AND id = $2",
                project_id,
                share_link_id,
            )
        return _row_to_share_link(row) if row is not None else None

    async def revoke_share_link(
        self,
        actor: DbActor,
        project_id: UUID,
        share_link_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectShareLinkRecord | None:
        """Revoke an owned share link cleanly without altering review history."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"""
                UPDATE public.project_share_links
                SET is_active = FALSE,
                    revoked_at = COALESCE(revoked_at, now())
                WHERE project_id = $1 AND id = $2
                RETURNING {_SHARE_LINK_COLUMNS}
                """.strip(),
                project_id,
                share_link_id,
            )
        return _row_to_share_link(row) if row is not None else None

    async def list_reviews_for_owner(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        limit: int = 20,
        offset: int = 0,
        connection: asyncpg.Connection | None = None,
    ) -> tuple[list[ProjectBriefReviewRecord], int]:
        """List immutable client review submissions for an owned project newest first."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            total = await conn.fetchval(
                "SELECT COUNT(*) FROM public.project_brief_reviews WHERE project_id = $1",
                project_id,
            )
            rows = await conn.fetch(
                f"SELECT {_OWNER_REVIEW_COLUMNS} FROM public.project_brief_reviews "
                "WHERE project_id = $1 "
                "ORDER BY created_at DESC, id DESC "
                "LIMIT $2 OFFSET $3",
                project_id,
                limit,
                offset,
            )
        return [_row_to_owner_review(row) for row in rows], int(total or 0)

    # ------------------------------------------------------------------
    # Public Share-Token Operations (Isolated SECURITY DEFINER RPCs)
    # ------------------------------------------------------------------

    async def get_shared_context(
        self,
        share_token_hash: str,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> SharedProjectContextRecord | None:
        """Invoke public.get_shared_project_context() under app.share_token_hash."""
        if connection is not None:
            row = await connection.fetchrow(
                "SELECT project_id, title, approval_status, allow_clarifications, expires_at "
                "FROM public.get_shared_project_context()"
            )
        else:
            async with share_transaction(share_token_hash, pool=self._pool) as conn:
                row = await conn.fetchrow(
                    "SELECT project_id, title, approval_status, allow_clarifications, expires_at "
                    "FROM public.get_shared_project_context()"
                )
        return _row_to_shared_context(row) if row is not None else None

    async def get_shared_current_brief(
        self,
        share_token_hash: str,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> SharedBriefRecord | None:
        """Invoke public.get_shared_current_brief() under app.share_token_hash."""
        query = (
            "SELECT id, version, source_type, title, summary, objectives, scope_in, "
            "scope_out, target_users, constraints, assumptions, revision_note, "
            "restored_from_version, created_at, updated_at "
            "FROM public.get_shared_current_brief()"
        )
        if connection is not None:
            row = await connection.fetchrow(query)
        else:
            async with share_transaction(share_token_hash, pool=self._pool) as conn:
                row = await conn.fetchrow(query)
        return _row_to_shared_brief(row) if row is not None else None

    async def list_shared_clarifications(
        self,
        share_token_hash: str,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> list[SharedClarificationRecord]:
        """Invoke public.list_shared_clarifications() under app.share_token_hash."""
        query = (
            "SELECT id, question_code, question, priority, reason, answered, answer, "
            "answered_at, display_order FROM public.list_shared_clarifications()"
        )
        if connection is not None:
            rows = await connection.fetch(query)
        else:
            async with share_transaction(share_token_hash, pool=self._pool) as conn:
                rows = await conn.fetch(query)
        return [_row_to_shared_clarification(row) for row in rows]

    async def list_shared_reviews(
        self,
        share_token_hash: str,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> list[SharedReviewRecord]:
        """Invoke public.list_shared_brief_reviews() (scoped to this share link, no email)."""
        query = (
            "SELECT id, project_brief_id, brief_version, decision, reviewer_name, "
            "feedback, created_at FROM public.list_shared_brief_reviews()"
        )
        if connection is not None:
            rows = await connection.fetch(query)
        else:
            async with share_transaction(share_token_hash, pool=self._pool) as conn:
                rows = await conn.fetch(query)
        return [_row_to_shared_review(row) for row in rows]

    async def answer_shared_clarification(
        self,
        share_token_hash: str,
        *,
        clarification_id: UUID,
        answered: bool,
        answer: str | None,
        connection: asyncpg.Connection | None = None,
    ) -> SharedClarificationRecord | None:
        """Invoke public.answer_shared_clarification() strictly for active project & run."""
        query = (
            "SELECT id, question_code, question, priority, reason, answered, answer, "
            "answered_at, display_order "
            "FROM public.answer_shared_clarification($1, $2, $3)"
        )
        if connection is not None:
            row = await connection.fetchrow(query, clarification_id, answered, answer)
        else:
            async with share_transaction(share_token_hash, pool=self._pool) as conn:
                row = await conn.fetchrow(query, clarification_id, answered, answer)
        return _row_to_shared_clarification(row) if row is not None else None

    async def submit_shared_review(
        self,
        share_token_hash: str,
        *,
        decision: ReviewDecision,
        reviewer_name: str,
        reviewer_email: str | None,
        feedback: str | None,
        connection: asyncpg.Connection | None = None,
    ) -> SharedReviewRecord | None:
        """Invoke public.submit_shared_brief_review() under serialized row locks."""
        query = (
            "SELECT id, project_brief_id, brief_version, decision, reviewer_name, "
            "feedback, created_at "
            "FROM public.submit_shared_brief_review($1, $2, $3, $4)"
        )
        if connection is not None:
            row = await connection.fetchrow(
                query, decision, reviewer_name, reviewer_email, feedback
            )
        else:
            async with share_transaction(share_token_hash, pool=self._pool) as conn:
                row = await conn.fetchrow(
                    query, decision, reviewer_name, reviewer_email, feedback
                )
        return _row_to_shared_review(row) if row is not None else None

    # ------------------------------------------------------------------
    # Owner Comment Thread & Client Clarification Request Operations
    # ------------------------------------------------------------------

    async def list_comments_for_owner(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        share_link_id: UUID | None = None,
        connection: asyncpg.Connection | None = None,
    ) -> tuple[list[ProjectCommentRecord], int]:
        """List chronological comments for an owned project plus unread client count."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            async with _collaboration_schema_guard(conn):
                if share_link_id is None:
                    rows = await conn.fetch(
                        """
                        SELECT
                            c.id,
                            c.project_id,
                            c.share_link_id,
                            sl.label AS share_link_label,
                            c.parent_comment_id,
                            c.author_role,
                            c.author_name,
                            c.body,
                            c.owner_read_at,
                            c.created_at
                        FROM public.project_comments AS c
                        JOIN public.project_share_links AS sl
                          ON sl.project_id = c.project_id
                         AND sl.id = c.share_link_id
                        WHERE c.project_id = $1
                        ORDER BY c.created_at ASC, c.id ASC
                        """.strip(),
                        project_id,
                    )
                else:
                    rows = await conn.fetch(
                        """
                        SELECT
                            c.id,
                            c.project_id,
                            c.share_link_id,
                            sl.label AS share_link_label,
                            c.parent_comment_id,
                            c.author_role,
                            c.author_name,
                            c.body,
                            c.owner_read_at,
                            c.created_at
                        FROM public.project_comments AS c
                        JOIN public.project_share_links AS sl
                          ON sl.project_id = c.project_id
                         AND sl.id = c.share_link_id
                        WHERE c.project_id = $1
                          AND c.share_link_id = $2
                        ORDER BY c.created_at ASC, c.id ASC
                        """.strip(),
                        project_id,
                        share_link_id,
                    )
                unread_count = await conn.fetchval(
                    """
                    SELECT COUNT(*)
                    FROM public.project_comments
                    WHERE project_id = $1
                      AND author_role = 'CLIENT'
                      AND owner_read_at IS NULL
                    """.strip(),
                    project_id,
                )
        return [_row_to_owner_comment(row) for row in rows], int(unread_count or 0)

    async def get_comment_for_owner(
        self,
        actor: DbActor,
        project_id: UUID,
        comment_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectCommentRecord | None:
        """Fetch one comment owned by the active project actor."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            async with _collaboration_schema_guard(conn):
                row = await conn.fetchrow(
                    """
                    SELECT
                        c.id,
                        c.project_id,
                        c.share_link_id,
                        sl.label AS share_link_label,
                        c.parent_comment_id,
                        c.author_role,
                        c.author_name,
                        c.body,
                        c.owner_read_at,
                        c.created_at
                    FROM public.project_comments AS c
                    JOIN public.project_share_links AS sl
                      ON sl.project_id = c.project_id
                     AND sl.id = c.share_link_id
                    WHERE c.project_id = $1
                      AND c.id = $2
                    """.strip(),
                    project_id,
                    comment_id,
                )
        return _row_to_owner_comment(row) if row is not None else None

    async def create_owner_comment(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        share_link_id: UUID,
        parent_comment_id: UUID | None,
        author_name: str,
        body: str,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectCommentRecord:
        """Insert an OWNER comment or reply under strict Strategy B tenant RLS."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            async with _collaboration_schema_guard(conn):
                row = await conn.fetchrow(
                    """
                    WITH inserted AS (
                        INSERT INTO public.project_comments (
                            project_id,
                            share_link_id,
                            parent_comment_id,
                            author_role,
                            author_name,
                            body
                        )
                        VALUES ($1, $2, $3, 'OWNER', $4, $5)
                        RETURNING
                            id,
                            project_id,
                            share_link_id,
                            parent_comment_id,
                            author_role,
                            author_name,
                            body,
                            owner_read_at,
                            created_at
                    )
                    SELECT
                        i.id,
                        i.project_id,
                        i.share_link_id,
                        sl.label AS share_link_label,
                        i.parent_comment_id,
                        i.author_role,
                        i.author_name,
                        i.body,
                        i.owner_read_at,
                        i.created_at
                    FROM inserted AS i
                    JOIN public.project_share_links AS sl
                      ON sl.project_id = i.project_id
                     AND sl.id = i.share_link_id
                    """.strip(),
                    project_id,
                    share_link_id,
                    parent_comment_id,
                    author_name,
                    body,
                )
        assert row is not None
        return _row_to_owner_comment(row)

    async def mark_client_comments_read(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        share_link_id: UUID | None = None,
        connection: asyncpg.Connection | None = None,
    ) -> tuple[int, int]:
        """Mark unread CLIENT comments as read and return (marked_count, remaining_unread)."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            async with _collaboration_schema_guard(conn):
                if share_link_id is None:
                    marked = await conn.fetchval(
                        """
                        WITH updated AS (
                            UPDATE public.project_comments
                            SET owner_read_at = now()
                            WHERE project_id = $1
                              AND author_role = 'CLIENT'
                              AND owner_read_at IS NULL
                            RETURNING id
                        )
                        SELECT COUNT(*) FROM updated
                        """.strip(),
                        project_id,
                    )
                else:
                    marked = await conn.fetchval(
                        """
                        WITH updated AS (
                            UPDATE public.project_comments
                            SET owner_read_at = now()
                            WHERE project_id = $1
                              AND share_link_id = $2
                              AND author_role = 'CLIENT'
                              AND owner_read_at IS NULL
                            RETURNING id
                        )
                        SELECT COUNT(*) FROM updated
                        """.strip(),
                        project_id,
                        share_link_id,
                    )
                remaining = await conn.fetchval(
                    """
                    SELECT COUNT(*)
                    FROM public.project_comments
                    WHERE project_id = $1
                      AND author_role = 'CLIENT'
                      AND owner_read_at IS NULL
                    """.strip(),
                    project_id,
                )
        return int(marked or 0), int(remaining or 0)

    async def list_clarification_requests_for_owner(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        status: ClientClarificationStatus | None = None,
        connection: asyncpg.Connection | None = None,
    ) -> list[ClientClarificationRequestRecord]:
        """List client-initiated clarification requests for an owned project newest first."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            async with _collaboration_schema_guard(conn):
                if status is None:
                    rows = await conn.fetch(
                        """
                        SELECT
                            cr.id,
                            cr.project_id,
                            cr.share_link_id,
                            sl.label AS share_link_label,
                            cr.requester_name,
                            cr.question,
                            cr.context_note,
                            cr.status,
                            cr.owner_response,
                            cr.responded_at,
                            cr.resolved_at,
                            cr.created_at,
                            cr.updated_at
                        FROM public.client_clarification_requests AS cr
                        JOIN public.project_share_links AS sl
                          ON sl.project_id = cr.project_id
                         AND sl.id = cr.share_link_id
                        WHERE cr.project_id = $1
                        ORDER BY cr.created_at DESC, cr.id DESC
                        """.strip(),
                        project_id,
                    )
                else:
                    rows = await conn.fetch(
                        """
                        SELECT
                            cr.id,
                            cr.project_id,
                            cr.share_link_id,
                            sl.label AS share_link_label,
                            cr.requester_name,
                            cr.question,
                            cr.context_note,
                            cr.status,
                            cr.owner_response,
                            cr.responded_at,
                            cr.resolved_at,
                            cr.created_at,
                            cr.updated_at
                        FROM public.client_clarification_requests AS cr
                        JOIN public.project_share_links AS sl
                          ON sl.project_id = cr.project_id
                         AND sl.id = cr.share_link_id
                        WHERE cr.project_id = $1
                          AND cr.status = $2
                        ORDER BY cr.created_at DESC, cr.id DESC
                        """.strip(),
                        project_id,
                        status,
                    )
        return [_row_to_owner_clarification_request(row) for row in rows]

    async def get_clarification_request_for_owner(
        self,
        actor: DbActor,
        project_id: UUID,
        request_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ClientClarificationRequestRecord | None:
        """Fetch a single client clarification request owned by the active actor."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            async with _collaboration_schema_guard(conn):
                row = await conn.fetchrow(
                    """
                    SELECT
                        cr.id,
                        cr.project_id,
                        cr.share_link_id,
                        sl.label AS share_link_label,
                        cr.requester_name,
                        cr.question,
                        cr.context_note,
                        cr.status,
                        cr.owner_response,
                        cr.responded_at,
                        cr.resolved_at,
                        cr.created_at,
                        cr.updated_at
                    FROM public.client_clarification_requests AS cr
                    JOIN public.project_share_links AS sl
                      ON sl.project_id = cr.project_id
                     AND sl.id = cr.share_link_id
                    WHERE cr.project_id = $1
                      AND cr.id = $2
                    """.strip(),
                    project_id,
                    request_id,
                )
        return _row_to_owner_clarification_request(row) if row is not None else None

    async def update_clarification_request_for_owner(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        request_id: UUID,
        status: ClientClarificationStatus,
        owner_response: str | None,
        connection: asyncpg.Connection | None = None,
    ) -> ClientClarificationRequestRecord | None:
        """Update response/status on one client clarification request under owner RLS."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            async with _collaboration_schema_guard(conn):
                row = await conn.fetchrow(
                    """
                    WITH updated AS (
                        UPDATE public.client_clarification_requests
                        SET status = $1,
                            owner_response = $2
                        WHERE project_id = $3
                          AND id = $4
                        RETURNING
                            id,
                            project_id,
                            share_link_id,
                            requester_name,
                            question,
                            context_note,
                            status,
                            owner_response,
                            responded_at,
                            resolved_at,
                            created_at,
                            updated_at
                    )
                    SELECT
                        u.id,
                        u.project_id,
                        u.share_link_id,
                        sl.label AS share_link_label,
                        u.requester_name,
                        u.question,
                        u.context_note,
                        u.status,
                        u.owner_response,
                        u.responded_at,
                        u.resolved_at,
                        u.created_at,
                        u.updated_at
                    FROM updated AS u
                    JOIN public.project_share_links AS sl
                      ON sl.project_id = u.project_id
                     AND sl.id = u.share_link_id
                    """.strip(),
                    status,
                    owner_response,
                    project_id,
                    request_id,
                )
        return _row_to_owner_clarification_request(row) if row is not None else None

    # ------------------------------------------------------------------
    # Public Share-Token Comment & Clarification Request RPCs
    # ------------------------------------------------------------------

    async def list_shared_comments(
        self,
        share_token_hash: str,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> list[SharedCommentRecord]:
        """Invoke public.list_shared_comments() strictly scoped to this share link."""
        query = (
            "SELECT id, parent_comment_id, author_role, author_name, body, created_at "
            "FROM public.list_shared_comments()"
        )
        if connection is not None:
            async with _collaboration_schema_guard(connection):
                rows = await connection.fetch(query)
        else:
            async with share_transaction(share_token_hash, pool=self._pool) as conn:
                async with _collaboration_schema_guard(conn):
                    rows = await conn.fetch(query)
        return [_row_to_shared_comment(row) for row in rows]

    async def create_shared_comment(
        self,
        share_token_hash: str,
        *,
        author_name: str,
        body: str,
        parent_comment_id: UUID | None = None,
        connection: asyncpg.Connection | None = None,
    ) -> SharedCommentRecord | None:
        """Invoke public.create_shared_comment() strictly under active share link."""
        query = (
            "SELECT id, parent_comment_id, author_role, author_name, body, created_at "
            "FROM public.create_shared_comment($1, $2, $3)"
        )
        if connection is not None:
            async with _collaboration_schema_guard(connection):
                row = await connection.fetchrow(query, author_name, body, parent_comment_id)
        else:
            async with share_transaction(share_token_hash, pool=self._pool) as conn:
                async with _collaboration_schema_guard(conn):
                    row = await conn.fetchrow(query, author_name, body, parent_comment_id)
        return _row_to_shared_comment(row) if row is not None else None

    async def list_shared_clarification_requests(
        self,
        share_token_hash: str,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> list[SharedClarificationRequestRecord]:
        """Invoke public.list_shared_clarification_requests() scoped to this share link."""
        query = (
            "SELECT id, requester_name, question, context_note, status, owner_response, "
            "responded_at, resolved_at, created_at, updated_at "
            "FROM public.list_shared_clarification_requests()"
        )
        if connection is not None:
            async with _collaboration_schema_guard(connection):
                rows = await connection.fetch(query)
        else:
            async with share_transaction(share_token_hash, pool=self._pool) as conn:
                async with _collaboration_schema_guard(conn):
                    rows = await conn.fetch(query)
        return [_row_to_shared_clarification_request(row) for row in rows]

    async def create_shared_clarification_request(
        self,
        share_token_hash: str,
        *,
        requester_name: str,
        question: str,
        context_note: str | None = None,
        connection: asyncpg.Connection | None = None,
    ) -> SharedClarificationRequestRecord | None:
        """Invoke public.create_shared_clarification_request() strictly under active link."""
        query = (
            "SELECT id, requester_name, question, context_note, status, owner_response, "
            "responded_at, resolved_at, created_at, updated_at "
            "FROM public.create_shared_clarification_request($1, $2, $3)"
        )
        if connection is not None:
            async with _collaboration_schema_guard(connection):
                row = await connection.fetchrow(query, requester_name, question, context_note)
        else:
            async with share_transaction(share_token_hash, pool=self._pool) as conn:
                async with _collaboration_schema_guard(conn):
                    row = await conn.fetchrow(query, requester_name, question, context_note)
        return _row_to_shared_clarification_request(row) if row is not None else None

    async def get_shared_workspace_bundle(
        self,
        share_token_hash: str,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> dict[str, Any] | None:
        """Fetch the complete sanitized client review bundle in ONE SQL round trip."""
        full_query = """
        SELECT pg_catalog.json_build_object(
            'context', (
                SELECT pg_catalog.row_to_json(c)
                FROM public.get_shared_project_context() AS c
                LIMIT 1
            ),
            'brief', (
                SELECT pg_catalog.row_to_json(b)
                FROM public.get_shared_current_brief() AS b
                LIMIT 1
            ),
            'clarifications', COALESCE(
                (
                    SELECT pg_catalog.json_agg(pg_catalog.row_to_json(q))
                    FROM public.list_shared_clarifications() AS q
                ),
                '[]'::json
            ),
            'reviews', COALESCE(
                (
                    SELECT pg_catalog.json_agg(pg_catalog.row_to_json(r))
                    FROM public.list_shared_brief_reviews() AS r
                ),
                '[]'::json
            ),
            'comments', COALESCE(
                (
                    SELECT pg_catalog.json_agg(pg_catalog.row_to_json(cm))
                    FROM public.list_shared_comments() AS cm
                ),
                '[]'::json
            ),
            'clarification_requests', COALESCE(
                (
                    SELECT pg_catalog.json_agg(pg_catalog.row_to_json(cr))
                    FROM public.list_shared_clarification_requests() AS cr
                ),
                '[]'::json
            )
        )
        """.strip()
        legacy_query = """
        SELECT pg_catalog.json_build_object(
            'context', (
                SELECT pg_catalog.row_to_json(c)
                FROM public.get_shared_project_context() AS c
                LIMIT 1
            ),
            'brief', (
                SELECT pg_catalog.row_to_json(b)
                FROM public.get_shared_current_brief() AS b
                LIMIT 1
            ),
            'clarifications', COALESCE(
                (
                    SELECT pg_catalog.json_agg(pg_catalog.row_to_json(q))
                    FROM public.list_shared_clarifications() AS q
                ),
                '[]'::json
            ),
            'reviews', COALESCE(
                (
                    SELECT pg_catalog.json_agg(pg_catalog.row_to_json(r))
                    FROM public.list_shared_brief_reviews() AS r
                ),
                '[]'::json
            ),
            'comments', '[]'::json,
            'clarification_requests', '[]'::json
        )
        """.strip()

        async def _execute_bundle(conn: asyncpg.Connection) -> Any:
            try:
                async with _collaboration_schema_guard(conn):
                    return await conn.fetchval(full_query)
            except ServiceUnavailableError:
                return await conn.fetchval(legacy_query)

        if connection is not None:
            raw = await _execute_bundle(connection)
        else:
            async with share_transaction(share_token_hash, pool=self._pool) as conn:
                raw = await _execute_bundle(conn)
        bundle = decode_jsonb(raw, expected_type=dict)
        ctx_raw = bundle.get("context")
        if not isinstance(ctx_raw, dict):
            return None
        ctx = _row_to_shared_context(ctx_raw)
        brief_raw = bundle.get("brief")
        return {
            "context": ctx,
            "brief": _row_to_shared_brief(brief_raw) if isinstance(brief_raw, dict) else None,
            "clarifications": (
                [_row_to_shared_clarification(item) for item in (bundle.get("clarifications") or [])]
                if ctx.allow_clarifications
                else []
            ),
            "reviews": [_row_to_shared_review(item) for item in (bundle.get("reviews") or [])],
            "comments": [_row_to_shared_comment(item) for item in (bundle.get("comments") or [])],
            "clarification_requests": (
                [
                    _row_to_shared_clarification_request(item)
                    for item in (bundle.get("clarification_requests") or [])
                ]
                if ctx.allow_clarifications
                else []
            ),
        }
