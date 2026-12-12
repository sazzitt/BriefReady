"""Repository for public.project_documents under Strategy B RLS."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import asyncpg

from app.repositories._base import DbActor, decode_jsonb, scoped_connection
from app.repositories.models import (
    DocumentExtractionStatus,
    DocumentFormat,
    DocumentPageSegmentRecord,
    ProjectDocumentRecord,
)

_DOC_COLUMNS = (
    "id, project_id, analysis_run_id, filename, mime_type, file_format, "
    "file_size_bytes, page_count, extracted_char_count, extraction_status, "
    "storage_key, content_sha256, extracted_text, page_segments, "
    "error_code, error_message, processed_at, created_at, updated_at"
)


def _decode_segments(raw_segments: object) -> list[DocumentPageSegmentRecord]:
    if raw_segments is None:
        return []
    parsed = decode_jsonb(raw_segments, expected_type=list)
    segments: list[DocumentPageSegmentRecord] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        page_num = int(item.get("page") or 1)
        label = str(item.get("label") or f"Page {page_num}")
        text = str(item.get("text") or "")
        char_count = int(item.get("char_count") if item.get("char_count") is not None else len(text))
        segments.append(
            DocumentPageSegmentRecord(
                page=max(1, page_num),
                label=label[:120],
                text=text,
                char_count=max(0, char_count),
            )
        )
    return segments


def _row_to_document(row: Mapping[str, Any]) -> ProjectDocumentRecord:
    return ProjectDocumentRecord(
        id=row["id"],
        project_id=row["project_id"],
        analysis_run_id=row.get("analysis_run_id"),
        filename=row["filename"],
        mime_type=row["mime_type"],
        file_format=row["file_format"],
        file_size_bytes=row["file_size_bytes"],
        page_count=row.get("page_count"),
        extracted_char_count=row.get("extracted_char_count", 0),
        extraction_status=row["extraction_status"],
        storage_key=row.get("storage_key"),
        content_sha256=row.get("content_sha256"),
        extracted_text=row.get("extracted_text"),
        page_segments=_decode_segments(row.get("page_segments")),
        error_code=row.get("error_code"),
        error_message=row.get("error_message"),
        processed_at=row.get("processed_at"),
        created_at=row["created_at"],
        updated_at=row.get("updated_at") or row["created_at"],
    )


class DocumentsRepository:
    """Data-access operations for public.project_documents under Strategy B RLS."""

    def __init__(self, pool: asyncpg.Pool | None = None) -> None:
        self._pool = pool

    async def list_for_project(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> list[ProjectDocumentRecord]:
        """List all documents attached to a project ordered newest first."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            rows = await conn.fetch(
                f"SELECT {_DOC_COLUMNS} FROM public.project_documents "
                "WHERE project_id = $1 "
                "ORDER BY created_at DESC, id DESC",
                project_id,
            )
        return [_row_to_document(row) for row in rows]

    async def list_completed_for_project(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> list[ProjectDocumentRecord]:
        """List completed documents with extracted text ordered deterministically oldest first."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            rows = await conn.fetch(
                f"SELECT {_DOC_COLUMNS} FROM public.project_documents "
                "WHERE project_id = $1 AND extraction_status = 'COMPLETED' "
                "  AND extracted_text IS NOT NULL AND char_length(btrim(extracted_text)) > 0 "
                "ORDER BY created_at ASC, id ASC",
                project_id,
            )
        return [_row_to_document(row) for row in rows]

    async def get_by_id(
        self,
        actor: DbActor,
        project_id: UUID,
        document_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectDocumentRecord | None:
        """Retrieve a single document row scoped strictly by project_id."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_DOC_COLUMNS} FROM public.project_documents "
                "WHERE project_id = $1 AND id = $2",
                project_id,
                document_id,
            )
        return _row_to_document(row) if row is not None else None

    async def get_by_sha256(
        self,
        actor: DbActor,
        project_id: UUID,
        content_sha256: str,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectDocumentRecord | None:
        """Lookup an existing document in a project by content SHA-256 digest."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"SELECT {_DOC_COLUMNS} FROM public.project_documents "
                "WHERE project_id = $1 AND content_sha256 = $2",
                project_id,
                content_sha256,
            )
        return _row_to_document(row) if row is not None else None

    async def count_for_project(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> int:
        """Count existing documents uploaded to a project."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            count = await conn.fetchval(
                "SELECT COUNT(*) FROM public.project_documents WHERE project_id = $1",
                project_id,
            )
        return int(count or 0)

    async def create_pending(
        self,
        actor: DbActor,
        *,
        document_id: UUID,
        project_id: UUID,
        filename: str,
        mime_type: str,
        file_format: DocumentFormat,
        file_size_bytes: int,
        storage_key: str,
        content_sha256: str,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectDocumentRecord:
        """Insert a new PENDING project document record."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"""
                INSERT INTO public.project_documents (
                    id,
                    project_id,
                    filename,
                    mime_type,
                    file_format,
                    file_size_bytes,
                    storage_key,
                    content_sha256,
                    extraction_status
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'PENDING')
                RETURNING {_DOC_COLUMNS}
                """.strip(),
                document_id,
                project_id,
                filename,
                mime_type,
                file_format,
                file_size_bytes,
                storage_key,
                content_sha256,
            )
        assert row is not None
        return _row_to_document(row)

    async def mark_processing(
        self,
        actor: DbActor,
        project_id: UUID,
        document_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectDocumentRecord | None:
        """Transition a document record to PROCESSING while clearing prior errors."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"""
                UPDATE public.project_documents
                SET extraction_status = 'PROCESSING',
                    error_code = NULL,
                    error_message = NULL
                WHERE project_id = $1 AND id = $2
                RETURNING {_DOC_COLUMNS}
                """.strip(),
                project_id,
                document_id,
            )
        return _row_to_document(row) if row is not None else None

    async def mark_completed(
        self,
        actor: DbActor,
        project_id: UUID,
        document_id: UUID,
        *,
        page_count: int | None,
        extracted_text: str,
        extracted_char_count: int,
        page_segments: Sequence[DocumentPageSegmentRecord],
        connection: asyncpg.Connection | None = None,
    ) -> ProjectDocumentRecord | None:
        """Persist successful text extraction output and COMPLETED status."""
        segments_json = json.dumps(
            [
                {
                    "page": seg.page,
                    "label": seg.label,
                    "text": seg.text,
                    "char_count": seg.char_count,
                }
                for seg in page_segments
            ]
        )
        processed_at = datetime.now(timezone.utc)
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"""
                UPDATE public.project_documents
                SET extraction_status = 'COMPLETED',
                    page_count = $3,
                    extracted_text = $4,
                    extracted_char_count = $5,
                    page_segments = $6::jsonb,
                    error_code = NULL,
                    error_message = NULL,
                    processed_at = $7
                WHERE project_id = $1 AND id = $2
                RETURNING {_DOC_COLUMNS}
                """.strip(),
                project_id,
                document_id,
                page_count,
                extracted_text,
                extracted_char_count,
                segments_json,
                processed_at,
            )
        return _row_to_document(row) if row is not None else None

    async def mark_failed(
        self,
        actor: DbActor,
        project_id: UUID,
        document_id: UUID,
        *,
        status: DocumentExtractionStatus,
        error_code: str,
        error_message: str,
        page_count: int | None = None,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectDocumentRecord | None:
        """Record FAILED, OCR_REQUIRED, or UNSUPPORTED state safely."""
        if status not in {"FAILED", "OCR_REQUIRED", "UNSUPPORTED"}:
            raise ValueError(f"Unsupported failure status: {status}")

        processed_at = datetime.now(timezone.utc)
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"""
                UPDATE public.project_documents
                SET extraction_status = $3,
                    page_count = $4,
                    extracted_text = NULL,
                    extracted_char_count = 0,
                    page_segments = '[]'::jsonb,
                    error_code = $5,
                    error_message = $6,
                    processed_at = $7
                WHERE project_id = $1 AND id = $2
                RETURNING {_DOC_COLUMNS}
                """.strip(),
                project_id,
                document_id,
                status,
                page_count,
                error_code[:64],
                error_message[:500],
                processed_at,
            )
        return _row_to_document(row) if row is not None else None

    async def attach_analysis_run(
        self,
        actor: DbActor,
        project_id: UUID,
        document_ids: Sequence[UUID],
        *,
        analysis_run_id: UUID,
        connection: asyncpg.Connection | None = None,
    ) -> None:
        """Associate processed project documents with the latest analysis run."""
        if not document_ids:
            return
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            await conn.execute(
                """
                UPDATE public.project_documents
                SET analysis_run_id = $2
                WHERE project_id = $1 AND id = ANY($3::uuid[])
                """.strip(),
                project_id,
                analysis_run_id,
                list(document_ids),
            )

    async def delete_document(
        self,
        actor: DbActor,
        project_id: UUID,
        document_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> ProjectDocumentRecord | None:
        """Delete a document row and return it so private file storage can be cleaned up."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(
                f"""
                DELETE FROM public.project_documents
                WHERE project_id = $1 AND id = $2
                RETURNING {_DOC_COLUMNS}
                """.strip(),
                project_id,
                document_id,
            )
        return _row_to_document(row) if row is not None else None
