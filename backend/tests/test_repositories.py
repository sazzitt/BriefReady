"""Offline mocked unit tests for BriefReady repositories and FastAPI auth dependencies."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import pytest

from app.api.dependencies import (
    extract_bearer_token,
    extract_claim_token_hash,
    get_actor_context,
    get_current_user,
    get_optional_actor_context,
)
from app.core.auth import VerifiedJWTClaims
from app.core.exceptions import ConflictError, NotFoundError, UnauthorizedError
from app.db.context import APP_ROLE, hash_claim_token
from app.repositories import (
    AnalysisRunsRepository,
    BriefsRepository,
    ClarificationsRepository,
    DbActor,
    DeliverablesRepository,
    ProjectsRepository,
    RequirementsRepository,
    UsersRepository,
)
from app.schemas.analysis import AnalysisResponse
from app.schemas.output_models import (
    ClarificationPriority,
    ClarificationQuestion,
    DeliverableItem,
    ProjectBrief,
)
from app.schemas.requirement import Requirement, RequirementStatus


class FakeUniqueViolationError(asyncpg.UniqueViolationError):
    """Minimal UniqueViolationError stub for testing 23505 handling."""


class FakeAsyncpgConnection:
    """Mock asyncpg connection queueing deterministic responses and recording SQL."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, tuple[Any, ...]]] = []
        self.tx_started = 0
        self.tx_committed = 0
        self.tx_rolled_back = 0
        self.execute_results: list[Any] = []
        self.fetch_results: list[Any] = []
        self.fetchrow_results: list[Any] = []
        self.fetchval_results: list[Any] = []

    @asynccontextmanager
    async def transaction(self):
        self.tx_started += 1
        try:
            yield self
        except Exception:
            self.tx_rolled_back += 1
            raise
        else:
            self.tx_committed += 1

    async def execute(self, query: str, *args: object) -> str:
        self.calls.append(("execute", query.strip(), args))
        if self.execute_results:
            nxt = self.execute_results.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt
        return "OK"

    async def fetch(self, query: str, *args: object) -> list[dict[str, Any]]:
        self.calls.append(("fetch", query.strip(), args))
        if self.fetch_results:
            nxt = self.fetch_results.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt
        return []

    async def fetchrow(self, query: str, *args: object) -> dict[str, Any] | None:
        self.calls.append(("fetchrow", query.strip(), args))
        if self.fetchrow_results:
            nxt = self.fetchrow_results.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt
        return None

    async def fetchval(self, query: str, *args: object) -> Any:
        self.calls.append(("fetchval", query.strip(), args))
        if self.fetchval_results:
            nxt = self.fetchval_results.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt
        return None


class FakeAsyncpgPool:
    """Fake pool exposing a single FakeAsyncpgConnection."""

    def __init__(self, conn: FakeAsyncpgConnection) -> None:
        self.conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self.conn


def _ts() -> datetime:
    return datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)


def _assert_rls_context(
    conn: FakeAsyncpgConnection, *, uid: str, claim_hash: str
) -> None:
    assert conn.tx_started >= 1
    assert conn.calls[0] == ("execute", f"SET LOCAL ROLE {APP_ROLE}", ())
    assert conn.calls[1] == (
        "execute",
        "SELECT pg_catalog.set_config('app.actor_user_id', $1, true), "
        "pg_catalog.set_config('app.claim_token_hash', $2, true)",
        (uid, claim_hash),
    )


class TestUsersRepository:
    """Tests for public.users defensive sync and conflict handling."""

    @pytest.mark.anyio
    async def test_sync_authenticated_user_sets_rls_and_normalizes_fields(self) -> None:
        conn = FakeAsyncpgConnection()
        uid = uuid4()
        now = _ts()
        conn.fetchrow_results.append(
            {
                "id": uid,
                "email": "user@example.com",
                "full_name": "Jane Doe",
                "created_at": now,
                "updated_at": now,
            }
        )
        repo = UsersRepository(pool=FakeAsyncpgPool(conn))  # type: ignore[arg-type]

        record = await repo.sync_authenticated_user(
            user_id=uid,
            email="  user@example.com ",
            full_name="  Jane Doe  ",
        )

        _assert_rls_context(conn, uid=str(uid), claim_hash="")
        assert conn.tx_committed == 1
        assert record.id == uid
        assert record.email == "user@example.com"
        assert record.full_name == "Jane Doe"

    @pytest.mark.anyio
    async def test_sync_authenticated_user_handles_noop_returning_none(self) -> None:
        conn = FakeAsyncpgConnection()
        uid = uuid4()
        now = _ts()
        conn.fetchrow_results.extend(
            [
                None,
                {
                    "id": uid,
                    "email": "user@example.com",
                    "full_name": None,
                    "created_at": now,
                    "updated_at": now,
                },
            ]
        )
        repo = UsersRepository(pool=FakeAsyncpgPool(conn))  # type: ignore[arg-type]

        record = await repo.sync_authenticated_user(user_id=uid, email="user@example.com")
        assert record.id == uid
        assert conn.tx_committed == 1

    @pytest.mark.anyio
    async def test_sync_authenticated_user_raises_conflict_on_23505(self) -> None:
        conn = FakeAsyncpgConnection()
        uid = uuid4()
        conn.fetchrow_results.append(FakeUniqueViolationError("duplicate email"))
        repo = UsersRepository(pool=FakeAsyncpgPool(conn))  # type: ignore[arg-type]

        with pytest.raises(ConflictError, match="already associated"):
            await repo.sync_authenticated_user(user_id=uid, email="dup@example.com")
        assert conn.tx_rolled_back == 1


class TestProjectsRepository:
    """Tests for authenticated/anonymous project CRUD and claiming."""

    @pytest.mark.anyio
    async def test_create_anonymous_and_claim_transition(self) -> None:
        conn = FakeAsyncpgConnection()
        pid = uuid4()
        uid = uuid4()
        now = _ts()
        claim_hash = hash_claim_token("secret-claim-token")

        conn.fetchrow_results.append(
            {
                "id": pid,
                "user_id": None,
                "claim_expires_at": now,
                "title": "Portal MVP",
                "original_text": "Need login and docs.",
                "project_context": None,
                "status": "DRAFT",
                "created_at": now,
                "updated_at": now,
            }
        )
        repo = ProjectsRepository(pool=FakeAsyncpgPool(conn))  # type: ignore[arg-type]
        created = await repo.create_anonymous(
            claim_token_hash=claim_hash,
            title="  Portal MVP  ",
            original_text="Need login and docs.",
        )
        _assert_rls_context(conn, uid="", claim_hash=claim_hash)
        assert created.user_id is None
        assert not hasattr(created, "claim_token_hash")

        claim_conn = FakeAsyncpgConnection()
        claim_conn.fetchval_results.append(pid)
        claim_repo = ProjectsRepository(pool=FakeAsyncpgPool(claim_conn))  # type: ignore[arg-type]
        claimed_id = await claim_repo.claim_anonymous_project(
            user_id=uid,
            claim_token_hash=claim_hash,
            project_id=pid,
        )
        _assert_rls_context(claim_conn, uid=str(uid), claim_hash=claim_hash)
        assert claimed_id == pid

    @pytest.mark.anyio
    async def test_update_fields_only_updates_permitted_columns(self) -> None:
        conn = FakeAsyncpgConnection()
        pid = uuid4()
        uid = uuid4()
        now = _ts()
        conn.fetchrow_results.append(
            {
                "id": pid,
                "user_id": uid,
                "claim_expires_at": None,
                "title": "Renamed",
                "original_text": "Body",
                "project_context": "Agency",
                "status": "ANALYZED",
                "created_at": now,
                "updated_at": now,
            }
        )
        repo = ProjectsRepository(pool=FakeAsyncpgPool(conn))  # type: ignore[arg-type]
        updated = await repo.update_fields(
            DbActor.authenticated(uid),
            pid,
            title="Renamed",
            status="ANALYZED",
        )
        assert updated is not None and updated.status == "ANALYZED"
        sql_text = conn.calls[2][1]
        set_clause = sql_text.split("RETURNING", 1)[0]
        assert "user_id" not in set_clause
        assert "claim_token_hash" not in sql_text
        assert "claim_expires_at" not in set_clause


class TestArtifactRepositories:
    """Tests for analysis_runs, requirements, clarifications, briefs, and deliverables."""

    @pytest.mark.anyio
    async def test_analysis_run_and_requirements_batch(self) -> None:
        conn = FakeAsyncpgConnection()
        pid = uuid4()
        uid = uuid4()
        run_id = uuid4()
        req_uuid = uuid4()
        now = _ts()

        analysis = AnalysisResponse(
            original_request="Build a login page.",
            requirements=[
                Requirement(
                    id="REQ-001",
                    title="Login",
                    description="Email login.",
                    status=RequirementStatus.CONFIRMED,
                    source_text="login page",
                    clarification_needed=False,
                )
            ],
            total_requirements=1,
            confirmed_count=1,
            unclear_count=0,
            missing_count=0,
        )

        # lock_project -> next_version -> update is_current -> insert run
        conn.fetchrow_results.append({"id": pid})
        conn.fetchval_results.append(2)
        conn.fetchrow_results.append(
            {
                "id": run_id,
                "project_id": pid,
                "version": 2,
                "model_name": "openai/gpt-oss-120b",
                "total_requirements": 1,
                "confirmed_count": 1,
                "unclear_count": 0,
                "missing_count": 0,
                "response_snapshot": json.dumps(analysis.model_dump(mode="json")),
                "is_current": True,
                "created_at": now,
                "updated_at": now,
            }
        )
        runs_repo = AnalysisRunsRepository(pool=FakeAsyncpgPool(conn))  # type: ignore[arg-type]
        run_record = await runs_repo.create_run(
            DbActor.authenticated(uid),
            project_id=pid,
            model_name="openai/gpt-oss-120b",
            analysis=analysis,
        )
        _assert_rls_context(conn, uid=str(uid), claim_hash="")
        assert run_record.version == 2
        assert run_record.to_schema().total_requirements == 1

        # Requirements batch reusing existing connection
        req_conn = FakeAsyncpgConnection()
        req_conn.fetchrow_results.append(
            {
                "id": req_uuid,
                "project_id": pid,
                "analysis_run_id": run_id,
                "req_code": "REQ-001",
                "title": "Login",
                "description": "Email login.",
                "status": "CONFIRMED",
                "source_text": "login page",
                "clarification_needed": False,
                "display_order": 0,
                "created_at": now,
                "updated_at": now,
            }
        )
        reqs_repo = RequirementsRepository()
        req_records = await reqs_repo.create_batch(
            DbActor.authenticated(uid),
            project_id=pid,
            analysis_run_id=run_id,
            requirements=analysis.requirements,
            connection=req_conn,  # type: ignore[arg-type]
        )
        assert len(req_records) == 1
        assert req_records[0].to_schema().id == "REQ-001"
        # Reused connection does not emit redundant SET LOCAL ROLE
        assert req_conn.tx_started == 0

    @pytest.mark.anyio
    async def test_analysis_run_missing_project_raises_not_found(self) -> None:
        conn = FakeAsyncpgConnection()
        conn.fetchrow_results.append(None)
        repo = AnalysisRunsRepository(pool=FakeAsyncpgPool(conn))  # type: ignore[arg-type]
        analysis = AnalysisResponse(
            original_request="Req",
            requirements=[],
            total_requirements=0,
            confirmed_count=0,
            unclear_count=0,
            missing_count=0,
        )
        with pytest.raises(NotFoundError, match="Project not found"):
            await repo.create_run(
                DbActor.authenticated(uuid4()),
                project_id=uuid4(),
                model_name="openai/gpt-oss-120b",
                analysis=analysis,
            )
        assert conn.tx_rolled_back == 1

    @pytest.mark.anyio
    async def test_clarifications_batch_and_answer_update(self) -> None:
        conn = FakeAsyncpgConnection()
        pid = uuid4()
        uid = uuid4()
        run_id = uuid4()
        req_uuid = uuid4()
        clr_uuid = uuid4()
        now = _ts()

        conn.fetchrow_results.append(
            {
                "id": clr_uuid,
                "project_id": pid,
                "analysis_run_id": run_id,
                "question_code": "CLR-001",
                "question": "What is the launch date?",
                "priority": "HIGH",
                "reason": "Defines schedule.",
                "answered": False,
                "answer": None,
                "answered_at": None,
                "display_order": 0,
                "created_at": now,
                "updated_at": now,
            }
        )
        repo = ClarificationsRepository(pool=FakeAsyncpgPool(conn))  # type: ignore[arg-type]
        questions = [
            ClarificationQuestion(
                id="CLR-001",
                question="What is the launch date?",
                priority=ClarificationPriority.HIGH,
                reason="Defines schedule.",
                related_requirement_ids=["REQ-002"],
            )
        ]
        created = await repo.create_batch(
            DbActor.authenticated(uid),
            project_id=pid,
            analysis_run_id=run_id,
            questions=questions,
            requirement_id_by_code={"REQ-002": req_uuid},
        )
        _assert_rls_context(conn, uid=str(uid), claim_hash="")
        assert created[0].related_requirement_ids == ["REQ-002"]

        update_conn = FakeAsyncpgConnection()
        update_conn.fetchrow_results.append(
            {
                "id": clr_uuid,
                "project_id": pid,
                "analysis_run_id": run_id,
                "question_code": "CLR-001",
                "question": "What is the launch date?",
                "priority": "HIGH",
                "reason": "Defines schedule.",
                "answered": True,
                "answer": "March 15",
                "answered_at": now,
                "display_order": 0,
                "created_at": now,
                "updated_at": now,
            }
        )
        update_conn.fetch_results.append(
            [{"clarification_id": clr_uuid, "req_code": "REQ-002"}]
        )
        update_repo = ClarificationsRepository(pool=FakeAsyncpgPool(update_conn))  # type: ignore[arg-type]
        updated = await update_repo.update_answer(
            DbActor.authenticated(uid),
            project_id=pid,
            clarification_id=clr_uuid,
            answered=True,
            answer="  March 15  ",
        )
        assert updated is not None
        assert updated.answered is True
        assert updated.answer == "March 15"
        assert updated.to_schema().related_requirement_ids == ["REQ-002"]

    @pytest.mark.anyio
    async def test_briefs_version_rotation_and_deliverables_toggle(self) -> None:
        conn = FakeAsyncpgConnection()
        pid = uuid4()
        uid = uuid4()
        brief_id = uuid4()
        now = _ts()

        conn.fetchrow_results.append({"id": pid})
        conn.fetchval_results.append(1)
        conn.fetchrow_results.append(
            {
                "id": brief_id,
                "project_id": pid,
                "analysis_run_id": None,
                "version": 1,
                "is_current": True,
                "source_type": "USER_EDITED",
                "title": "MVP Brief",
                "summary": "Core summary.",
                "objectives": json.dumps(["Launch MVP"]),
                "scope_in": json.dumps(["Auth"]),
                "scope_out": json.dumps([]),
                "target_users": json.dumps(["Clients"]),
                "constraints": json.dumps([]),
                "assumptions": json.dumps([]),
                "created_at": now,
                "updated_at": now,
            }
        )
        brief_repo = BriefsRepository(pool=FakeAsyncpgPool(conn))  # type: ignore[arg-type]
        brief_record = await brief_repo.create_version(
            DbActor.authenticated(uid),
            project_id=pid,
            brief=ProjectBrief(
                title="MVP Brief",
                summary="Core summary.",
                objectives=["Launch MVP"],
                scope_in=["Auth"],
                target_users=["Clients"],
            ),
            source_type="USER_EDITED",
        )
        assert brief_record.version == 1
        assert brief_record.to_schema().scope_in == ["Auth"]

        del_conn = FakeAsyncpgConnection()
        del_id = uuid4()
        req_uuid = uuid4()
        del_conn.fetchrow_results.extend(
            [
                {"id": pid},
                {
                    "id": del_id,
                    "project_id": pid,
                    "project_brief_id": brief_id,
                    "deliverable_code": "DEL-001",
                    "title": "Auth Module",
                    "description": "Build auth.",
                    "category": "Backend",
                    "completed": False,
                    "completed_at": None,
                    "is_active": True,
                    "display_order": 0,
                    "created_at": now,
                    "updated_at": now,
                },
            ]
        )
        del_repo = DeliverablesRepository(pool=FakeAsyncpgPool(del_conn))  # type: ignore[arg-type]
        items = await del_repo.replace_active_deliverables(
            DbActor.authenticated(uid),
            project_id=pid,
            project_brief_id=brief_id,
            deliverables=[
                DeliverableItem(
                    id="DEL-001",
                    title="Auth Module",
                    description="Build auth.",
                    category="Backend",
                    completed=False,
                    related_requirement_ids=["REQ-001"],
                )
            ],
            requirement_id_by_code={"REQ-001": req_uuid},
        )
        assert len(items) == 1
        assert items[0].to_schema().id == "DEL-001"


class TestAuthDependencies:
    """Tests for FastAPI Bearer + X-Claim-Token dependencies."""

    def test_extract_headers(self) -> None:
        assert extract_bearer_token(None) is None
        assert extract_bearer_token("   ") is None
        assert extract_bearer_token("Bearer abc.def.ghi") == "abc.def.ghi"
        with pytest.raises(UnauthorizedError):
            extract_bearer_token("Basic xyz")
        assert extract_claim_token_hash("  ") is None
        assert len(extract_claim_token_hash("raw-token") or "") == 64

    @pytest.mark.anyio
    async def test_get_current_user_and_actor_context(self) -> None:
        uid = uuid4()
        now = _ts()

        class _FakeVerifier:
            async def verify_token(self, token: str) -> VerifiedJWTClaims:
                assert token == "valid-jwt"
                return VerifiedJWTClaims(
                    user_id=uid,
                    email="alex@example.com",
                    full_name="Alex",
                )

        class _FakeUsersRepo:
            async def sync_authenticated_user(
                self, *, user_id: UUID, email: str | None, full_name: str | None = None
            ):
                from app.repositories.models import UserRecord

                return UserRecord(
                    id=user_id,
                    email=email or "",
                    full_name=full_name,
                    created_at=now,
                    updated_at=now,
                )

        caller = await get_current_user(
            authorization="Bearer valid-jwt",
            verifier=_FakeVerifier(),  # type: ignore[arg-type]
            users_repo=_FakeUsersRepo(),  # type: ignore[arg-type]
        )
        assert caller.user.id == uid

        anon_ctx = await get_optional_actor_context(
            authorization=None,
            x_claim_token="my-secret-claim-token",
            verifier=_FakeVerifier(),  # type: ignore[arg-type]
            users_repo=_FakeUsersRepo(),  # type: ignore[arg-type]
        )
        assert anon_ctx.is_authenticated is False
        assert anon_ctx.actor.claim_token_hash == hash_claim_token("my-secret-claim-token")

        with pytest.raises(UnauthorizedError):
            await get_actor_context(
                await get_optional_actor_context(
                    authorization=None,
                    x_claim_token=None,
                    verifier=_FakeVerifier(),  # type: ignore[arg-type]
                    users_repo=_FakeUsersRepo(),  # type: ignore[arg-type]
                )
            )
