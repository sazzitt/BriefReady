"""Repository for public.requirements extracted within an analysis run."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

import asyncpg

from app.db.pool import get_pool_epoch
from app.repositories._base import DbActor, scoped_connection
from app.repositories.models import RequirementRecord
from app.schemas.requirement import Requirement, RequirementStatus

_BASE_REQ_COLUMNS = (
    "id, project_id, analysis_run_id, req_code, title, description, "
    "status, source_text, clarification_needed, display_order, created_at, updated_at"
)
_DOC_REQ_COLUMNS = (
    "id, project_id, analysis_run_id, req_code, title, description, "
    "status, source_text, clarification_needed, display_order, "
    "source_document_id, source_page, source_label, is_inferred, created_at, updated_at"
)


_DOC_ATTR_CACHE: dict[object, bool] = {}


def clear_doc_attribution_cache() -> None:
    """Reset schema feature cache across ephemeral pool restarts."""
    _DOC_ATTR_CACHE.clear()


async def _supports_document_attribution(conn: asyncpg.Connection) -> bool:
    """Detect whether Task 4 attribution columns exist on real PostgreSQL connections."""
    if not hasattr(conn, "get_server_pid"):
        return True
    cache_key = getattr(conn, "_pool", None)
    key = (get_pool_epoch(), id(cache_key) if cache_key is not None else "default")
    cached = _DOC_ATTR_CACHE.get(key)
    if cached is True:
        return True
    has_col = await conn.fetchval(
        "SELECT EXISTS ("
        "SELECT 1 FROM pg_catalog.pg_attribute "
        "WHERE attrelid = 'public.requirements'::regclass "
        "AND attname = 'source_document_id' "
        "AND NOT attisdropped"
        ")"
    )
    supported = bool(has_col)
    if supported:
        _DOC_ATTR_CACHE[key] = True
    return supported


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
        source_document_id=row.get("source_document_id"),
        source_page=row.get("source_page"),
        source_label=row.get("source_label"),
        is_inferred=bool(row.get("is_inferred", False)),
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
            has_doc_cols = await _supports_document_attribution(conn)
            if hasattr(conn, "get_server_pid") and len(requirements) > 1:
                req_codes = [item.id for item in requirements]
                titles = [item.title for item in requirements]
                descriptions = [item.description for item in requirements]
                statuses = [item.status.value for item in requirements]
                source_texts = [
                    None if item.status == RequirementStatus.MISSING else item.source_text
                    for item in requirements
                ]
                clarification_flags = [
                    item.status != RequirementStatus.CONFIRMED for item in requirements
                ]
                orders = list(range(len(requirements)))

                if has_doc_cols:
                    doc_ids = [
                        None if item.status == RequirementStatus.MISSING else item.source_document_id
                        for item in requirements
                    ]
                    pages = [
                        None if item.status == RequirementStatus.MISSING else item.source_page
                        for item in requirements
                    ]
                    labels = [item.source_label for item in requirements]
                    inferred_flags = [
                        True if item.status == RequirementStatus.MISSING else item.is_inferred
                        for item in requirements
                    ]
                    rows = await conn.fetch(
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
                            display_order,
                            source_document_id,
                            source_page,
                            source_label,
                            is_inferred
                        )
                        SELECT
                            $1,
                            $2,
                            t.req_code,
                            t.title,
                            t.description,
                            t.status,
                            t.source_text,
                            t.clarification_needed,
                            t.display_order,
                            t.source_document_id,
                            t.source_page,
                            t.source_label,
                            t.is_inferred
                        FROM UNNEST(
                            $3::varchar[],
                            $4::varchar[],
                            $5::varchar[],
                            $6::varchar[],
                            $7::text[],
                            $8::boolean[],
                            $9::int[],
                            $10::uuid[],
                            $11::int[],
                            $12::varchar[],
                            $13::boolean[]
                        ) AS t(
                            req_code,
                            title,
                            description,
                            status,
                            source_text,
                            clarification_needed,
                            display_order,
                            source_document_id,
                            source_page,
                            source_label,
                            is_inferred
                        )
                        ORDER BY t.display_order ASC
                        RETURNING {_DOC_REQ_COLUMNS}
                        """.strip(),
                        project_id,
                        analysis_run_id,
                        req_codes,
                        titles,
                        descriptions,
                        statuses,
                        source_texts,
                        clarification_flags,
                        orders,
                        doc_ids,
                        pages,
                        labels,
                        inferred_flags,
                    )
                else:
                    rows = await conn.fetch(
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
                        SELECT
                            $1,
                            $2,
                            t.req_code,
                            t.title,
                            t.description,
                            t.status,
                            t.source_text,
                            t.clarification_needed,
                            t.display_order
                        FROM UNNEST(
                            $3::varchar[],
                            $4::varchar[],
                            $5::varchar[],
                            $6::varchar[],
                            $7::text[],
                            $8::boolean[],
                            $9::int[]
                        ) AS t(
                            req_code,
                            title,
                            description,
                            status,
                            source_text,
                            clarification_needed,
                            display_order
                        )
                        ORDER BY t.display_order ASC
                        RETURNING {_BASE_REQ_COLUMNS}
                        """.strip(),
                        project_id,
                        analysis_run_id,
                        req_codes,
                        titles,
                        descriptions,
                        statuses,
                        source_texts,
                        clarification_flags,
                        orders,
                    )
                return [_row_to_requirement(row) for row in rows]

            for idx, item in enumerate(requirements):
                is_missing = item.status == RequirementStatus.MISSING
                source_text = None if is_missing else item.source_text
                clarification_needed = item.status != RequirementStatus.CONFIRMED
                if has_doc_cols:
                    source_document_id = None if is_missing else item.source_document_id
                    source_page = None if is_missing else item.source_page
                    source_label = item.source_label
                    is_inferred = True if is_missing else item.is_inferred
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
                            display_order,
                            source_document_id,
                            source_page,
                            source_label,
                            is_inferred
                        )
                        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                        RETURNING {_DOC_REQ_COLUMNS}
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
                        source_document_id,
                        source_page,
                        source_label,
                        is_inferred,
                    )
                else:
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
                        RETURNING {_BASE_REQ_COLUMNS}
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
            cols = (
                _DOC_REQ_COLUMNS
                if await _supports_document_attribution(conn)
                else _BASE_REQ_COLUMNS
            )
            rows = await conn.fetch(
                f"SELECT {cols} FROM public.requirements "
                "WHERE project_id = $1 AND analysis_run_id = $2 "
                "ORDER BY display_order ASC, created_at ASC",
                project_id,
                analysis_run_id,
            )
        return [_row_to_requirement(row) for row in rows]

    async def list_for_document(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        document_id: UUID,
        analysis_run_id: UUID | None = None,
        connection: asyncpg.Connection | None = None,
    ) -> list[RequirementRecord]:
        """List requirements attributed to a specific project document."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            if analysis_run_id is not None:
                rows = await conn.fetch(
                    f"SELECT {_DOC_REQ_COLUMNS} FROM public.requirements "
                    "WHERE project_id = $1 AND analysis_run_id = $2 AND source_document_id = $3 "
                    "ORDER BY display_order ASC, created_at ASC",
                    project_id,
                    analysis_run_id,
                    document_id,
                )
            else:
                rows = await conn.fetch(
                    f"SELECT {_DOC_REQ_COLUMNS} FROM public.requirements "
                    "WHERE project_id = $1 AND source_document_id = $2 "
                    "ORDER BY created_at DESC, display_order ASC",
                    project_id,
                    document_id,
                )
        return [_row_to_requirement(row) for row in rows]
