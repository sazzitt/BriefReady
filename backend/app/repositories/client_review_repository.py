"""Repository for owner share-link management and isolated public client-review RPCs."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg

from app.db.context import share_transaction, validate_share_token_hash
from app.repositories._base import DbActor, decode_str_list, scoped_connection
from app.repositories.models import (
    ApprovalStatus,
    BriefSourceType,
    ProjectBriefReviewRecord,
    ProjectShareLinkRecord,
    ReviewDecision,
    SharedBriefRecord,
    SharedClarificationRecord,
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


def _row_to_shared_context(row: Mapping[str, Any]) -> SharedProjectContextRecord:
    return SharedProjectContextRecord(
        project_id=row["project_id"],
        title=row["title"],
        approval_status=row["approval_status"],
        allow_clarifications=bool(row["allow_clarifications"]),
        expires_at=row["expires_at"],
    )


def _row_to_shared_brief(row: Mapping[str, Any]) -> SharedBriefRecord:
    return SharedBriefRecord(
        id=row["id"],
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
        created_at=row["created_at"],
        updated_at=row.get("updated_at") or row["created_at"],
    )


def _row_to_shared_clarification(row: Mapping[str, Any]) -> SharedClarificationRecord:
    return SharedClarificationRecord(
        id=row["id"],
        question_code=row["question_code"],
        question=row["question"],
        priority=ClarificationPriority(row["priority"]),
        reason=row["reason"],
        answered=bool(row["answered"]),
        answer=row.get("answer"),
        answered_at=row.get("answered_at"),
        display_order=int(row["display_order"]),
    )


def _row_to_shared_review(row: Mapping[str, Any]) -> SharedReviewRecord:
    return SharedReviewRecord(
        id=row["id"],
        project_brief_id=row["project_brief_id"],
        brief_version=int(row["brief_version"]),
        decision=row["decision"],
        reviewer_name=row["reviewer_name"],
        feedback=row.get("feedback"),
        created_at=row["created_at"],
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
