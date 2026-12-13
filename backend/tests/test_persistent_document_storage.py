"""Tests for private Supabase Storage adapter, dual-read fallback, metadata safety, and access control."""

from __future__ import annotations

import asyncio
import io
import logging
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.api.dependencies import get_users_repository, get_verifier_dependency
from app.core.auth import VerifiedJWTClaims
from app.core.config import Settings
from app.core.exceptions import ServiceUnavailableError
from app.db.context import generate_share_token
from app.main import app
from app.repositories import (
    DbActor,
    DocumentPageSegmentRecord,
    ProjectDocumentRecord,
    ProjectRecord,
    UserRecord,
)
from app.services import document_service as doc_service_module
from app.services.document_service import (
    DocumentIntelligenceService,
    UploadRateLimiter,
    get_document_intelligence_service,
)
from app.services.document_storage import (
    PrivateDocumentStorage,
    SupabasePrivateStorageBackend,
)


def _make_pdf_bytes(lines: list[str]) -> bytes:
    """Create a real readable valid PDF binary locally for upload/extraction tests."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font_dict)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )
    escaped = " ".join(lines).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class _MockSupabaseBucketTransport(httpx.AsyncBaseTransport):
    """In-memory Supabase Storage v1 private bucket HTTP transport for deterministic tests."""

    def __init__(self, *, bucket: str = "briefready-documents", expected_key: str = "srv-secret-xyz") -> None:
        self.bucket = bucket
        self.expected_key = expected_key
        self.objects: dict[str, bytes] = {}
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        self.force_status: int | None = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, str(request.url), dict(request.headers)))

        if (
            request.headers.get("authorization") != f"Bearer {self.expected_key}"
            or request.headers.get("apikey") != self.expected_key
        ):
            return httpx.Response(401, json={"error": "unauthorized", "message": "Invalid API key"})

        path = request.url.path
        if "/object/public/" in path:
            raise AssertionError("Private storage adapter must NEVER call public object endpoints")

        prefix = f"/storage/v1/object/{self.bucket}/"
        if not path.startswith(prefix):
            return httpx.Response(
                404,
                json={"statusCode": "404", "error": "not_found", "message": "Bucket not found"},
            )

        if self.force_status is not None:
            return httpx.Response(
                self.force_status,
                json={"error": "upstream_error", "message": "Forced error"},
            )

        key = path[len(prefix) :]
        if request.method == "POST":
            self.objects[key] = request.content
            return httpx.Response(200, json={"Key": f"{self.bucket}/{key}"})
        if request.method == "GET":
            if key not in self.objects:
                return httpx.Response(
                    400,
                    json={"statusCode": "404", "error": "not_found", "message": "Object not found"},
                )
            return httpx.Response(200, content=self.objects[key])
        if request.method == "DELETE":
            if key not in self.objects:
                return httpx.Response(404, json={"statusCode": "404", "error": "not_found"})
            del self.objects[key]
            return httpx.Response(200, json={"message": "Deleted"})
        return httpx.Response(405)


class _LocalMemoryProjectsRepo:
    def __init__(self, projects: dict[UUID, ProjectRecord]) -> None:
        self._projects = projects

    async def get_by_id(self, actor: DbActor, project_id: UUID, *, connection=None) -> ProjectRecord | None:
        proj = self._projects.get(project_id)
        if proj is None or actor.user_id != proj.user_id:
            return None
        return proj


class _LocalMemoryDocsRepo:
    def __init__(self) -> None:
        self.docs: dict[UUID, ProjectDocumentRecord] = {}

    async def get_by_sha256(self, actor: DbActor, project_id: UUID, sha: str, *, connection=None):
        return next(
            (d for d in self.docs.values() if d.project_id == project_id and d.content_sha256 == sha),
            None,
        )

    async def count_for_project(self, actor: DbActor, project_id: UUID, *, connection=None) -> int:
        return sum(1 for d in self.docs.values() if d.project_id == project_id)

    async def create_pending(
        self,
        actor: DbActor,
        *,
        document_id: UUID,
        project_id: UUID,
        filename: str,
        mime_type: str,
        file_format: str,
        file_size_bytes: int,
        storage_key: str,
        content_sha256: str,
        connection=None,
    ) -> ProjectDocumentRecord:
        now = datetime.now(timezone.utc)
        rec = ProjectDocumentRecord(
            id=document_id,
            project_id=project_id,
            analysis_run_id=None,
            filename=filename,
            mime_type=mime_type,
            file_format=file_format,  # type: ignore[arg-type]
            file_size_bytes=file_size_bytes,
            page_count=None,
            extracted_char_count=0,
            extraction_status="PENDING",
            storage_key=storage_key,
            content_sha256=content_sha256,
            extracted_text=None,
            page_segments=[],
            error_code=None,
            error_message=None,
            processed_at=None,
            created_at=now,
            updated_at=now,
        )
        self.docs[document_id] = rec
        return rec

    async def list_for_project(self, actor: DbActor, project_id: UUID, *, connection=None):
        return [d for d in self.docs.values() if d.project_id == project_id]

    async def get_by_id(self, actor: DbActor, project_id: UUID, document_id: UUID, *, connection=None):
        d = self.docs.get(document_id)
        return d if d is not None and d.project_id == project_id else None

    async def mark_processing(self, actor: DbActor, project_id: UUID, document_id: UUID, *, connection=None):
        d = await self.get_by_id(actor, project_id, document_id)
        if d is None:
            return None
        updated = replace(d, extraction_status="PROCESSING", error_code=None, error_message=None)
        self.docs[document_id] = updated
        return updated

    async def mark_completed(
        self,
        actor: DbActor,
        project_id: UUID,
        document_id: UUID,
        *,
        page_count: int | None,
        extracted_text: str,
        extracted_char_count: int,
        page_segments: list[DocumentPageSegmentRecord],
        connection=None,
    ):
        d = await self.get_by_id(actor, project_id, document_id)
        if d is None:
            return None
        now = datetime.now(timezone.utc)
        updated = replace(
            d,
            extraction_status="COMPLETED",
            page_count=page_count,
            extracted_text=extracted_text,
            extracted_char_count=extracted_char_count,
            page_segments=list(page_segments),
            error_code=None,
            error_message=None,
            processed_at=now,
            updated_at=now,
        )
        self.docs[document_id] = updated
        return updated

    async def mark_failed(
        self,
        actor: DbActor,
        project_id: UUID,
        document_id: UUID,
        *,
        status: str,
        error_code: str,
        error_message: str,
        page_count: int | None = None,
        connection=None,
    ):
        d = await self.get_by_id(actor, project_id, document_id)
        if d is None:
            return None
        now = datetime.now(timezone.utc)
        updated = replace(
            d,
            extraction_status=status,  # type: ignore[arg-type]
            page_count=page_count,
            extracted_text=None,
            extracted_char_count=0,
            page_segments=[],
            error_code=error_code,
            error_message=error_message,
            processed_at=now,
            updated_at=now,
        )
        self.docs[document_id] = updated
        return updated

    async def delete_document(self, actor: DbActor, project_id: UUID, document_id: UUID, *, connection=None):
        d = await self.get_by_id(actor, project_id, document_id)
        if d is None:
            return None
        del self.docs[document_id]
        return d


class _LocalMemoryRunsRepo:
    async def get_current_for_project(self, actor: DbActor, project_id: UUID, *, connection=None):
        return None


class _LocalMemoryReqsRepo:
    async def list_for_document(self, actor: DbActor, *, project_id: UUID, document_id: UUID, analysis_run_id=None, connection=None):
        return []


class TestPersistentPrivateDocumentStorageUnit:
    """Unit & dual-read tests for PrivateDocumentStorage + SupabasePrivateStorageBackend."""

    def test_remote_adapter_save_read_delete_never_leaks_secret_or_public_url(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.DEBUG)
        secret_val = "service-role-super-secret-value-987"
        transport = _MockSupabaseBucketTransport(expected_key=secret_val)
        http_client = httpx.AsyncClient(transport=transport)
        remote = SupabasePrivateStorageBackend(
            supabase_url="https://iywiziqtcikszcmjxeui.supabase.co",
            service_role_key=secret_val,
            bucket_name="briefready-documents",
            http_client=http_client,
        )
        assert secret_val not in repr(remote)

        storage = PrivateDocumentStorage(root_dir=tmp_path / "empty_local", remote_backend=remote)
        assert storage.storage_mode == "supabase_private"

        async def _run() -> None:
            key = PrivateDocumentStorage.build_storage_key(uuid4(), uuid4(), "PDF")
            payload = _make_pdf_bytes(["Private storage persistence test"])
            await storage.save_bytes(key, payload)
            assert key in transport.objects
            assert (tmp_path / "empty_local" / key).exists() is False

            loaded = await storage.read_bytes(key)
            assert loaded == payload

            post_req = next(r for r in transport.requests if r[0] == "POST")
            assert "/storage/v1/object/briefready-documents/" in post_req[1]
            assert "/object/public/" not in post_req[1]
            assert post_req[2].get("content-type") == "application/octet-stream"

            transport.force_status = 500
            with pytest.raises(ServiceUnavailableError):
                await storage.read_bytes(key)
            transport.force_status = None

            await storage.delete_object(key)
            assert key not in transport.objects
            with pytest.raises(FileNotFoundError):
                await storage.read_bytes(key)

            await http_client.aclose()

        asyncio.run(_run())
        combined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
        assert secret_val not in combined_logs

    def test_dual_read_fallback_to_legacy_local_and_config_activation(self, tmp_path: Path) -> None:
        secret_val = "service-role-dualread-secret"
        transport = _MockSupabaseBucketTransport(expected_key=secret_val)
        http_client = httpx.AsyncClient(transport=transport)
        remote = SupabasePrivateStorageBackend(
            supabase_url="https://example.supabase.co",
            service_role_key=secret_val,
            bucket_name="briefready-documents",
            http_client=http_client,
        )
        legacy_dir = tmp_path / "legacy_local"
        storage = PrivateDocumentStorage(root_dir=legacy_dir, remote_backend=remote)

        key = PrivateDocumentStorage.build_storage_key(uuid4(), uuid4(), "DOCX")
        legacy_path = storage.resolve_safe_path(key)
        legacy_path.parent.mkdir(parents=True, exist_ok=True)
        legacy_path.write_bytes(b"legacy-docx-content")

        async def _run() -> None:
            loaded = await storage.read_bytes(key)
            assert loaded == b"legacy-docx-content"

            await storage.delete_object(key)
            assert not legacy_path.exists()
            await http_client.aclose()

        asyncio.run(_run())

        cfg_local = Settings(
            supabase_url="https://example.supabase.co",
            supabase_service_role_key=None,
            document_storage_dir=str(tmp_path / "cfg_local"),
        )
        assert PrivateDocumentStorage(app_settings=cfg_local).storage_mode == "local_private"

        cfg_remote = Settings(
            supabase_url="https://example.supabase.co",
            supabase_service_role_key=secret_val,
            document_storage_bucket="briefready-documents",
            document_storage_dir=str(tmp_path / "cfg_remote"),
        )
        assert PrivateDocumentStorage(app_settings=cfg_remote).storage_mode == "supabase_private"


class TestPersistentStorageAccessControlAndMetadataSafety:
    """Verifies owner isolation, non-leakage on share routes, and metadata preservation."""

    def test_missing_binary_preserves_extracted_text_and_blocks_cross_tenant_and_share_token(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        secret_val = "service-role-ac-secret"
        transport = _MockSupabaseBucketTransport(expected_key=secret_val)
        http_client = httpx.AsyncClient(transport=transport)
        remote = SupabasePrivateStorageBackend(
            supabase_url="https://example.supabase.co",
            service_role_key=secret_val,
            bucket_name="briefready-documents",
            http_client=http_client,
        )
        storage = PrivateDocumentStorage(root_dir=tmp_path / "restart_clean", remote_backend=remote)

        uid_alice = uuid4()
        uid_bob = uuid4()
        pid = uuid4()
        now = datetime.now(timezone.utc)
        projects = {
            pid: ProjectRecord(
                id=pid,
                user_id=uid_alice,
                claim_expires_at=None,
                title="Alice Persistent Doc Project",
                original_text="Client request text",
                project_context=None,
                status="ANALYZED",
                created_at=now,
                updated_at=now,
            )
        }
        docs_repo = _LocalMemoryDocsRepo()

        @asynccontextmanager
        async def _noop_tx(*args, **kwargs):
            yield None

        monkeypatch.setattr(doc_service_module, "tenant_transaction", _noop_tx)
        service = DocumentIntelligenceService(
            projects_repo=_LocalMemoryProjectsRepo(projects),  # type: ignore[arg-type]
            documents_repo=docs_repo,  # type: ignore[arg-type]
            runs_repo=_LocalMemoryRunsRepo(),  # type: ignore[arg-type]
            requirements_repo=_LocalMemoryReqsRepo(),  # type: ignore[arg-type]
            storage=storage,
            rate_limiter=UploadRateLimiter(max_requests=20, window_seconds=60),
        )

        async def _verify_token(token: str) -> VerifiedJWTClaims:
            uid = uid_bob if token == "bob-jwt" else uid_alice
            return VerifiedJWTClaims(
                user_id=uid,
                email=f"{uid.hex[:6]}@example.com",
                full_name="Tester",
                role="authenticated",
                session_id="sess",
            )

        async def _sync_user(*, user_id, email: str, full_name: str | None) -> UserRecord:
            return UserRecord(
                id=user_id, email=email, full_name=full_name, created_at=now, updated_at=now
            )

        app.dependency_overrides[get_document_intelligence_service] = lambda: service
        app.dependency_overrides[get_verifier_dependency] = lambda: SimpleNamespace(
            verify_token=_verify_token
        )
        app.dependency_overrides[get_users_repository] = lambda: SimpleNamespace(
            sync_authenticated_user=_sync_user
        )

        alice_headers = {"Authorization": "Bearer alice-jwt"}
        bob_headers = {"Authorization": "Bearer bob-jwt"}

        client = TestClient(app)
        try:
            pdf_bytes = _make_pdf_bytes(["Persistent brief requirement: Role-based approvals."])
            upload_resp = client.post(
                f"/api/v1/projects/{pid}/documents",
                headers=alice_headers,
                files={"file": ("spec.pdf", pdf_bytes, "application/pdf")},
            )
            assert upload_resp.status_code == 201
            doc_json = upload_resp.json()
            doc_id = doc_json["id"]
            assert doc_json["extraction_status"] == "COMPLETED"
            assert "storage_key" not in doc_json
            assert secret_val not in upload_resp.text
            assert "briefready-documents" not in upload_resp.text

            reprocess_ok = client.post(
                f"/api/v1/projects/{pid}/documents/{doc_id}/reprocess",
                headers=alice_headers,
            )
            assert reprocess_ok.status_code == 200
            assert reprocess_ok.json()["extraction_status"] == "COMPLETED"

            assert client.get(f"/api/v1/projects/{pid}/documents", headers=bob_headers).status_code == 404
            assert client.get(f"/api/v1/projects/{pid}/documents/{doc_id}/content", headers=bob_headers).status_code == 404
            assert client.post(f"/api/v1/projects/{pid}/documents/{doc_id}/reprocess", headers=bob_headers).status_code == 404
            assert client.delete(f"/api/v1/projects/{pid}/documents/{doc_id}", headers=bob_headers).status_code == 404

            share_tok = generate_share_token()
            assert (
                client.get(
                    f"/api/v1/projects/{pid}/documents/{doc_id}/content",
                    headers={"X-Share-Token": share_tok},
                ).status_code
                == 401
            )

            # Simulated missing object in remote bucket:
            # reprocess fails cleanly (422) WITHOUT erasing existing COMPLETED status or extracted_text
            transport.objects.clear()
            missing_reprocess = client.post(
                f"/api/v1/projects/{pid}/documents/{doc_id}/reprocess",
                headers=alice_headers,
            )
            assert missing_reprocess.status_code == 422

            content_after = client.get(
                f"/api/v1/projects/{pid}/documents/{doc_id}/content",
                headers=alice_headers,
            )
            assert content_after.status_code == 200
            after_json = content_after.json()
            assert after_json["document"]["extraction_status"] == "COMPLETED"
            assert "Role-based approvals" in after_json["extracted_text"]
            assert len(after_json["page_segments"]) == 1
        finally:
            app.dependency_overrides.clear()
            asyncio.run(http_client.aclose())
