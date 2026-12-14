"""Offline, validation, FastAPI API, and PostgreSQL integration tests for Task 6 Client Review & Approval."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import socket
import subprocess
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import asyncpg
from fastapi.testclient import TestClient
import httpx
from pydantic import ValidationError
import pytest

from app.api.dependencies import (
    extract_share_token_hash,
    get_users_repository,
    get_verifier_dependency,
)
from app.core.auth import VerifiedJWTClaims
from app.core.config import Settings, settings
from app.core.exceptions import RateLimitExceededError, UnauthorizedError
from app.db import context as db_context_module
from app.db import pool as db_pool_module
from app.db.context import (
    apply_tenant_context,
    generate_share_token,
    hash_claim_token,
    hash_share_token,
    share_transaction,
    tenant_transaction,
    validate_share_token_hash,
    verify_share_token,
)
from app.main import app, create_application
from app.repositories import (
    AnalysisRunsRepository,
    BriefsRepository,
    BriefVersionsRepository,
    ClarificationsRepository,
    ClientReviewRepository,
    DbActor,
    DeliverablesRepository,
    DocumentsRepository,
    ProjectsRepository,
    RequirementsRepository,
    UserRecord,
)
from app.repositories.models import (
    ClientClarificationRequestRecord,
    ProjectBriefRecord,
    ProjectBriefReviewRecord,
    ProjectCommentRecord,
    ProjectRecord,
    ProjectShareLinkRecord,
    SharedBriefRecord,
    SharedClarificationRecord,
    SharedClarificationRequestRecord,
    SharedCommentRecord,
    SharedProjectContextRecord,
    SharedReviewRecord,
)
from app.schemas.analysis import AnalysisResponse
from app.schemas.output_models import (
    ClarificationPriority,
    ClarificationQuestion,
    DeliverableItem,
    ProjectBrief,
)
from app.schemas.persistence import (
    OwnerClarificationRequestUpdateRequest,
    OwnerCommentCreateRequest,
    SharedClarificationAnswerRequest,
    SharedClarificationRequestCreateRequest,
    SharedCommentCreateRequest,
    SharedReviewApprovalRequest,
    SharedReviewChangesRequest,
    ShareLinkCreateRequest,
)
from app.schemas.requirement import Requirement, RequirementStatus
from app.services import client_review_service as client_review_service_module
from app.services.client_review_service import (
    ClientReviewService,
    PublicReviewRateLimiter,
    get_client_review_service,
)
from app.services.document_service import DocumentIntelligenceService
from app.services.project_service import ProjectPersistenceService
from tests.test_security_migration import (
    INITIAL_MIGRATION,
    ROUND3_MIGRATION,
    SECURITY_MIGRATION,
    _find_local_postgres_bin,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"
VERSION_HISTORY_MIGRATION = MIGRATIONS_DIR / "20261212160000_brief_version_history.sql"
DOC_INTELLIGENCE_MIGRATION = MIGRATIONS_DIR / "20261212170000_document_intelligence.sql"
RATE_LIMIT_MIGRATION = MIGRATIONS_DIR / "20261213090000_distributed_rate_limiting.sql"
CLIENT_COLLAB_MIGRATION = (
    MIGRATIONS_DIR / "20261213180000_client_collaboration_enhancements.sql"
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _alloc_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _FakeConn:
    """Minimal asyncpg connection mock capturing set_config calls."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    async def execute(self, query: str, *args: object) -> None:
        self.calls.append((query, args))


@pytest.fixture
def ephemeral_review_pg_port() -> int:
    """Spin up a disposable local PG 18 cluster with all 5 migrations applied."""
    pg_bin = _find_local_postgres_bin()
    if pg_bin is None:
        pytest.fail("Local PostgreSQL binaries not available for integration test.")

    initdb_bin = str(pg_bin / ("initdb.exe" if (pg_bin / "initdb.exe").is_file() else "initdb"))
    pg_ctl_bin = str(pg_bin / ("pg_ctl.exe" if (pg_bin / "pg_ctl.exe").is_file() else "pg_ctl"))

    with tempfile.TemporaryDirectory(prefix="briefready_review_pg_") as temp_dir_str:
        temp_dir = Path(temp_dir_str)
        data_dir = temp_dir / "data"
        port = _alloc_port()

        subprocess.run(
            [
                initdb_bin,
                "-D",
                str(data_dir),
                "-U",
                "postgres",
                "-A",
                "trust",
                "--encoding=UTF8",
                "--no-locale",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                pg_ctl_bin,
                "-D",
                str(data_dir),
                "-l",
                str(temp_dir / "pg.log"),
                "-o",
                f"-h 127.0.0.1 -p {port}",
                "start",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        try:
            async def _bootstrap() -> None:
                conn = await asyncpg.connect(
                    host="127.0.0.1", port=port, user="postgres", database="postgres"
                )
                try:
                    await conn.execute(
                        """
                        DO $$
                        BEGIN
                            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN CREATE ROLE anon NOLOGIN; END IF;
                            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
                            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN CREATE ROLE service_role NOLOGIN; END IF;
                        END $$;
                        CREATE SCHEMA IF NOT EXISTS auth;
                        CREATE TABLE IF NOT EXISTS auth.users (
                            id UUID PRIMARY KEY,
                            email VARCHAR(320) NOT NULL UNIQUE,
                            raw_user_meta_data JSONB NOT NULL DEFAULT '{}'::jsonb
                        );
                        CREATE OR REPLACE FUNCTION auth.uid() RETURNS UUID
                        LANGUAGE sql STABLE AS $$
                            SELECT NULLIF(pg_catalog.current_setting('request.jwt.claim.sub', true), '')::uuid;
                        $$;
                        """
                    )
                    for mig in (
                        INITIAL_MIGRATION,
                        SECURITY_MIGRATION,
                        ROUND3_MIGRATION,
                        VERSION_HISTORY_MIGRATION,
                        DOC_INTELLIGENCE_MIGRATION,
                        RATE_LIMIT_MIGRATION,
                        CLIENT_COLLAB_MIGRATION,
                    ):
                        await conn.execute(mig.read_text(encoding="utf-8"))
                finally:
                    await conn.close()

            asyncio.run(_bootstrap())
            yield port
        finally:
            subprocess.run(
                [pg_ctl_bin, "-D", str(data_dir), "stop", "-m", "immediate"],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


class TestShareTokenContextIsolation:
    """Unit tests for share-token hashing, constant-time compare, GUC isolation, and validation."""

    def test_token_generation_hashing_and_constant_time_verification(self) -> None:
        raw = generate_share_token()
        assert len(raw) >= 32
        digest = hash_share_token(raw)
        assert len(digest) == 64
        assert validate_share_token_hash(digest) == digest
        assert verify_share_token(raw, digest) is True
        assert verify_share_token(raw + "tamper", digest) is False
        assert verify_share_token("", digest) is False
        assert extract_share_token_hash(f"  {raw}  ") == digest

        with pytest.raises(UnauthorizedError):
            extract_share_token_hash(None)
        with pytest.raises(UnauthorizedError):
            extract_share_token_hash("   ")
        with pytest.raises(UnauthorizedError):
            extract_share_token_hash("x" * 513)

    def test_apply_tenant_context_isolates_share_hash_from_owner_actors(self) -> None:
        async def _run() -> None:
            digest = hash_share_token(generate_share_token())
            conn = _FakeConn()
            await apply_tenant_context(
                conn,
                actor_user_id=None,
                claim_token_hash=None,
                share_token_hash=digest,
            )
            assert len(conn.calls) == 2
            assert conn.calls[0][0] == "SET LOCAL ROLE briefready_app"
            assert "app.share_token_hash" in conn.calls[1][0]
            assert conn.calls[1][1] == ("", "", digest)

            with pytest.raises(ValueError, match="cannot be combined"):
                await apply_tenant_context(
                    conn,
                    actor_user_id=uuid4(),
                    claim_token_hash=None,
                    share_token_hash=digest,
                )
            with pytest.raises(ValueError, match="cannot be combined"):
                await apply_tenant_context(
                    conn,
                    actor_user_id=None,
                    claim_token_hash=hash_claim_token("claim"),
                    share_token_hash=digest,
                )

        asyncio.run(_run())

    def test_rate_limiter_enforces_limit_and_resets(self) -> None:
        limiter = PublicReviewRateLimiter(max_requests=3, window_seconds=60)
        limiter.check("203.0.113.10")
        limiter.check("203.0.113.10")
        limiter.check("203.0.113.10")
        with pytest.raises(RateLimitExceededError):
            limiter.check("203.0.113.10")
        limiter.check("203.0.113.11")
        limiter.reset()
        limiter.check("203.0.113.10")

    def test_review_payload_schemas_enforce_strict_validation(self) -> None:
        valid_create = ShareLinkCreateRequest(label="  Client Review  ", expires_in_days=7)
        assert valid_create.label == "Client Review"

        with pytest.raises(ValidationError):
            ShareLinkCreateRequest(expires_in_days=0)
        with pytest.raises(ValidationError):
            ShareLinkCreateRequest(expires_in_days=91)

        with pytest.raises(ValidationError):
            SharedReviewApprovalRequest(reviewer_name="Alice", reviewer_email="not-an-email")
        approved = SharedReviewApprovalRequest(
            reviewer_name=" Alice ",
            reviewer_email="   ",
            feedback="   ",
        )
        assert approved.reviewer_name == "Alice"
        assert approved.reviewer_email is None
        assert approved.feedback is None

        with pytest.raises(ValidationError):
            SharedReviewChangesRequest(
                reviewer_name="Alice",
                reviewer_email="alice@example.com",
                feedback="   ",
            )
        with pytest.raises(ValidationError):
            SharedReviewChangesRequest(
                reviewer_name="Alice",
                reviewer_email="alice@example.com",
                feedback="x" * 5001,
            )
        with pytest.raises(ValidationError):
            SharedClarificationAnswerRequest(answered=True, answer="  ")

    def test_collaboration_payload_schemas_enforce_strict_validation(self) -> None:
        valid_comment = SharedCommentCreateRequest(
            author_name="  Claire  ", body="  Need clearer SLAs.  "
        )
        assert valid_comment.author_name == "Claire"
        assert valid_comment.body == "Need clearer SLAs."

        with pytest.raises(ValidationError):
            SharedCommentCreateRequest(author_name="Claire", body="   ")
        with pytest.raises(ValidationError):
            SharedCommentCreateRequest(author_name="Claire", body="x" * 4001)

        with pytest.raises(ValidationError):
            OwnerCommentCreateRequest(body="Missing target")

        with pytest.raises(ValidationError):
            SharedClarificationRequestCreateRequest(
                requester_name="Claire", question="  "
            )
        with pytest.raises(ValidationError):
            SharedClarificationRequestCreateRequest(
                requester_name="Claire", question="?" * 2001
            )

        with pytest.raises(ValidationError):
            OwnerClarificationRequestUpdateRequest()
        with pytest.raises(ValidationError):
            OwnerClarificationRequestUpdateRequest(status="ANSWERED", owner_response="   ")
        valid_upd = OwnerClarificationRequestUpdateRequest(
            status="ANSWERED", owner_response="  Target uptime is 99.9%.  "
        )
        assert valid_upd.owner_response == "Target uptime is 99.9%."


class TestClientReviewAPI:
    """FastAPI API tests for owner share-link workflows and public token-isolated review routes."""

    @staticmethod
    def _build_api_harness(
        monkeypatch: pytest.MonkeyPatch,
        *,
        rate_max: int = 20,
    ):
        uid_alice = uuid4()
        uid_bob = uuid4()
        pid = uuid4()
        brief_id = uuid4()
        clr_id = uuid4()
        now = _now()

        state: dict[str, object] = {
            "has_brief": True,
            "approval_status": "NONE",
            "links_by_hash": {},
            "links_by_id": {},
            "reviews": [],
            "clr_answered": False,
            "clr_answer": None,
            "clr_answered_at": None,
        }

        class _FakeProjectsRepo:
            async def get_by_id(self, actor: DbActor, project_id: UUID, *, connection=None):
                if project_id != pid or actor.user_id != uid_alice:
                    return None
                return ProjectRecord(
                    id=pid,
                    user_id=uid_alice,
                    claim_expires_at=None,
                    title="Sanitized Public Brief Title",
                    original_text="CONFIDENTIAL_OWNER_REQUEST_TEXT",
                    project_context="PRIVATE_INTERNAL_CONTEXT_DO_NOT_LEAK",
                    status="BRIEF_READY",
                    approval_status=state["approval_status"],  # type: ignore[arg-type]
                    created_at=now,
                    updated_at=now,
                )

            async def update_fields(
                self,
                actor: DbActor,
                project_id: UUID,
                *,
                approval_status=None,
                connection=None,
                **kwargs,
            ):
                if approval_status is not None:
                    state["approval_status"] = approval_status
                return await self.get_by_id(actor, project_id, connection=connection)

        class _FakeBriefsRepo:
            async def get_current_for_project(self, actor: DbActor, project_id: UUID, *, connection=None):
                if not state["has_brief"] or project_id != pid or actor.user_id != uid_alice:
                    return None
                return ProjectBriefRecord(
                    id=brief_id,
                    project_id=pid,
                    analysis_run_id=uuid4(),
                    version=2,
                    is_current=True,
                    source_type="AI_GENERATED",
                    title="Sanitized Public Brief Title",
                    summary="Clear executive brief summary.",
                    objectives=["Ship v1 cleanly"],
                    scope_in=["Portal"],
                    scope_out=["Mobile native app"],
                    target_users=["Clients"],
                    constraints=["WCAG AA"],
                    assumptions=["SSO optional"],
                    revision_note=None,
                    restored_from_version=None,
                    created_at=now,
                    updated_at=now,
                )

        class _FakeReviewRepo:
            async def count_share_links(self, actor: DbActor, project_id: UUID, *, connection=None) -> int:
                return len(state["links_by_id"])  # type: ignore[arg-type]

            async def create_share_link(
                self,
                actor: DbActor,
                *,
                project_id: UUID,
                token_hash: str,
                label: str | None,
                allow_clarifications: bool,
                expires_at: datetime,
                connection=None,
            ) -> ProjectShareLinkRecord:
                rec = ProjectShareLinkRecord(
                    id=uuid4(),
                    project_id=project_id,
                    label=label,
                    allow_clarifications=allow_clarifications,
                    is_active=True,
                    expires_at=expires_at,
                    revoked_at=None,
                    created_at=now,
                    updated_at=now,
                )
                state["links_by_hash"][token_hash] = rec  # type: ignore[index]
                state["links_by_id"][rec.id] = rec  # type: ignore[index]
                return rec

            async def list_share_links(self, actor: DbActor, project_id: UUID, *, connection=None):
                return list(reversed(list(state["links_by_id"].values())))  # type: ignore[arg-type]

            async def get_share_link(
                self, actor: DbActor, project_id: UUID, share_link_id: UUID, *, connection=None
            ):
                rec = state["links_by_id"].get(share_link_id)  # type: ignore[attr-defined]
                if rec is None or rec.project_id != project_id:
                    return None
                return rec

            async def revoke_share_link(
                self, actor: DbActor, project_id: UUID, share_link_id: UUID, *, connection=None
            ):
                rec = state["links_by_id"].get(share_link_id)  # type: ignore[attr-defined]
                if rec is None or rec.project_id != project_id:
                    return None
                updated = replace(rec, is_active=False, revoked_at=_now(), updated_at=_now())
                state["links_by_id"][share_link_id] = updated  # type: ignore[index]
                for th, existing in list(state["links_by_hash"].items()):  # type: ignore[attr-defined]
                    if existing.id == share_link_id:
                        state["links_by_hash"][th] = updated  # type: ignore[index]
                return updated

            async def list_reviews_for_owner(
                self, actor: DbActor, project_id: UUID, *, limit: int = 20, offset: int = 0, connection=None
            ):
                revs = list(reversed(state["reviews"]))  # type: ignore[arg-type]
                return revs[offset : offset + limit], len(revs)

            def _resolve_active(self, token_hash: str) -> ProjectShareLinkRecord | None:
                rec = state["links_by_hash"].get(token_hash)  # type: ignore[attr-defined]
                if rec is None or not rec.is_active or rec.revoked_at is not None:
                    return None
                if rec.expires_at <= _now():
                    return None
                return rec

            async def get_shared_context(self, token_hash: str, *, connection=None):
                rec = self._resolve_active(token_hash)
                if rec is None:
                    return None
                return SharedProjectContextRecord(
                    project_id=pid,
                    title="Sanitized Public Brief Title",
                    approval_status=state["approval_status"],  # type: ignore[arg-type]
                    allow_clarifications=rec.allow_clarifications,
                    expires_at=rec.expires_at,
                )

            async def get_shared_current_brief(self, token_hash: str, *, connection=None):
                if self._resolve_active(token_hash) is None or not state["has_brief"]:
                    return None
                return SharedBriefRecord(
                    id=brief_id,
                    version=2,
                    source_type="AI_GENERATED",
                    title="Sanitized Public Brief Title",
                    summary="Clear executive brief summary.",
                    objectives=["Ship v1 cleanly"],
                    scope_in=["Portal"],
                    scope_out=["Mobile native app"],
                    target_users=["Clients"],
                    constraints=["WCAG AA"],
                    assumptions=["SSO optional"],
                    revision_note=None,
                    restored_from_version=None,
                    created_at=now,
                    updated_at=now,
                )

            async def list_shared_clarifications(self, token_hash: str, *, connection=None):
                rec = self._resolve_active(token_hash)
                if rec is None or not rec.allow_clarifications:
                    return []
                return [
                    SharedClarificationRecord(
                        id=clr_id,
                        question_code="Q-01",
                        question="What is the go-live date?",
                        priority=ClarificationPriority.HIGH,
                        reason="Affects sprint sizing",
                        answered=bool(state["clr_answered"]),
                        answer=state["clr_answer"],  # type: ignore[arg-type]
                        answered_at=state["clr_answered_at"],  # type: ignore[arg-type]
                        display_order=0,
                    )
                ]

            async def list_shared_reviews(self, token_hash: str, *, connection=None):
                rec = self._resolve_active(token_hash)
                if rec is None:
                    return []
                out = []
                for r in reversed(state["reviews"]):  # type: ignore[arg-type]
                    if r.share_link_id == rec.id:
                        out.append(
                            SharedReviewRecord(
                                id=r.id,
                                project_brief_id=r.project_brief_id,
                                brief_version=r.brief_version,
                                decision=r.decision,
                                reviewer_name=r.reviewer_name,
                                feedback=r.feedback,
                                created_at=r.created_at,
                            )
                        )
                return out

            async def answer_shared_clarification(
                self,
                token_hash: str,
                *,
                clarification_id: UUID,
                answered: bool,
                answer: str | None,
                connection=None,
            ):
                rec = self._resolve_active(token_hash)
                if rec is None or not rec.allow_clarifications or clarification_id != clr_id:
                    return None
                ts = _now() if answered else None
                state["clr_answered"] = answered
                state["clr_answer"] = answer
                state["clr_answered_at"] = ts
                return SharedClarificationRecord(
                    id=clr_id,
                    question_code="Q-01",
                    question="What is the go-live date?",
                    priority=ClarificationPriority.HIGH,
                    reason="Affects sprint sizing",
                    answered=answered,
                    answer=answer,
                    answered_at=ts,
                    display_order=0,
                )

            async def submit_shared_review(
                self,
                token_hash: str,
                *,
                decision,
                reviewer_name: str,
                reviewer_email: str | None,
                feedback: str | None,
                connection=None,
            ):
                rec = self._resolve_active(token_hash)
                if rec is None:
                    return None
                rev = ProjectBriefReviewRecord(
                    id=uuid4(),
                    project_id=pid,
                    project_brief_id=brief_id,
                    share_link_id=rec.id,
                    brief_version=2,
                    decision=decision,
                    reviewer_name=reviewer_name,
                    reviewer_email=reviewer_email,
                    feedback=feedback,
                    created_at=_now(),
                )
                state["reviews"].append(rev)  # type: ignore[attr-defined]
                state["approval_status"] = decision
                return SharedReviewRecord(
                    id=rev.id,
                    project_brief_id=rev.project_brief_id,
                    brief_version=rev.brief_version,
                    decision=rev.decision,
                    reviewer_name=rev.reviewer_name,
                    feedback=rev.feedback,
                    created_at=rev.created_at,
                )

            async def list_shared_comments(self, token_hash: str, *, connection=None):
                return []

            async def list_shared_clarification_requests(self, token_hash: str, *, connection=None):
                return []

        @asynccontextmanager
        async def _noop_tx(*args, **kwargs):
            yield None

        monkeypatch.setattr(client_review_service_module, "tenant_transaction", _noop_tx)
        monkeypatch.setattr(client_review_service_module, "share_transaction", _noop_tx)

        rate_limiter = PublicReviewRateLimiter(max_requests=rate_max, window_seconds=60)
        service = ClientReviewService(
            projects_repo=_FakeProjectsRepo(),  # type: ignore[arg-type]
            briefs_repo=_FakeBriefsRepo(),  # type: ignore[arg-type]
            review_repo=_FakeReviewRepo(),  # type: ignore[arg-type]
            rate_limiter=rate_limiter,
            app_settings=settings.model_copy(update={"share_link_max_per_project": 2}),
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

        async def _sync_user(*, user_id: UUID, email: str, full_name: str | None) -> UserRecord:
            return UserRecord(
                id=user_id, email=email, full_name=full_name, created_at=now, updated_at=now
            )

        app.dependency_overrides[get_client_review_service] = lambda: service
        app.dependency_overrides[get_verifier_dependency] = lambda: SimpleNamespace(
            verify_token=_verify_token
        )
        app.dependency_overrides[get_users_repository] = lambda: SimpleNamespace(
            sync_authenticated_user=_sync_user
        )

        return SimpleNamespace(
            uid_alice=uid_alice,
            uid_bob=uid_bob,
            pid=pid,
            brief_id=brief_id,
            clr_id=clr_id,
            state=state,
            rate_limiter=rate_limiter,
            client=TestClient(app),
        )

    def test_owner_share_link_lifecycle_and_privacy(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        h = self._build_api_harness(monkeypatch)
        caplog.set_level(logging.DEBUG)
        try:
            # Unauthenticated -> 401
            assert h.client.get(f"/api/v1/projects/{h.pid}/share-links").status_code == 401

            # Brief required before minting share link -> 409
            h.state["has_brief"] = False
            no_brief_resp = h.client.post(
                f"/api/v1/projects/{h.pid}/share-links",
                headers={"Authorization": "Bearer alice-jwt"},
                json={"label": "First Review"},
            )
            assert no_brief_resp.status_code == 409
            h.state["has_brief"] = True

            # Cross-tenant Bob -> 404
            assert (
                h.client.post(
                    f"/api/v1/projects/{h.pid}/share-links",
                    headers={"Authorization": "Bearer bob-jwt"},
                    json={"label": "Intrude"},
                ).status_code
                == 404
            )

            # Owner creates share link -> 201 with raw token returned ONCE and status PENDING_REVIEW
            created = h.client.post(
                f"/api/v1/projects/{h.pid}/share-links",
                headers={"Authorization": "Bearer alice-jwt"},
                json={"label": "Acme Client", "allow_clarifications": True, "expires_in_days": 7},
            )
            assert created.status_code == 201
            created_body = created.json()
            raw_token = created_body["share_token"]
            assert len(raw_token) >= 32
            assert created_body["approval_status"] == "PENDING_REVIEW"
            assert created_body["share_link"]["status"] == "ACTIVE"
            link_id = created_body["share_link"]["id"]

            # Owner list & get NEVER expose raw token or token_hash
            listed = h.client.get(
                f"/api/v1/projects/{h.pid}/share-links",
                headers={"Authorization": "Bearer alice-jwt"},
            )
            assert listed.status_code == 200
            assert listed.json()["total"] == 1
            assert raw_token not in listed.text
            assert "token_hash" not in listed.text

            # Public workspace succeeds, omits project_id / original_text / project_context / email
            pub = h.client.get("/api/v1/shared-review", headers={"X-Share-Token": raw_token})
            assert pub.status_code == 200
            pub_json = pub.json()
            assert "project_id" not in pub_json
            assert "CONFIDENTIAL_OWNER_REQUEST_TEXT" not in pub.text
            assert "PRIVATE_INTERNAL_CONTEXT_DO_NOT_LEAK" not in pub.text
            assert pub_json["project_title"] == "Sanitized Public Brief Title"
            assert pub_json["brief"]["version"] == 2

            # Clarification answer works; invalid question ID -> 404
            assert (
                h.client.patch(
                    f"/api/v1/shared-review/clarifications/{uuid4()}",
                    headers={"X-Share-Token": raw_token},
                    json={"answered": True, "answer": "June 15"},
                ).status_code
                == 404
            )
            ans = h.client.patch(
                f"/api/v1/shared-review/clarifications/{h.clr_id}",
                headers={"X-Share-Token": raw_token},
                json={"answered": True, "answer": "June 15"},
            )
            assert ans.status_code == 200
            assert ans.json()["answered"] is True
            assert ans.json()["answer"] == "June 15"

            # Request changes requires non-empty feedback; records status + email hidden in public view
            bad_req = h.client.post(
                "/api/v1/shared-review/request-changes",
                headers={"X-Share-Token": raw_token},
                json={"reviewer_name": "Claire", "reviewer_email": "bad-email", "feedback": "Fix"},
            )
            assert bad_req.status_code == 422

            chg = h.client.post(
                "/api/v1/shared-review/request-changes",
                headers={"X-Share-Token": raw_token},
                json={
                    "reviewer_name": "Claire",
                    "reviewer_email": "claire@client.example",
                    "feedback": "Please add SSO milestone",
                },
            )
            assert chg.status_code == 200
            assert chg.json()["approval_status"] == "CHANGES_REQUESTED"
            assert "reviewer_email" not in chg.text

            # Approve after revision; repeated submissions retained, public omits email, owner sees email
            app_resp = h.client.post(
                "/api/v1/shared-review/approve",
                headers={"X-Share-Token": raw_token},
                json={"reviewer_name": "Claire", "reviewer_email": "claire@client.example"},
            )
            assert app_resp.status_code == 200
            assert app_resp.json()["approval_status"] == "APPROVED"

            owner_revs = h.client.get(
                f"/api/v1/projects/{h.pid}/reviews?limit=1&offset=0",
                headers={"Authorization": "Bearer alice-jwt"},
            )
            assert owner_revs.status_code == 200
            assert owner_revs.json()["total"] == 2
            assert owner_revs.json()["has_more"] is True
            assert owner_revs.json()["items"][0]["reviewer_email"] == "claire@client.example"

            # Revoke link -> immediate uniform 404 across all public endpoints
            revoked = h.client.post(
                f"/api/v1/projects/{h.pid}/share-links/{link_id}/revoke",
                headers={"Authorization": "Bearer alice-jwt"},
            )
            assert revoked.status_code == 200
            assert revoked.json()["status"] == "REVOKED"
            for method, path, body in (
                ("GET", "/api/v1/shared-review", None),
                ("GET", "/api/v1/shared-review/brief", None),
                ("GET", "/api/v1/shared-review/clarifications", None),
                (
                    "PATCH",
                    f"/api/v1/shared-review/clarifications/{h.clr_id}",
                    {"answered": True, "answer": "Blocked"},
                ),
                (
                    "POST",
                    "/api/v1/shared-review/approve",
                    {"reviewer_name": "Claire"},
                ),
                (
                    "POST",
                    "/api/v1/shared-review/request-changes",
                    {"reviewer_name": "Claire", "feedback": "Blocked"},
                ),
            ):
                r = h.client.request(method, path, headers={"X-Share-Token": raw_token}, json=body)
                assert r.status_code == 404

            # Verify raw token and confidential text never appeared in logs
            all_logs = "\n".join(rec.getMessage() for rec in caplog.records)
            assert raw_token not in all_logs
            assert "CONFIDENTIAL_OWNER_REQUEST_TEXT" not in all_logs
            assert "PRIVATE_INTERNAL_CONTEXT_DO_NOT_LEAK" not in all_logs
        finally:
            app.dependency_overrides.clear()

    def test_public_endpoints_enforce_rate_limit_clarification_flag_and_link_cap(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        h = self._build_api_harness(monkeypatch, rate_max=4)
        try:
            r1 = h.client.post(
                f"/api/v1/projects/{h.pid}/share-links",
                headers={"Authorization": "Bearer alice-jwt"},
                json={"label": "No Clarifications", "allow_clarifications": False},
            )
            assert r1.status_code == 201
            tok1 = r1.json()["share_token"]

            r2 = h.client.post(
                f"/api/v1/projects/{h.pid}/share-links",
                headers={"Authorization": "Bearer alice-jwt"},
                json={"label": "Second", "allow_clarifications": True},
            )
            assert r2.status_code == 201

            # Exceed per-project cap (2)
            r3 = h.client.post(
                f"/api/v1/projects/{h.pid}/share-links",
                headers={"Authorization": "Bearer alice-jwt"},
                json={"label": "Third"},
            )
            assert r3.status_code == 409

            # allow_clarifications=False returns empty list and 403 on answer attempt
            assert h.client.get("/api/v1/shared-review/clarifications", headers={"X-Share-Token": tok1}).json() == {
                "allow_clarifications": False,
                "items": [],
            }
            assert (
                h.client.patch(
                    f"/api/v1/shared-review/clarifications/{h.clr_id}",
                    headers={"X-Share-Token": tok1},
                    json={"answered": True, "answer": "Blocked"},
                ).status_code
                == 403
            )

            # Missing header -> 401; invalid unknown token -> 404
            assert h.client.get("/api/v1/shared-review").status_code == 401
            assert (
                h.client.get(
                    "/api/v1/shared-review",
                    headers={"X-Share-Token": generate_share_token()},
                ).status_code
                == 404
            )
            # 4th public request still succeeds -> 200; 5th exceeds max=4 -> 429
            fourth = h.client.get("/api/v1/shared-review", headers={"X-Share-Token": tok1})
            assert fourth.status_code == 200
            limited = h.client.get("/api/v1/shared-review", headers={"X-Share-Token": tok1})
            assert limited.status_code == 429
            assert limited.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
        finally:
            app.dependency_overrides.clear()


class TestClientReviewPostgresIntegration:
    """End-to-end PostgreSQL 18 integration tests for Task 6 security, concurrency, and regressions."""

    def test_real_db_share_review_isolation_concurrency_and_regressions(
        self,
        ephemeral_review_pg_port: int,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def _run() -> None:
            pg_pool = await asyncpg.create_pool(
                host="127.0.0.1",
                port=ephemeral_review_pg_port,
                user="postgres",
                database="postgres",
                min_size=2,
                max_size=8,
            )
            monkeypatch.setattr(db_pool_module, "_db_pool", pg_pool)
            rate_limiter = PublicReviewRateLimiter(max_requests=200, window_seconds=60)
            monkeypatch.setattr(
                client_review_service_module,
                "get_public_review_rate_limiter",
                lambda: rate_limiter,
            )
            try:
                uid_alice = uuid4()
                uid_bob = uuid4()
                async with pg_pool.acquire() as admin_conn:
                    await admin_conn.execute(
                        "INSERT INTO auth.users (id, email) VALUES ($1, $2), ($3, $4)",
                        uid_alice,
                        f"alice-{uid_alice.hex[:6]}@example.com",
                        uid_bob,
                        f"bob-{uid_bob.hex[:6]}@example.com",
                    )

                alice = DbActor.authenticated(uid_alice)
                bob = DbActor.authenticated(uid_bob)
                anon_claim_raw = "anon-claim-token-value-for-isolation"
                anon_claim_hash = hash_claim_token(anon_claim_raw)
                anon_actor = DbActor.anonymous(anon_claim_hash)

                projects_repo = ProjectsRepository(pool=pg_pool)
                runs_repo = AnalysisRunsRepository(pool=pg_pool)
                reqs_repo = RequirementsRepository(pool=pg_pool)
                clrs_repo = ClarificationsRepository(pool=pg_pool)
                briefs_repo = BriefsRepository(pool=pg_pool)
                versions_repo = BriefVersionsRepository(pool=pg_pool)
                deliverables_repo = DeliverablesRepository(pool=pg_pool)
                docs_repo = DocumentsRepository(pool=pg_pool)
                review_repo = ClientReviewRepository(pool=pg_pool)

                p_alice = await projects_repo.create_authenticated(
                    user_id=uid_alice,
                    title="Alice Portal Redesign",
                    original_text="SECRET_ORIGINAL_TEXT_ALICE",
                    project_context="INTERNAL_AGENCY_MARGIN_NOTES",
                )
                p_bob = await projects_repo.create_authenticated(
                    user_id=uid_bob,
                    title="Bob Stealth App",
                    original_text="SECRET_ORIGINAL_TEXT_BOB",
                )
                p_anon = await projects_repo.create_anonymous(
                    claim_token_hash=anon_claim_hash,
                    title="Anon No-Brief Project",
                    original_text="Anonymous draft project without brief yet.",
                )

                # Seed Alice run (old + current), clarifications, deliverables, brief v1 & v2, doc
                run_old = await runs_repo.create_run(
                    alice,
                    project_id=p_alice.id,
                    model_name="llama-3.3-70b-versatile",
                    analysis=AnalysisResponse(
                        original_request="old",
                        requirements=[
                            Requirement(
                                id="REQ-001",
                                title="Old req",
                                description="Old desc",
                                status=RequirementStatus.CONFIRMED,
                                clarification_needed=False,
                            )
                        ],
                        total_requirements=1,
                        confirmed_count=1,
                        unclear_count=0,
                        missing_count=0,
                    ),
                )
                clr_old = (
                    await clrs_repo.create_batch(
                        alice,
                        project_id=p_alice.id,
                        analysis_run_id=run_old.id,
                        questions=[
                            ClarificationQuestion(
                                id="Q-OLD",
                                question="Legacy question?",
                                priority=ClarificationPriority.LOW,
                                reason="Old run",
                            )
                        ],
                        requirement_id_by_code={},
                    )
                )[0]

                run_curr = await runs_repo.create_run(
                    alice,
                    project_id=p_alice.id,
                    model_name="llama-3.3-70b-versatile",
                    analysis=AnalysisResponse(
                        original_request="curr",
                        requirements=[
                            Requirement(
                                id="REQ-001",
                                title="SSO Support",
                                description="Support OIDC SSO.",
                                status=RequirementStatus.CONFIRMED,
                                clarification_needed=False,
                            )
                        ],
                        total_requirements=1,
                        confirmed_count=1,
                        unclear_count=0,
                        missing_count=0,
                    ),
                )
                clr_curr = (
                    await clrs_repo.create_batch(
                        alice,
                        project_id=p_alice.id,
                        analysis_run_id=run_curr.id,
                        questions=[
                            ClarificationQuestion(
                                id="Q-01",
                                question="Confirm production domain?",
                                priority=ClarificationPriority.HIGH,
                                reason="Needed for CORS allowlist",
                            )
                        ],
                        requirement_id_by_code={},
                    )
                )[0]
                brief_v1 = await briefs_repo.create_version(
                    alice,
                    project_id=p_alice.id,
                    brief=ProjectBrief(
                        title="Alice Portal v1",
                        summary="Draft summary v1",
                        objectives=["Obj 1"],
                        scope_in=["Web"],
                        scope_out=["Mobile"],
                        target_users=["Admins"],
                        constraints=["TLS"],
                        assumptions=["Cloud"],
                    ),
                    analysis_run_id=run_curr.id,
                    source_type="AI_GENERATED",
                )
                brief_v2 = await briefs_repo.create_version(
                    alice,
                    project_id=p_alice.id,
                    brief=ProjectBrief(
                        title="Alice Portal v2",
                        summary="Updated summary v2",
                        objectives=["Obj 1", "Obj 2"],
                        scope_in=["Web", "SSO"],
                        scope_out=["Mobile"],
                        target_users=["Admins", "Clients"],
                        constraints=["TLS", "SOC2"],
                        assumptions=["Cloud"],
                    ),
                    analysis_run_id=run_curr.id,
                    source_type="USER_EDITED",
                    revision_note="Added SSO objective",
                )
                await deliverables_repo.replace_active_deliverables(
                    alice,
                    project_id=p_alice.id,
                    deliverables=[
                        DeliverableItem(
                            id="DEL-001",
                            title="Deployment Runbook",
                            description="Production rollout guide.",
                        )
                    ],
                    project_brief_id=brief_v2.id,
                )
                assert brief_v1.version == 1 and brief_v2.version == 2

                # Create snapshot for brief_v2 so version history stays auditable
                project_service = ProjectPersistenceService(
                    pipeline_service=SimpleNamespace(),  # type: ignore[arg-type]
                    brief_service=SimpleNamespace(),  # type: ignore[arg-type]
                    projects_repo=projects_repo,
                    runs_repo=runs_repo,
                    requirements_repo=reqs_repo,
                    clarifications_repo=clrs_repo,
                    briefs_repo=briefs_repo,
                    brief_versions_repo=versions_repo,
                    deliverables_repo=deliverables_repo,
                    documents_repo=docs_repo,
                )
                versions_before = await project_service.list_brief_versions(
                    alice, project_id=p_alice.id
                )
                assert versions_before.total == 2

                # Seed Bob clarification to prove cross-project isolation under share token
                run_bob = await runs_repo.create_run(
                    bob,
                    project_id=p_bob.id,
                    model_name="llama-3.3-70b-versatile",
                    analysis=AnalysisResponse(
                        original_request="bob",
                        requirements=[],
                        total_requirements=0,
                        confirmed_count=0,
                        unclear_count=0,
                        missing_count=0,
                    ),
                )
                clr_bob = (
                    await clrs_repo.create_batch(
                        bob,
                        project_id=p_bob.id,
                        analysis_run_id=run_bob.id,
                        questions=[
                            ClarificationQuestion(
                                id="Q-BOB",
                                question="Bob secret question?",
                                priority=ClarificationPriority.HIGH,
                                reason="Bob only",
                            )
                        ],
                        requirement_id_by_code={},
                    )
                )[0]

                service = ClientReviewService(
                    projects_repo=projects_repo,
                    briefs_repo=briefs_repo,
                    review_repo=review_repo,
                    rate_limiter=rate_limiter,
                )

                # Brief required check on p_anon
                with pytest.raises(Exception) as exc_info:
                    await service.create_share_link(
                        anon_actor,
                        project_id=p_anon.id,
                        payload=ShareLinkCreateRequest(),
                    )
                assert getattr(exc_info.value, "status_code", None) == 409

                # Mint 2 active share links for Alice
                link1 = await service.create_share_link(
                    alice,
                    project_id=p_alice.id,
                    payload=ShareLinkCreateRequest(label="Client Lead", allow_clarifications=True),
                )
                assert link1.approval_status == "PENDING_REVIEW"
                link2 = await service.create_share_link(
                    alice,
                    project_id=p_alice.id,
                    payload=ShareLinkCreateRequest(label="Executive View", allow_clarifications=False),
                )
                tok1 = link1.share_token
                tok2 = link2.share_token
                hash1 = hash_share_token(tok1)
                hash2 = hash_share_token(tok2)

                # Verify DB stores only token_hash, never raw token
                async with pg_pool.acquire() as admin_conn:
                    hashes = await admin_conn.fetch(
                        "SELECT token_hash FROM public.project_share_links WHERE project_id = $1",
                        p_alice.id,
                    )
                    stored = {row["token_hash"] for row in hashes}
                    assert stored == {hash1, hash2}
                    assert tok1 not in stored and tok2 not in stored

                # Bob cannot see or revoke Alice share links or reviews
                with pytest.raises(Exception) as bob_list_exc:
                    await service.list_share_links(bob, project_id=p_alice.id)
                assert getattr(bob_list_exc.value, "status_code", None) == 404
                with pytest.raises(Exception) as bob_rev_exc:
                    await service.revoke_share_link(
                        bob, project_id=p_alice.id, share_link_id=link1.share_link.id
                    )
                assert getattr(bob_rev_exc.value, "status_code", None) == 404

                # Under share_transaction, direct SELECTs on sensitive tables fail closed (0 rows)
                async with share_transaction(hash1, pool=pg_pool) as sconn:
                    assert await sconn.fetch("SELECT * FROM public.projects") == []
                    assert await sconn.fetch("SELECT * FROM public.project_briefs") == []
                    assert await sconn.fetch("SELECT * FROM public.project_share_links") == []
                    assert await sconn.fetch("SELECT * FROM public.deliverables") == []
                    assert await sconn.fetch("SELECT * FROM public.users") == []

                # Claim token cannot impersonate a share token
                with pytest.raises(Exception) as claim_as_share_exc:
                    await service.get_shared_workspace(hash_claim_token(anon_claim_raw))
                assert getattr(claim_as_share_exc.value, "status_code", None) == 404

                # Public workspace via tok1 exposes sanitized title & v2 brief, hides private fields
                ws1 = await service.get_shared_workspace(hash1)
                assert ws1.project_title == "Alice Portal Redesign"
                assert ws1.approval_status == "PENDING_REVIEW"
                assert ws1.brief is not None and ws1.brief.version == 2
                dumped = ws1.model_dump_json()
                assert "SECRET_ORIGINAL_TEXT_ALICE" not in dumped
                assert "INTERNAL_AGENCY_MARGIN_NOTES" not in dumped
                assert str(p_alice.id) not in dumped
                assert [c.id for c in ws1.clarifications] == [clr_curr.id]

                # Clarification isolation: tok1 answers clr_curr; rejects clr_old & clr_bob; tok2 forbidden
                answered = await service.answer_shared_clarification(
                    hash1,
                    clarification_id=clr_curr.id,
                    payload=SharedClarificationAnswerRequest(
                        answered=True, answer="https://portal.acme.test"
                    ),
                )
                assert answered.answered is True
                assert answered.answer == "https://portal.acme.test"

                for forbidden_id in (clr_old.id, clr_bob.id):
                    with pytest.raises(Exception) as clr_exc:
                        await service.answer_shared_clarification(
                            hash1,
                            clarification_id=forbidden_id,
                            payload=SharedClarificationAnswerRequest(answered=True, answer="Hack"),
                        )
                    assert getattr(clr_exc.value, "status_code", None) == 404

                with pytest.raises(Exception) as dis_exc:
                    await service.answer_shared_clarification(
                        hash2,
                        clarification_id=clr_curr.id,
                        payload=SharedClarificationAnswerRequest(answered=True, answer="No"),
                    )
                assert getattr(dis_exc.value, "status_code", None) == 403

                # Owner immediately sees client's clarification answer
                owner_clrs = await clrs_repo.list_for_run(
                    alice, project_id=p_alice.id, analysis_run_id=run_curr.id
                )
                assert owner_clrs[0].answer == "https://portal.acme.test"

                # Submit initial CHANGES_REQUESTED + concurrent approvals on tok1 & tok2
                r_changes = await service.submit_review(
                    hash1,
                    decision="CHANGES_REQUESTED",
                    reviewer_name="Client Reviewer 1",
                    reviewer_email="client1@acme.test",
                    feedback="Clarify SLA target",
                )
                assert r_changes.approval_status == "CHANGES_REQUESTED"

                r_conc_1, r_conc_2 = await asyncio.gather(
                    service.submit_review(
                        hash1,
                        decision="APPROVED",
                        reviewer_name="Client Reviewer 1",
                        reviewer_email="client1@acme.test",
                        feedback="Looks solid now",
                    ),
                    service.submit_review(
                        hash2,
                        decision="APPROVED",
                        reviewer_name="Exec Sponsor 2",
                        reviewer_email="exec2@acme.test",
                        feedback="Executive sign-off",
                    ),
                )
                assert r_conc_1.review.brief_version == 2
                assert r_conc_2.review.brief_version == 2

                # Sibling share-link isolation: tok1 sees only its 2 reviews; tok2 sees only its 1; neither exposes email
                ws1_after = await service.get_shared_workspace(hash1)
                ws2_after = await service.get_shared_workspace(hash2)
                assert {r.reviewer_name for r in ws1_after.reviews} == {"Client Reviewer 1"}
                assert {r.reviewer_name for r in ws2_after.reviews} == {"Exec Sponsor 2"}
                assert "client1@acme.test" not in ws1_after.model_dump_json()
                assert "exec2@acme.test" not in ws2_after.model_dump_json()

                # Owner sees all 3 reviews paginated with emails and approval_status APPROVED
                owner_page_1 = await service.list_project_reviews(
                    alice, project_id=p_alice.id, limit=2, offset=0
                )
                owner_page_2 = await service.list_project_reviews(
                    alice, project_id=p_alice.id, limit=2, offset=2
                )
                assert owner_page_1.total == 3
                assert owner_page_1.approval_status == "APPROVED"
                assert owner_page_1.has_more is True
                assert owner_page_2.has_more is False
                all_owner_emails = {
                    i.reviewer_email for i in (owner_page_1.items + owner_page_2.items)
                }
                assert all_owner_emails == {"client1@acme.test", "exec2@acme.test"}

                # Brief version history remains intact (still 2 versions, not corrupted by review RPCs)
                versions_after = await project_service.list_brief_versions(
                    alice, project_id=p_alice.id
                )
                assert versions_after.total == 2

                # Revoking tok1 immediately blocks public access while preserving owner reviews
                await service.revoke_share_link(
                    alice, project_id=p_alice.id, share_link_id=link1.share_link.id
                )
                with pytest.raises(Exception) as rev_exc:
                    await service.get_shared_workspace(hash1)
                assert getattr(rev_exc.value, "status_code", None) == 404
                assert (
                    await service.list_project_reviews(alice, project_id=p_alice.id)
                ).total == 3

                # Expire tok2 directly in DB -> immediate 404
                async with pg_pool.acquire() as admin_conn:
                    await admin_conn.execute(
                        "UPDATE public.project_share_links SET created_at = now() - interval '2 days', expires_at = now() - interval '1 minute' WHERE id = $1",
                        link2.share_link.id,
                    )
                with pytest.raises(Exception) as exp_exc:
                    await service.get_shared_workspace(hash2)
                assert getattr(exp_exc.value, "status_code", None) == 404

                # Document regression coexistence: upload/delete metadata still works cleanly alongside share links
                doc = await docs_repo.create_pending(
                    alice,
                    document_id=uuid4(),
                    project_id=p_alice.id,
                    filename="notes.pdf",
                    mime_type="application/pdf",
                    file_format="PDF",
                    file_size_bytes=128,
                    storage_key=f"{p_alice.id}/notes.pdf",
                    content_sha256="a" * 64,
                )
                assert await docs_repo.delete_document(alice, p_alice.id, doc.id) is not None

                # FastAPI TestClient over real pg_pool + CORS preflight check for X-Share-Token
                async def _verify_alice(token: str) -> VerifiedJWTClaims:
                    return VerifiedJWTClaims(
                        user_id=uid_alice,
                        email="alice@example.com",
                        full_name="Alice",
                        role="authenticated",
                        session_id="sess",
                    )

                async def _sync_alice(*, user_id: UUID, email: str, full_name: str | None) -> UserRecord:
                    return UserRecord(
                        id=user_id, email=email, full_name=full_name, created_at=_now(), updated_at=_now()
                    )

                app.dependency_overrides[get_verifier_dependency] = lambda: SimpleNamespace(
                    verify_token=_verify_alice
                )
                app.dependency_overrides[get_users_repository] = lambda: SimpleNamespace(
                    sync_authenticated_user=_sync_alice
                )
                try:
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=app),
                        base_url="http://testserver",
                    ) as client:
                        preflight = await client.options(
                            "/api/v1/shared-review",
                            headers={
                                "Origin": "http://localhost:5173",
                                "Access-Control-Request-Method": "GET",
                                "Access-Control-Request-Headers": "X-Share-Token",
                            },
                        )
                        assert preflight.status_code == 200
                        assert "x-share-token" in preflight.headers.get(
                            "access-control-allow-headers", ""
                        ).lower()

                        mint_http = await client.post(
                            f"/api/v1/projects/{p_alice.id}/share-links",
                            headers={"Authorization": "Bearer ok"},
                            json={"label": "HTTP E2E"},
                        )
                        assert mint_http.status_code == 201
                        http_tok = mint_http.json()["share_token"]
                        http_ws = await client.get(
                            "/api/v1/shared-review", headers={"X-Share-Token": http_tok}
                        )
                        assert http_ws.status_code == 200
                        assert http_ws.json()["project_title"] == "Alice Portal Redesign"
                finally:
                    app.dependency_overrides.clear()
            finally:
                await pg_pool.close()

        asyncio.run(_run())

    def test_unhandled_exception_preserves_cors_headers(self) -> None:
        async def _run() -> None:
            cors_app = create_application(
                Settings(
                    database_url=None,
                    cors_allowed_origins=["https://brief-ready-blush.vercel.app"],
                )
            )

            class _ExplodingService:
                async def get_shared_workspace(self, *args: object, **kwargs: object) -> None:
                    raise RuntimeError("Unexpected low-level failure with secret=do_not_leak")

            cors_app.dependency_overrides[get_client_review_service] = lambda: _ExplodingService()
            try:
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=cors_app, raise_app_exceptions=False),
                    base_url="http://testserver",
                ) as client:
                    resp = await client.get(
                        "/api/v1/shared-review",
                        headers={
                            "Origin": "https://brief-ready-blush.vercel.app",
                            "X-Share-Token": "tok_test_cors_500_value_with_enough_length",
                        },
                    )
                    assert resp.status_code == 500
                    assert (
                        resp.headers.get("access-control-allow-origin")
                        == "https://brief-ready-blush.vercel.app"
                    )
                    body = resp.json()
                    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
                    assert "do_not_leak" not in resp.text
            finally:
                cors_app.dependency_overrides.clear()

        asyncio.run(_run())

    def test_missing_collaboration_migration_preserves_cors_and_legacy_flows(
        self,
        ephemeral_review_pg_port: int,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def _run() -> None:
            pg_pool = await asyncpg.create_pool(
                host="127.0.0.1",
                port=ephemeral_review_pg_port,
                user="postgres",
                database="postgres",
                min_size=1,
                max_size=5,
            )
            monkeypatch.setattr(db_pool_module, "_db_pool", pg_pool)
            try:
                uid_alice = uuid4()
                alice = DbActor.authenticated(uid_alice)
                async with pg_pool.acquire() as admin_conn:
                    await admin_conn.execute(
                        "DROP FUNCTION IF EXISTS public.create_shared_clarification_request(VARCHAR, TEXT, TEXT);"
                        "DROP FUNCTION IF EXISTS public.list_shared_clarification_requests();"
                        "DROP FUNCTION IF EXISTS public.create_shared_comment(VARCHAR, TEXT, UUID);"
                        "DROP FUNCTION IF EXISTS public.list_shared_comments();"
                        "DROP TABLE IF EXISTS public.client_clarification_requests CASCADE;"
                        "DROP TABLE IF EXISTS public.project_comments CASCADE;"
                    )
                    await admin_conn.execute(
                        "INSERT INTO auth.users (id, email, raw_user_meta_data) "
                        "VALUES ($1, $2, $3::jsonb)",
                        uid_alice,
                        "alice-legacy@example.com",
                        '{"full_name": "Alice Legacy"}',
                    )

                projects_repo = ProjectsRepository(pool=pg_pool)
                briefs_repo = BriefsRepository(pool=pg_pool)
                review_repo = ClientReviewRepository(pool=pg_pool)
                runs_repo = AnalysisRunsRepository(pool=pg_pool)
                rate_limiter = PublicReviewRateLimiter(
                    max_requests=200, window_seconds=60, fail_closed_on_store_error=True
                )

                p_alice = await projects_repo.create_authenticated(
                    user_id=uid_alice,
                    title="Legacy Schema Project",
                    original_text="PRIVATE_TEXT",
                )
                run_alice = await runs_repo.create_run(
                    alice,
                    project_id=p_alice.id,
                    model_name="gemini-2.5-flash",
                    analysis=AnalysisResponse(
                        original_request="legacy",
                        requirements=[],
                        total_requirements=0,
                        confirmed_count=0,
                        unclear_count=0,
                        missing_count=0,
                    ),
                )
                await briefs_repo.create_version(
                    alice,
                    project_id=p_alice.id,
                    brief=ProjectBrief(
                        title="Legacy Schema Brief v1",
                        summary="Brief still works without 20261213180000.",
                        objectives=["Verify CORS and fallback"],
                        scope_in=["Share links"],
                        scope_out=[],
                        target_users=["Clients"],
                        constraints=[],
                        assumptions=[],
                    ),
                    analysis_run_id=run_alice.id,
                    source_type="AI_GENERATED",
                )

                service = ClientReviewService(
                    projects_repo=projects_repo,
                    briefs_repo=briefs_repo,
                    review_repo=review_repo,
                    rate_limiter=rate_limiter,
                )

                cors_app = create_application(
                    Settings(
                        database_url=None,
                        cors_allowed_origins=["https://brief-ready-blush.vercel.app"],
                    )
                )

                async def _verify_token(token: str) -> VerifiedJWTClaims:
                    return VerifiedJWTClaims(
                        user_id=uid_alice,
                        email="alice-legacy@example.com",
                        full_name="Alice Legacy",
                        role="authenticated",
                        session_id="sess-alice-legacy",
                    )

                async def _sync_user(*, user_id: UUID, email: str, full_name: str | None) -> UserRecord:
                    return UserRecord(
                        id=user_id, email=email, full_name=full_name, created_at=_now(), updated_at=_now()
                    )

                cors_app.dependency_overrides[get_verifier_dependency] = lambda: SimpleNamespace(
                    verify_token=_verify_token
                )
                cors_app.dependency_overrides[get_users_repository] = lambda: SimpleNamespace(
                    sync_authenticated_user=_sync_user
                )
                cors_app.dependency_overrides[get_client_review_service] = lambda: service

                try:
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=cors_app),
                        base_url="http://testserver",
                    ) as client:
                        cors_headers = {
                            "Authorization": "Bearer alice-token",
                            "Origin": "https://brief-ready-blush.vercel.app",
                        }
                        # Invitation generation & listing keep working
                        created_link = await client.post(
                            f"/api/v1/projects/{p_alice.id}/share-links",
                            headers=cors_headers,
                            json={"label": "Legacy Link", "allow_clarifications": True},
                        )
                        assert created_link.status_code == 201
                        assert (
                            created_link.headers.get("access-control-allow-origin")
                            == "https://brief-ready-blush.vercel.app"
                        )
                        raw_token = created_link.json()["share_token"]

                        listed_links = await client.get(
                            f"/api/v1/projects/{p_alice.id}/share-links",
                            headers=cors_headers,
                        )
                        assert listed_links.status_code == 200
                        assert len(listed_links.json()["items"]) == 1

                        listed_reviews = await client.get(
                            f"/api/v1/projects/{p_alice.id}/reviews",
                            headers=cors_headers,
                        )
                        assert listed_reviews.status_code == 200

                        # Missing 20261213180000 tables return structured 503 WITH CORS headers
                        comments_resp = await client.get(
                            f"/api/v1/projects/{p_alice.id}/comments",
                            headers=cors_headers,
                        )
                        assert comments_resp.status_code == 503
                        assert (
                            comments_resp.headers.get("access-control-allow-origin")
                            == "https://brief-ready-blush.vercel.app"
                        )
                        assert comments_resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

                        creq_resp = await client.get(
                            f"/api/v1/projects/{p_alice.id}/clarification-requests",
                            headers=cors_headers,
                        )
                        assert creq_resp.status_code == 503
                        assert (
                            creq_resp.headers.get("access-control-allow-origin")
                            == "https://brief-ready-blush.vercel.app"
                        )
                        assert creq_resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

                        # Public shared workspace degrades gracefully to base brief/reviews
                        shared_ws = await client.get(
                            "/api/v1/shared-review",
                            headers={
                                "Origin": "https://brief-ready-blush.vercel.app",
                                "X-Share-Token": raw_token,
                            },
                        )
                        assert shared_ws.status_code == 200
                        assert (
                            shared_ws.headers.get("access-control-allow-origin")
                            == "https://brief-ready-blush.vercel.app"
                        )
                        ws_json = shared_ws.json()
                        assert ws_json["brief"]["title"] == "Legacy Schema Brief v1"
                        assert ws_json["comments"] == []
                        assert ws_json["clarification_requests"] == []
                finally:
                    cors_app.dependency_overrides.clear()
            finally:
                await pg_pool.close()

        asyncio.run(_run())

    def test_postgresql_comment_threads_and_client_clarification_requests_end_to_end(
        self,
        ephemeral_review_pg_port: int,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Static security hygiene check on collaboration migration
        mig_sql = CLIENT_COLLAB_MIGRATION.read_text(encoding="utf-8")
        assert "SECURITY DEFINER" in mig_sql
        assert "SET search_path = ''" in mig_sql
        assert "REVOKE ALL ON TABLE public.project_comments FROM PUBLIC, anon, authenticated;" in mig_sql
        assert "REVOKE ALL ON TABLE public.client_clarification_requests FROM PUBLIC, anon, authenticated;" in mig_sql
        assert "FOR ROLE supabase_admin" not in mig_sql

        async def _run() -> None:
            pg_pool = await asyncpg.create_pool(
                host="127.0.0.1",
                port=ephemeral_review_pg_port,
                user="postgres",
                database="postgres",
                min_size=1,
                max_size=5,
            )
            monkeypatch.setattr(db_pool_module, "_db_pool", pg_pool)
            try:
                uid_alice = uuid4()
                uid_bob = uuid4()
                alice = DbActor.authenticated(uid_alice)
                bob = DbActor.authenticated(uid_bob)

                async with pg_pool.acquire() as admin_conn:
                    await admin_conn.execute(
                        "INSERT INTO auth.users (id, email, raw_user_meta_data) "
                        "VALUES ($1, $2, $3::jsonb), ($4, $5, $6::jsonb)",
                        uid_alice,
                        "alice-collab@example.com",
                        '{"full_name": "Alice Owner"}',
                        uid_bob,
                        "bob-collab@example.com",
                        '{"full_name": "Bob Other"}',
                    )

                projects_repo = ProjectsRepository(pool=pg_pool)
                briefs_repo = BriefsRepository(pool=pg_pool)
                review_repo = ClientReviewRepository(pool=pg_pool)
                runs_repo = AnalysisRunsRepository(pool=pg_pool)
                clrs_repo = ClarificationsRepository(pool=pg_pool)
                rate_limiter = PublicReviewRateLimiter(
                    max_requests=200, window_seconds=60, fail_closed_on_store_error=True
                )

                p_alice = await projects_repo.create_authenticated(
                    user_id=uid_alice,
                    title="Collaboration Portal Project",
                    original_text="PRIVATE_ORIGINAL_REQUEST_SECRET",
                    project_context="PRIVATE_INTERNAL_CONTEXT_SECRET",
                )
                p_bob = await projects_repo.create_authenticated(
                    user_id=uid_bob,
                    title="Bob Isolated Project",
                    original_text="BOB_SECRET_TEXT",
                    project_context="BOB_SECRET_CTX",
                )
                run_alice = await runs_repo.create_run(
                    alice,
                    project_id=p_alice.id,
                    model_name="gemini-2.5-flash",
                    analysis=AnalysisResponse(
                        original_request="alice",
                        requirements=[],
                        total_requirements=0,
                        confirmed_count=0,
                        unclear_count=0,
                        missing_count=0,
                    ),
                )
                clr_alice = (
                    await clrs_repo.create_batch(
                        alice,
                        project_id=p_alice.id,
                        analysis_run_id=run_alice.id,
                        questions=[
                            ClarificationQuestion(
                                id="Q-01",
                                question="Confirm SSO requirement?",
                                priority=ClarificationPriority.HIGH,
                                reason="Security baseline",
                            )
                        ],
                        requirement_id_by_code={},
                    )
                )[0]
                await briefs_repo.create_version(
                    alice,
                    project_id=p_alice.id,
                    brief=ProjectBrief(
                        title="Collaboration Portal Brief v1",
                        summary="Initial structured scope brief.",
                        objectives=["Enable portal review"],
                        scope_in=["Review portal"],
                        scope_out=["Desktop client"],
                        target_users=["Clients"],
                        constraints=["TLS 1.3"],
                        assumptions=["Single tenant"],
                    ),
                    analysis_run_id=run_alice.id,
                    source_type="AI_GENERATED",
                )

                service = ClientReviewService(
                    projects_repo=projects_repo,
                    briefs_repo=briefs_repo,
                    review_repo=review_repo,
                    rate_limiter=rate_limiter,
                )

                # Mint 3 links for Alice:
                # link1: clarifications allowed
                # link2: clarifications disabled
                # link3: clarifications allowed (separate stakeholder for sibling isolation)
                link1 = await service.create_share_link(
                    alice,
                    project_id=p_alice.id,
                    payload=ShareLinkCreateRequest(label="Client Alpha", allow_clarifications=True),
                )
                link2 = await service.create_share_link(
                    alice,
                    project_id=p_alice.id,
                    payload=ShareLinkCreateRequest(label="Read-Only Exec", allow_clarifications=False),
                )
                link3 = await service.create_share_link(
                    alice,
                    project_id=p_alice.id,
                    payload=ShareLinkCreateRequest(label="Client Beta", allow_clarifications=True),
                )

                # Under share_transaction, direct SQL on new collaboration tables fails closed
                h1 = hash_share_token(link1.share_token)
                async with share_transaction(h1, pool=pg_pool) as sconn:
                    assert await sconn.fetch("SELECT * FROM public.project_comments") == []
                    assert (
                        await sconn.fetch("SELECT * FROM public.client_clarification_requests")
                        == []
                    )

                async def _verify_token(token: str) -> VerifiedJWTClaims:
                    if token == "bob-token":
                        return VerifiedJWTClaims(
                            user_id=uid_bob,
                            email="bob-collab@example.com",
                            full_name="Bob Other",
                            role="authenticated",
                            session_id="sess-bob",
                        )
                    return VerifiedJWTClaims(
                        user_id=uid_alice,
                        email="alice-collab@example.com",
                        full_name="Alice Owner",
                        role="authenticated",
                        session_id="sess-alice",
                    )

                async def _sync_user(*, user_id: UUID, email: str, full_name: str | None) -> UserRecord:
                    return UserRecord(
                        id=user_id, email=email, full_name=full_name, created_at=_now(), updated_at=_now()
                    )

                app.dependency_overrides[get_verifier_dependency] = lambda: SimpleNamespace(
                    verify_token=_verify_token
                )
                app.dependency_overrides[get_users_repository] = lambda: SimpleNamespace(
                    sync_authenticated_user=_sync_user
                )
                app.dependency_overrides[get_client_review_service] = lambda: service

                try:
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=app),
                        base_url="http://testserver",
                    ) as client:
                        # 1. Client posts a comment on link1
                        c1_resp = await client.post(
                            "/api/v1/shared-review/comments",
                            headers={"X-Share-Token": link1.share_token},
                            json={"author_name": "Claire", "body": "Can we phase analytics into v2?"},
                        )
                        assert c1_resp.status_code == 201
                        c1 = c1_resp.json()
                        assert c1["author_role"] == "CLIENT"
                        assert c1["author_name"] == "Claire"
                        assert "project_id" not in c1
                        assert "share_link_id" not in c1

                        # 2. Owner sees client comment with unread_client_count == 1
                        owner_comments_1 = await client.get(
                            f"/api/v1/projects/{p_alice.id}/comments",
                            headers={"Authorization": "Bearer alice-token"},
                        )
                        assert owner_comments_1.status_code == 200
                        oc_data_1 = owner_comments_1.json()
                        assert oc_data_1["unread_client_count"] == 1
                        assert len(oc_data_1["items"]) == 1
                        assert oc_data_1["items"][0]["share_link_id"] == str(link1.share_link.id)
                        assert oc_data_1["items"][0]["owner_read_at"] is None

                        # 3. Owner replies to Claire's comment; client and owner see same chronological thread
                        reply_resp = await client.post(
                            f"/api/v1/projects/{p_alice.id}/comments",
                            headers={"Authorization": "Bearer alice-token"},
                            json={
                                "parent_comment_id": c1["id"],
                                "body": "Agreed, analytics moved to Phase 2 scope.",
                            },
                        )
                        assert reply_resp.status_code == 201
                        reply = reply_resp.json()
                        assert reply["author_role"] == "OWNER"
                        assert reply["author_name"] == "Alice Owner"
                        assert reply["parent_comment_id"] == c1["id"]

                        # Mark client comments read
                        mark_resp = await client.post(
                            f"/api/v1/projects/{p_alice.id}/comments/mark-read",
                            headers={"Authorization": "Bearer alice-token"},
                            json={"share_link_id": str(link1.share_link.id)},
                        )
                        assert mark_resp.status_code == 200
                        assert mark_resp.json()["marked_count"] == 1
                        assert mark_resp.json()["unread_client_count"] == 0

                        shared_comments_1 = await client.get(
                            "/api/v1/shared-review/comments",
                            headers={"X-Share-Token": link1.share_token},
                        )
                        assert shared_comments_1.status_code == 200
                        thread = shared_comments_1.json()["items"]
                        assert [m["body"] for m in thread] == [
                            "Can we phase analytics into v2?",
                            "Agreed, analytics moved to Phase 2 scope.",
                        ]
                        assert [m["author_role"] for m in thread] == ["CLIENT", "OWNER"]
                        assert "PRIVATE_" not in shared_comments_1.text

                        # 4. Sibling link isolation & cross-project isolation for comments
                        sibling_comments = await client.get(
                            "/api/v1/shared-review/comments",
                            headers={"X-Share-Token": link2.share_token},
                        )
                        assert sibling_comments.status_code == 200
                        assert sibling_comments.json()["items"] == []

                        cross_link_reply = await client.post(
                            "/api/v1/shared-review/comments",
                            headers={"X-Share-Token": link2.share_token},
                            json={
                                "author_name": "Exec",
                                "body": "Trying to hijack parent from link 1",
                                "parent_comment_id": c1["id"],
                            },
                        )
                        assert cross_link_reply.status_code == 404

                        bob_comments = await client.get(
                            f"/api/v1/projects/{p_alice.id}/comments",
                            headers={"Authorization": "Bearer bob-token"},
                        )
                        assert bob_comments.status_code == 404
                        bob_reply = await client.post(
                            f"/api/v1/projects/{p_bob.id}/comments",
                            headers={"Authorization": "Bearer bob-token"},
                            json={"parent_comment_id": c1["id"], "body": "Cross project attack"},
                        )
                        assert bob_reply.status_code == 404

                        # 5. Client-initiated clarification request flow & disabled link enforcement
                        creq_create = await client.post(
                            "/api/v1/shared-review/clarification-requests",
                            headers={"X-Share-Token": link1.share_token},
                            json={
                                "requester_name": "Claire",
                                "question": "Does the client portal support CSV export of audit logs?",
                                "context_note": "Scope In · Reporting",
                            },
                        )
                        assert creq_create.status_code == 201
                        creq = creq_create.json()
                        assert creq["status"] == "OPEN"
                        assert creq["owner_response"] is None

                        # Disabled clarifications link2 rejects creation with 403 and returns empty list
                        disabled_create = await client.post(
                            "/api/v1/shared-review/clarification-requests",
                            headers={"X-Share-Token": link2.share_token},
                            json={"requester_name": "Exec", "question": "Should be blocked"},
                        )
                        assert disabled_create.status_code == 403
                        disabled_list = await client.get(
                            "/api/v1/shared-review/clarification-requests",
                            headers={"X-Share-Token": link2.share_token},
                        )
                        assert disabled_list.status_code == 200
                        assert disabled_list.json()["allow_clarifications"] is False
                        assert disabled_list.json()["items"] == []

                        # Defense-in-depth: direct PostgreSQL RPC rejects link2 too
                        with pytest.raises(asyncpg.RaiseError, match="CLARIFICATIONS_DISABLED"):
                            async with share_transaction(
                                hash_share_token(link2.share_token), pool=pg_pool
                            ) as dis_conn:
                                await dis_conn.fetch(
                                    "SELECT * FROM public.create_shared_clarification_request('Exec', 'Blocked RPC', NULL)"
                                )

                        # Sibling active link3 does NOT see link1's clarification request
                        link3_reqs = await client.get(
                            "/api/v1/shared-review/clarification-requests",
                            headers={"X-Share-Token": link3.share_token},
                        )
                        assert link3_reqs.status_code == 200
                        assert link3_reqs.json()["items"] == []

                        # Owner views clarification request, answers it -> client sees ANSWERED -> owner resolves -> client sees RESOLVED
                        owner_reqs = await client.get(
                            f"/api/v1/projects/{p_alice.id}/clarification-requests",
                            headers={"Authorization": "Bearer alice-token"},
                        )
                        assert owner_reqs.status_code == 200
                        assert owner_reqs.json()["open_count"] == 1
                        assert owner_reqs.json()["items"][0]["id"] == creq["id"]

                        # Bob cannot view or mutate Alice's clarification requests
                        bob_req_upd = await client.patch(
                            f"/api/v1/projects/{p_alice.id}/clarification-requests/{creq['id']}",
                            headers={"Authorization": "Bearer bob-token"},
                            json={"status": "ANSWERED", "owner_response": "Unauthorized"},
                        )
                        assert bob_req_upd.status_code == 404

                        owner_answer = await client.patch(
                            f"/api/v1/projects/{p_alice.id}/clarification-requests/{creq['id']}",
                            headers={"Authorization": "Bearer alice-token"},
                            json={
                                "status": "ANSWERED",
                                "owner_response": "Yes, CSV and JSON audit exports are included in v1.",
                            },
                        )
                        assert owner_answer.status_code == 200
                        assert owner_answer.json()["status"] == "ANSWERED"

                        client_sees_ans = await client.get(
                            "/api/v1/shared-review/clarification-requests",
                            headers={"X-Share-Token": link1.share_token},
                        )
                        assert client_sees_ans.status_code == 200
                        assert client_sees_ans.json()["items"][0]["status"] == "ANSWERED"
                        assert (
                            client_sees_ans.json()["items"][0]["owner_response"]
                            == "Yes, CSV and JSON audit exports are included in v1."
                        )

                        owner_resolve = await client.patch(
                            f"/api/v1/projects/{p_alice.id}/clarification-requests/{creq['id']}",
                            headers={"Authorization": "Bearer alice-token"},
                            json={"status": "RESOLVED"},
                        )
                        assert owner_resolve.status_code == 200
                        assert owner_resolve.json()["status"] == "RESOLVED"
                        assert owner_resolve.json()["resolved_at"] is not None

                        client_sees_resolved = await client.get(
                            "/api/v1/shared-review/clarification-requests",
                            headers={"X-Share-Token": link1.share_token},
                        )
                        assert client_sees_resolved.json()["items"][0]["status"] == "RESOLVED"

                        # 6. Existing workflows (clarification answer + request changes + approve) remain intact
                        clr_ans = await client.patch(
                            f"/api/v1/shared-review/clarifications/{clr_alice.id}",
                            headers={"X-Share-Token": link1.share_token},
                            json={"answered": True, "answer": "Okta SAML 2.0 required"},
                        )
                        assert clr_ans.status_code == 200
                        assert clr_ans.json()["answered"] is True

                        req_changes = await client.post(
                            "/api/v1/shared-review/request-changes",
                            headers={"X-Share-Token": link1.share_token},
                            json={"reviewer_name": "Claire", "feedback": "Add Okta timeline."},
                        )
                        assert req_changes.status_code == 200
                        assert req_changes.json()["approval_status"] == "CHANGES_REQUESTED"

                        approve = await client.post(
                            "/api/v1/shared-review/approve",
                            headers={"X-Share-Token": link1.share_token},
                            json={"reviewer_name": "Claire", "feedback": "Ready for kickoff!"},
                        )
                        assert approve.status_code == 200
                        assert approve.json()["approval_status"] == "APPROVED"

                        # Workspace bundle returns brief, comments, clarifications, requests, and reviews
                        full_ws = await client.get(
                            "/api/v1/shared-review",
                            headers={"X-Share-Token": link1.share_token},
                        )
                        assert full_ws.status_code == 200
                        ws_json = full_ws.json()
                        assert len(ws_json["comments"]) == 2
                        assert len(ws_json["clarification_requests"]) == 1
                        assert len(ws_json["reviews"]) == 2

                        # 7. Revoked and expired links cannot post comments or clarification requests
                        rev_resp = await client.post(
                            f"/api/v1/projects/{p_alice.id}/share-links/{link3.share_link.id}/revoke",
                            headers={"Authorization": "Bearer alice-token"},
                        )
                        assert rev_resp.status_code == 200

                        for path, body in (
                            ("/api/v1/shared-review/comments", {"author_name": "Beta", "body": "Revoked"}),
                            (
                                "/api/v1/shared-review/clarification-requests",
                                {"requester_name": "Beta", "question": "Revoked ask?"},
                            ),
                        ):
                            rev_post = await client.post(
                                path,
                                headers={"X-Share-Token": link3.share_token},
                                json=body,
                            )
                            assert rev_post.status_code == 404

                        # Force-expire link1 in DB and verify 404 on comment/clarification posts
                        async with pg_pool.acquire() as admin_conn:
                            await admin_conn.execute(
                                "UPDATE public.project_share_links SET created_at = now() - interval '2 days', expires_at = now() - interval '1 minute' WHERE id = $1",
                                link1.share_link.id,
                            )
                        for path, body in (
                            ("/api/v1/shared-review/comments", {"author_name": "Claire", "body": "Expired"}),
                            (
                                "/api/v1/shared-review/clarification-requests",
                                {"requester_name": "Claire", "question": "Expired ask?"},
                            ),
                        ):
                            exp_post = await client.post(
                                path,
                                headers={"X-Share-Token": link1.share_token},
                                json=body,
                            )
                            assert exp_post.status_code == 404
                finally:
                    app.dependency_overrides.clear()
            finally:
                await pg_pool.close()

        asyncio.run(_run())

    def test_unhandled_exception_preserves_cors_headers(self) -> None:
        async def _run() -> None:
            cors_app = create_application(
                Settings(
                    database_url=None,
                    cors_allowed_origins=["https://brief-ready-blush.vercel.app"],
                )
            )

            class _ExplodingService:
                async def get_shared_workspace(self, *args: object, **kwargs: object) -> None:
                    raise RuntimeError("Unexpected low-level failure with secret=do_not_leak")

            cors_app.dependency_overrides[get_client_review_service] = lambda: _ExplodingService()
            try:
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=cors_app, raise_app_exceptions=False),
                    base_url="http://testserver",
                ) as client:
                    resp = await client.get(
                        "/api/v1/shared-review",
                        headers={
                            "Origin": "https://brief-ready-blush.vercel.app",
                            "X-Share-Token": "tok_test_cors_500_value_with_enough_length",
                        },
                    )
                    assert resp.status_code == 500
                    assert (
                        resp.headers.get("access-control-allow-origin")
                        == "https://brief-ready-blush.vercel.app"
                    )
                    body = resp.json()
                    assert body["error"]["code"] == "INTERNAL_SERVER_ERROR"
                    assert "do_not_leak" not in resp.text
            finally:
                cors_app.dependency_overrides.clear()

        asyncio.run(_run())

    def test_missing_collaboration_migration_preserves_cors_and_legacy_flows(
        self,
        ephemeral_review_pg_port: int,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def _run() -> None:
            pg_pool = await asyncpg.create_pool(
                host="127.0.0.1",
                port=ephemeral_review_pg_port,
                user="postgres",
                database="postgres",
                min_size=1,
                max_size=5,
            )
            monkeypatch.setattr(db_pool_module, "_db_pool", pg_pool)
            try:
                uid_alice = uuid4()
                alice = DbActor.authenticated(uid_alice)
                async with pg_pool.acquire() as admin_conn:
                    await admin_conn.execute(
                        "DROP FUNCTION IF EXISTS public.create_shared_clarification_request(VARCHAR, TEXT, TEXT);"
                        "DROP FUNCTION IF EXISTS public.list_shared_clarification_requests();"
                        "DROP FUNCTION IF EXISTS public.create_shared_comment(VARCHAR, TEXT, UUID);"
                        "DROP FUNCTION IF EXISTS public.list_shared_comments();"
                        "DROP TABLE IF EXISTS public.client_clarification_requests CASCADE;"
                        "DROP TABLE IF EXISTS public.project_comments CASCADE;"
                    )
                    await admin_conn.execute(
                        "INSERT INTO auth.users (id, email, raw_user_meta_data) "
                        "VALUES ($1, $2, $3::jsonb)",
                        uid_alice,
                        "alice-legacy@example.com",
                        '{"full_name": "Alice Legacy"}',
                    )

                projects_repo = ProjectsRepository(pool=pg_pool)
                briefs_repo = BriefsRepository(pool=pg_pool)
                review_repo = ClientReviewRepository(pool=pg_pool)
                runs_repo = AnalysisRunsRepository(pool=pg_pool)
                rate_limiter = PublicReviewRateLimiter(
                    max_requests=200, window_seconds=60, fail_closed_on_store_error=True
                )

                p_alice = await projects_repo.create_authenticated(
                    user_id=uid_alice,
                    title="Legacy Schema Project",
                    original_text="PRIVATE_TEXT",
                )
                run_alice = await runs_repo.create_run(
                    alice,
                    project_id=p_alice.id,
                    model_name="gemini-2.5-flash",
                    analysis=AnalysisResponse(
                        original_request="legacy",
                        requirements=[],
                        total_requirements=0,
                        confirmed_count=0,
                        unclear_count=0,
                        missing_count=0,
                    ),
                )
                await briefs_repo.create_version(
                    alice,
                    project_id=p_alice.id,
                    brief=ProjectBrief(
                        title="Legacy Schema Brief v1",
                        summary="Brief still works without 20261213180000.",
                        objectives=["Verify CORS and fallback"],
                        scope_in=["Share links"],
                        scope_out=[],
                        target_users=["Clients"],
                        constraints=[],
                        assumptions=[],
                    ),
                    analysis_run_id=run_alice.id,
                    source_type="AI_GENERATED",
                )

                service = ClientReviewService(
                    projects_repo=projects_repo,
                    briefs_repo=briefs_repo,
                    review_repo=review_repo,
                    rate_limiter=rate_limiter,
                )

                cors_app = create_application(
                    Settings(
                        database_url=None,
                        cors_allowed_origins=["https://brief-ready-blush.vercel.app"],
                    )
                )

                async def _verify_token(token: str) -> VerifiedJWTClaims:
                    return VerifiedJWTClaims(
                        user_id=uid_alice,
                        email="alice-legacy@example.com",
                        full_name="Alice Legacy",
                        role="authenticated",
                        session_id="sess-alice-legacy",
                    )

                async def _sync_user(*, user_id: UUID, email: str, full_name: str | None) -> UserRecord:
                    return UserRecord(
                        id=user_id, email=email, full_name=full_name, created_at=_now(), updated_at=_now()
                    )

                cors_app.dependency_overrides[get_verifier_dependency] = lambda: SimpleNamespace(
                    verify_token=_verify_token
                )
                cors_app.dependency_overrides[get_users_repository] = lambda: SimpleNamespace(
                    sync_authenticated_user=_sync_user
                )
                cors_app.dependency_overrides[get_client_review_service] = lambda: service

                try:
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=cors_app),
                        base_url="http://testserver",
                    ) as client:
                        cors_headers = {
                            "Authorization": "Bearer alice-token",
                            "Origin": "https://brief-ready-blush.vercel.app",
                        }
                        # Invitation generation & listing keep working
                        created_link = await client.post(
                            f"/api/v1/projects/{p_alice.id}/share-links",
                            headers=cors_headers,
                            json={"label": "Legacy Link", "allow_clarifications": True},
                        )
                        assert created_link.status_code == 201
                        assert (
                            created_link.headers.get("access-control-allow-origin")
                            == "https://brief-ready-blush.vercel.app"
                        )
                        raw_token = created_link.json()["share_token"]

                        listed_links = await client.get(
                            f"/api/v1/projects/{p_alice.id}/share-links",
                            headers=cors_headers,
                        )
                        assert listed_links.status_code == 200
                        assert len(listed_links.json()["items"]) == 1

                        listed_reviews = await client.get(
                            f"/api/v1/projects/{p_alice.id}/reviews",
                            headers=cors_headers,
                        )
                        assert listed_reviews.status_code == 200

                        # Missing 20261213180000 tables return structured 503 WITH CORS headers
                        comments_resp = await client.get(
                            f"/api/v1/projects/{p_alice.id}/comments",
                            headers=cors_headers,
                        )
                        assert comments_resp.status_code == 503
                        assert (
                            comments_resp.headers.get("access-control-allow-origin")
                            == "https://brief-ready-blush.vercel.app"
                        )
                        assert comments_resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

                        creq_resp = await client.get(
                            f"/api/v1/projects/{p_alice.id}/clarification-requests",
                            headers=cors_headers,
                        )
                        assert creq_resp.status_code == 503
                        assert (
                            creq_resp.headers.get("access-control-allow-origin")
                            == "https://brief-ready-blush.vercel.app"
                        )
                        assert creq_resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"

                        # Public shared workspace degrades gracefully to base brief/reviews
                        shared_ws = await client.get(
                            "/api/v1/shared-review",
                            headers={
                                "Origin": "https://brief-ready-blush.vercel.app",
                                "X-Share-Token": raw_token,
                            },
                        )
                        assert shared_ws.status_code == 200
                        assert (
                            shared_ws.headers.get("access-control-allow-origin")
                            == "https://brief-ready-blush.vercel.app"
                        )
                        ws_json = shared_ws.json()
                        assert ws_json["brief"]["title"] == "Legacy Schema Brief v1"
                        assert ws_json["comments"] == []
                        assert ws_json["clarification_requests"] == []
                finally:
                    cors_app.dependency_overrides.clear()
            finally:
                await pg_pool.close()

        asyncio.run(_run())
