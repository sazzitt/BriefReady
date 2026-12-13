"""Service coordinating document upload validation, private storage, extraction, and retrieval."""

from __future__ import annotations

import logging
from uuid import UUID, uuid4

from fastapi import Depends

from app.core.config import settings
from app.core.exceptions import (
    DocumentValidationError,
    NotFoundError,
    RateLimitExceededError,
)
from app.db.context import tenant_transaction
from app.repositories import (
    AnalysisRunsRepository,
    DbActor,
    DocumentsRepository,
    ProjectsRepository,
    RequirementsRepository,
)
from app.schemas.persistence import (
    DocumentContentResponse,
    DocumentListResponse,
    DocumentSummaryResponse,
)
from app.services.document_extractor import (
    AsyncReadableUpload,
    ExtractedDocumentResult,
    extract_document_content,
    validate_upload,
)
from app.services.document_storage import PrivateDocumentStorage
from app.services.rate_limiter import SlidingWindowRateLimiter

logger = logging.getLogger(__name__)


class UploadRateLimiter(SlidingWindowRateLimiter):
    """Per-actor sliding-window limiter for document upload and reprocess calls."""

    def __init__(
        self,
        *,
        max_requests: int,
        window_seconds: int,
        use_shared_store: bool = True,
        fail_closed_on_store_error: bool = True,
    ) -> None:
        super().__init__(
            scope="document_upload",
            max_requests=max_requests,
            window_seconds=window_seconds,
            exceeded_message=(
                "Document upload rate limit exceeded. Please wait before uploading again."
            ),
            use_shared_store=use_shared_store,
            fail_closed_on_store_error=fail_closed_on_store_error,
        )

    def check_and_record(self, actor_key: str) -> None:
        self.check_local(actor_key)

    async def check_and_record_async(self, actor_key: str) -> None:
        await super().check_and_record_async(actor_key)

    def clear(self) -> None:
        self.reset()


_default_upload_limiter = UploadRateLimiter(
    max_requests=settings.document_upload_rate_limit_count,
    window_seconds=settings.document_upload_rate_limit_window_seconds,
)


def _actor_rate_key(actor: DbActor) -> str:
    if actor.user_id is not None:
        return f"user:{actor.user_id}"
    return f"claim:{actor.claim_token_hash}"


class DocumentIntelligenceService:
    """Coordinates private client document lifecycle and text extraction under Strategy B RLS."""

    def __init__(
        self,
        *,
        projects_repo: ProjectsRepository | None = None,
        documents_repo: DocumentsRepository | None = None,
        runs_repo: AnalysisRunsRepository | None = None,
        requirements_repo: RequirementsRepository | None = None,
        storage: PrivateDocumentStorage | None = None,
        rate_limiter: UploadRateLimiter | None = None,
    ) -> None:
        self._projects_repo = projects_repo or ProjectsRepository()
        self._documents_repo = documents_repo or DocumentsRepository()
        self._runs_repo = runs_repo or AnalysisRunsRepository()
        self._requirements_repo = requirements_repo or RequirementsRepository()
        self._storage = storage or PrivateDocumentStorage()
        self._rate_limiter = rate_limiter or _default_upload_limiter

    async def _require_owned_project(
        self,
        actor: DbActor,
        project_id: UUID,
        *,
        connection=None,
    ) -> None:
        project = await self._projects_repo.get_by_id(
            actor, project_id, connection=connection
        )
        if project is None:
            raise NotFoundError(message="Project not found.")

    async def _run_extraction_and_persist(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        document_id: UUID,
        file_format: str,
        raw_bytes: bytes,
    ) -> DocumentSummaryResponse:
        result: ExtractedDocumentResult | None = None
        try:
            result = await extract_document_content(
                raw_bytes,
                file_format=file_format,  # type: ignore[arg-type]
                max_chars=settings.document_max_extracted_chars,
                max_pages=settings.document_max_pages,
            )
        except Exception as exc:
            logger.warning(
                "Document text extraction raised unexpected error: project_id=%s document_id=%s error_type=%s",
                project_id,
                document_id,
                type(exc).__name__,
            )
            updated = await self._documents_repo.mark_failed(
                actor,
                project_id,
                document_id,
                status="FAILED",
                error_code="EXTRACTION_ERROR",
                error_message="Document text extraction failed unexpectedly.",
            )
            if updated is None:
                raise NotFoundError(message="Document not found.")
            return DocumentSummaryResponse.from_record(updated)

        if result.extraction_status == "COMPLETED" and result.extracted_text is not None:
            updated = await self._documents_repo.mark_completed(
                actor,
                project_id,
                document_id,
                page_count=result.page_count,
                extracted_text=result.extracted_text,
                extracted_char_count=result.extracted_char_count,
                page_segments=result.page_segments,
            )
        else:
            updated = await self._documents_repo.mark_failed(
                actor,
                project_id,
                document_id,
                status=result.extraction_status,
                error_code=result.error_code or "EXTRACTION_FAILED",
                error_message=result.error_message or "Could not extract text from document.",
                page_count=result.page_count,
            )

        if updated is None:
            raise NotFoundError(message="Document not found.")

        logger.info(
            "Processed project document: project_id=%s document_id=%s format=%s status=%s chars=%d",
            project_id,
            document_id,
            updated.file_format,
            updated.extraction_status,
            updated.extracted_char_count,
        )
        return DocumentSummaryResponse.from_record(updated)

    async def upload_and_extract(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        upload: AsyncReadableUpload,
    ) -> DocumentSummaryResponse:
        """Validate, privately store, record PENDING->PROCESSING->COMPLETED/OCR_REQUIRED/FAILED."""
        await self._rate_limiter.check_and_record_async(_actor_rate_key(actor))

        # Check project access early (uniform 404 for cross-tenant or unknown project)
        await self._require_owned_project(actor, project_id)

        validated = await validate_upload(
            upload,
            max_bytes=settings.document_max_file_size_bytes,
            max_pages=settings.document_max_pages,
        )

        storage_key: str | None = None
        document_id: UUID | None = None
        stored_new_file = False

        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            await self._require_owned_project(actor, project_id, connection=conn)

            existing = await self._documents_repo.get_by_sha256(
                actor,
                project_id,
                validated.content_sha256,
                connection=conn,
            )
            if existing is not None:
                if existing.extraction_status in {"COMPLETED", "OCR_REQUIRED", "PROCESSING"}:
                    return DocumentSummaryResponse.from_record(existing, deduplicated=True)
                # Retry previously failed identical document in-place
                document_id = existing.id
                storage_key = existing.storage_key or self._storage.build_storage_key(
                    project_id, document_id, validated.file_format
                )
                if existing.storage_key is None:
                    await self._storage.save_bytes(storage_key, validated.file_bytes)
                    stored_new_file = True
                await self._documents_repo.mark_processing(
                    actor, project_id, document_id, connection=conn
                )
            else:
                current_count = await self._documents_repo.count_for_project(
                    actor, project_id, connection=conn
                )
                if current_count >= settings.document_max_per_project:
                    raise DocumentValidationError(
                        message=f"A maximum of {settings.document_max_per_project} documents can be attached to a project.",
                    )

                document_id = uuid4()
                storage_key = self._storage.build_storage_key(
                    project_id, document_id, validated.file_format
                )
                await self._storage.save_bytes(storage_key, validated.file_bytes)
                stored_new_file = True

                try:
                    await self._documents_repo.create_pending(
                        actor,
                        document_id=document_id,
                        project_id=project_id,
                        filename=validated.sanitized_filename,
                        mime_type=validated.mime_type,
                        file_format=validated.file_format,
                        file_size_bytes=validated.file_size_bytes,
                        storage_key=storage_key,
                        content_sha256=validated.content_sha256,
                        connection=conn,
                    )
                    await self._documents_repo.mark_processing(
                        actor, project_id, document_id, connection=conn
                    )
                except Exception:
                    if stored_new_file:
                        await self._storage.delete_object(storage_key)
                    raise

        assert document_id is not None
        return await self._run_extraction_and_persist(
            actor,
            project_id=project_id,
            document_id=document_id,
            file_format=validated.file_format,
            raw_bytes=validated.file_bytes,
        )

    async def list_documents(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
    ) -> DocumentListResponse:
        """List documents attached to an owned project newest first."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            await self._require_owned_project(actor, project_id, connection=conn)
            records = await self._documents_repo.list_for_project(
                actor, project_id, connection=conn
            )
        summaries = [DocumentSummaryResponse.from_record(item) for item in records]
        return DocumentListResponse(
            project_id=project_id,
            documents=summaries,
            total=len(summaries),
        )

    async def get_document(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        document_id: UUID,
    ) -> DocumentSummaryResponse:
        """Retrieve processing status and safe metadata for one document."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            await self._require_owned_project(actor, project_id, connection=conn)
            record = await self._documents_repo.get_by_id(
                actor, project_id, document_id, connection=conn
            )
        if record is None:
            raise NotFoundError(message="Document not found.")
        return DocumentSummaryResponse.from_record(record)

    async def get_document_content(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        document_id: UUID,
    ) -> DocumentContentResponse:
        """Retrieve extracted text, page segments, and attributed requirements for a document."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            await self._require_owned_project(actor, project_id, connection=conn)
            record = await self._documents_repo.get_by_id(
                actor, project_id, document_id, connection=conn
            )
            if record is None:
                raise NotFoundError(message="Document not found.")
            current_run = await self._runs_repo.get_current_for_project(
                actor, project_id, connection=conn
            )
            attributed = await self._requirements_repo.list_for_document(
                actor,
                project_id=project_id,
                document_id=document_id,
                analysis_run_id=current_run.id if current_run is not None else None,
                connection=conn,
            )
        return DocumentContentResponse.from_records(record, attributed)

    async def reprocess_document(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        document_id: UUID,
    ) -> DocumentSummaryResponse:
        """Retry text extraction from private storage for an owned document."""
        await self._rate_limiter.check_and_record_async(_actor_rate_key(actor))

        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            await self._require_owned_project(actor, project_id, connection=conn)
            record = await self._documents_repo.get_by_id(
                actor, project_id, document_id, connection=conn
            )
            if record is None:
                raise NotFoundError(message="Document not found.")
            if not record.storage_key:
                raise DocumentValidationError(
                    message="Original stored document file is no longer available for reprocessing.",
                )

        # Fetch stored binary BEFORE mutating extraction state so missing objects never
        # overwrite preserved PostgreSQL extracted_text or page_segments metadata.
        try:
            raw_bytes = await self._storage.read_bytes(record.storage_key)
        except FileNotFoundError as exc:
            raise DocumentValidationError(
                message="Stored document binary is unavailable in private storage and cannot be reprocessed. Existing extracted text remains preserved.",
            ) from exc

        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            await self._documents_repo.mark_processing(
                actor, project_id, document_id, connection=conn
            )

        return await self._run_extraction_and_persist(
            actor,
            project_id=project_id,
            document_id=document_id,
            file_format=record.file_format,
            raw_bytes=raw_bytes,
        )

    async def delete_document(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        document_id: UUID,
    ) -> None:
        """Delete a document record and its private stored file safely."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            await self._require_owned_project(actor, project_id, connection=conn)
            deleted = await self._documents_repo.delete_document(
                actor, project_id, document_id, connection=conn
            )
        if deleted is None:
            raise NotFoundError(message="Document not found.")
        await self._storage.delete_object(deleted.storage_key)


def get_document_intelligence_service() -> DocumentIntelligenceService:
    """FastAPI dependency provider for DocumentIntelligenceService."""
    return DocumentIntelligenceService()
