"""Offline and real PostgreSQL integration tests for Task 2 Brief Version History."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import socket
import subprocess
import tempfile
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import asyncpg
import pytest

from app.core.exceptions import AIProviderError, AppException
from app.db import pool as db_pool_module
from app.repositories import (
    AnalysisRunsRepository,
    BriefsRepository,
    BriefVersionsRepository,
    ClarificationsRepository,
    DbActor,
    DeliverablesRepository,
    ProjectsRepository,
    RequirementsRepository,
)
from app.schemas.analysis import AnalysisResponse
from app.schemas.generation import BriefReadyPipelineResponse
from app.schemas.output_models import (
    ClarificationPriority,
    ClarificationQuestion,
    DeliverableItem,
    ProjectBrief,
)
from app.schemas.persistence import (
    BriefRestoreRequest,
    BriefUpdateRequest,
    ClarificationAnswerRequest,
)
from app.schemas.requirement import ClientRequest, Requirement, RequirementStatus
from app.services.brief_diff_service import (
    are_briefs_equivalent,
    compare_brief_versions,
    compute_version_content_hash,
)
from app.services.project_service import ProjectPersistenceService
from tests.test_projects_api import projects_client  # noqa: F401
from tests.test_security_migration import (
    INITIAL_MIGRATION,
    ROUND3_MIGRATION,
    SECURITY_MIGRATION,
    _find_local_postgres_bin,
    _strip_comments_and_bodies,
    _strip_sql_comments,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"
VERSION_HISTORY_MIGRATION = MIGRATIONS_DIR / "20261212160000_brief_version_history.sql"


def _load_vh_sql() -> str:
    assert VERSION_HISTORY_MIGRATION.is_file(), f"Missing migration: {VERSION_HISTORY_MIGRATION}"
    return VERSION_HISTORY_MIGRATION.read_text(encoding="utf-8")


class TestBriefVersionMigrationOffline:
    """Static validation for 20261212160000_brief_version_history.sql."""

    def test_filename_ordering_and_transaction_envelope(self) -> None:
        assert re.fullmatch(
            r"\d{14}_brief_version_history\.sql", VERSION_HISTORY_MIGRATION.name
        )
        round3_ts = int(ROUND3_MIGRATION.name.split("_", 1)[0])
        vh_ts = int(VERSION_HISTORY_MIGRATION.name.split("_", 1)[0])
        assert vh_ts > round3_ts

        sql = _strip_sql_comments(_load_vh_sql())
        assert "BEGIN;" in sql
        assert "COMMIT;" in sql
        assert sql.index("BEGIN;") < sql.index("COMMIT;")
        assert sql.count("$$") % 2 == 0
        stripped = _strip_comments_and_bodies(_load_vh_sql())
        assert stripped.count("(") == stripped.count(")")

    def test_table_constraints_indexes_grants_and_rls(self) -> None:
        sql = _strip_sql_comments(_load_vh_sql())
        normalized = " ".join(sql.split())

        for fragment in (
            "CREATE TABLE public.project_brief_versions (",
            "project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE CASCADE",
            "FOREIGN KEY (project_id, project_brief_id, version_number) REFERENCES public.project_briefs(project_id, id, version) ON DELETE CASCADE",
            "FOREIGN KEY (project_id, analysis_run_id) REFERENCES public.analysis_runs(project_id, id) ON DELETE SET NULL (analysis_run_id)",
            "UNIQUE (project_id, version_number)",
            "UNIQUE (project_id, project_brief_id)",
            "CREATE INDEX idx_project_brief_versions_project_version ON public.project_brief_versions (project_id, version_number DESC);",
            "CREATE INDEX idx_project_brief_versions_brief ON public.project_brief_versions (project_brief_id);",
            "CREATE INDEX idx_project_brief_versions_project_created ON public.project_brief_versions (project_id, created_at DESC);",
            "REVOKE ALL ON TABLE public.project_brief_versions FROM PUBLIC, anon, authenticated;",
            "GRANT SELECT, INSERT ON public.project_brief_versions TO briefready_app;",
            "ALTER TABLE public.project_brief_versions ENABLE ROW LEVEL SECURITY;",
            "CREATE OR REPLACE FUNCTION public.prevent_project_brief_version_snapshot_overwrite()",
            "CREATE TRIGGER trg_project_brief_versions_01_immutable BEFORE UPDATE ON public.project_brief_versions",
            "pg_catalog.sha256",
        ):
            assert fragment in normalized, f"Missing SQL fragment: {fragment}"

        assert "GRANT UPDATE ON public.project_brief_versions" not in normalized
        assert "GRANT DELETE ON public.project_brief_versions" not in normalized
        assert "TO anon" not in normalized
        assert "pg_catalog.digest" not in normalized


class TestBriefVersionDiffUnit:
    """Unit tests for canonical hashing and structured comparison."""

    def test_equivalence_and_hash_normalize_whitespace(self) -> None:
        b1 = ProjectBrief(
            title="  Portal   V1 ",
            summary="Build   portal.",
            objectives=["Login   flow"],
            scope_in=["Auth"],
        )
        b2 = ProjectBrief(
            title="Portal V1",
            summary="Build portal.",
            objectives=["Login flow"],
            scope_in=["Auth"],
        )
        assert are_briefs_equivalent(b1, b2) is True
        assert compute_version_content_hash(brief=b1) == compute_version_content_hash(brief=b2)

    def test_structured_diff_identifies_added_removed_and_modified_fields_and_artifacts(self) -> None:
        from app.repositories.models import ProjectBriefVersionRecord

        pid = uuid4()
        now = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
        rec1 = ProjectBriefVersionRecord(
            id=uuid4(),
            project_id=pid,
            project_brief_id=uuid4(),
            analysis_run_id=None,
            version_number=1,
            change_source="AI_GENERATED",
            change_reason="Initial brief",
            restored_from_version=None,
            content_hash="a" * 64,
            brief_snapshot={
                "title": "Portal v1",
                "summary": "Initial summary",
                "objectives": ["Launch by May", "Keep costs low"],
                "scope_in": ["Email login"],
                "scope_out": [],
                "target_users": ["Agency clients"],
                "constraints": [],
                "assumptions": ["Legacy assumption"],
            },
            requirements_snapshot=[
                {
                    "id": "REQ-001",
                    "title": "Email Login",
                    "description": "Email/password auth",
                    "status": "CONFIRMED",
                    "source_text": "email login",
                    "clarification_needed": False,
                },
                {
                    "id": "REQ-002",
                    "title": "Launch Window",
                    "description": "Launch timeline unclear",
                    "status": "UNCLEAR",
                    "source_text": "soon",
                    "clarification_needed": True,
                },
            ],
            clarifications_snapshot=[
                {
                    "id": "CLR-001",
                    "question": "Target launch date?",
                    "priority": "HIGH",
                    "reason": "Milestones",
                    "related_requirement_ids": ["REQ-002"],
                    "answered": False,
                    "answer": None,
                }
            ],
            deliverables_snapshot=[
                {
                    "id": "DEL-001",
                    "title": "Auth Module",
                    "description": "Build auth",
                    "category": "Backend",
                    "completed": False,
                    "related_requirement_ids": ["REQ-001"],
                }
            ],
            created_at=now,
        )
        rec2 = ProjectBriefVersionRecord(
            id=uuid4(),
            project_id=pid,
            project_brief_id=uuid4(),
            analysis_run_id=None,
            version_number=2,
            change_source="CLARIFICATION_SYNC",
            change_reason="Updated from Q&A",
            restored_from_version=None,
            content_hash="b" * 64,
            brief_snapshot={
                "title": "Portal v2",
                "summary": "Initial summary",
                "objectives": ["Launch by May 15", "Automate reporting"],
                "scope_in": ["Email login", "PDF export"],
                "scope_out": ["Mobile native app"],
                "target_users": ["Agency clients"],
                "constraints": ["Launch by May 15"],
                "assumptions": [],
            },
            requirements_snapshot=[
                {
                    "id": "REQ-001",
                    "title": "Email Login",
                    "description": "Email/password auth",
                    "status": "CONFIRMED",
                    "source_text": "email login",
                    "clarification_needed": False,
                },
                {
                    "id": "REQ-003",
                    "title": "PDF Export",
                    "description": "Export brief as PDF",
                    "status": "CONFIRMED",
                    "source_text": "export PDF",
                    "clarification_needed": False,
                },
            ],
            clarifications_snapshot=[
                {
                    "id": "CLR-001",
                    "question": "Target launch date?",
                    "priority": "HIGH",
                    "reason": "Milestones",
                    "related_requirement_ids": ["REQ-002"],
                    "answered": True,
                    "answer": "May 15",
                }
            ],
            deliverables_snapshot=[
                {
                    "id": "DEL-001",
                    "title": "Auth Module",
                    "description": "Build auth + SSO",
                    "category": "Backend",
                    "completed": False,
                    "related_requirement_ids": ["REQ-001"],
                }
            ],
            created_at=now,
        )

        diff = compare_brief_versions(
            project_id=pid,
            from_record=rec1,
            to_record=rec2,
            current_version=2,
        )
        assert diff.has_changes is True
        assert diff.scalar_changes["title"].changed is True
        assert diff.scalar_changes["summary"].changed is False
        assert diff.section_changes["objectives"].modified[0].before == "Launch by May"
        assert diff.section_changes["objectives"].modified[0].after == "Launch by May 15"
        assert diff.section_changes["objectives"].removed == ["Keep costs low"]
        assert diff.section_changes["objectives"].added == ["Automate reporting"]
        assert diff.section_changes["scope_in"].added == ["PDF export"]
        assert diff.section_changes["assumptions"].removed == ["Legacy assumption"]
        assert [r["id"] for r in diff.requirements_diff.added] == ["REQ-003"]
        assert [r["id"] for r in diff.requirements_diff.removed] == ["REQ-002"]
        assert diff.clarifications_diff.modified[0].key == "CLR-001"
        assert "answered" in diff.clarifications_diff.modified[0].changed_fields
        assert diff.deliverables_diff.modified[0].key == "DEL-001"


class TestBriefVersionHistoryAPI:
    """API tests for automatic versioning, duplicate suppression, compare, restore, and auth."""

    def test_full_version_lifecycle_pagination_compare_restore_and_isolation(
        self, projects_client  # noqa: F811
    ) -> None:
        client, store, *_ = projects_client
        headers_alice = {"Authorization": "Bearer token-alice"}
        headers_bob = {"Authorization": "Bearer token-bob"}

        # 1. Initial project generation creates brief version 1
        gen = client.post(
            "/api/v1/projects/generate",
            headers=headers_alice,
            json={"original_text": "Users log in with email. Launch soon."},
        )
        assert gen.status_code == 201
        ws = gen.json()["workspace"]
        pid = ws["project"]["id"]
        clr_id = ws["clarifications"][0]["db_id"]
        del_id = ws["deliverables"][0]["db_id"]
        assert ws["current_brief"]["version"] == 1

        # 2. Deliverable toggle does NOT create a version
        tog = client.patch(
            f"/api/v1/projects/{pid}/deliverables/{del_id}",
            headers=headers_alice,
            json={"completed": True},
        )
        assert tog.status_code == 200
        assert client.get(f"/api/v1/projects/{pid}/brief/versions", headers=headers_alice).json()["total"] == 1

        # 3. Unchanged brief edit does NOT create a duplicate version
        initial_brief = ws["current_brief"]["brief"]
        unchanged_edit = client.put(
            f"/api/v1/projects/{pid}/brief",
            headers=headers_alice,
            json={"brief": initial_brief},
        )
        assert unchanged_edit.status_code == 200
        assert unchanged_edit.json()["version"] == 1
        assert client.get(f"/api/v1/projects/{pid}/brief/versions", headers=headers_alice).json()["total"] == 1

        # 4. Material manual edit creates version 2 with custom revision_note
        edited_brief = {
            **initial_brief,
            "title": "Client Portal v2",
            "scope_in": [*initial_brief["scope_in"], "Password reset"],
        }
        edit_resp = client.put(
            f"/api/v1/projects/{pid}/brief",
            headers=headers_alice,
            json={"brief": edited_brief, "revision_note": "Added password reset"},
        )
        assert edit_resp.status_code == 200
        assert edit_resp.json()["version"] == 2
        assert edit_resp.json()["source_type"] == "USER_EDITED"
        assert edit_resp.json()["revision_note"] == "Added password reset"

        # 5. Clarification update with sync_brief=True creates version 3; duplicate answer skips
        clr_sync = client.patch(
            f"/api/v1/projects/{pid}/clarifications/{clr_id}",
            headers=headers_alice,
            json={"answered": True, "answer": "June 2027", "sync_brief": True},
        )
        assert clr_sync.status_code == 200
        assert client.get(f"/api/v1/projects/{pid}/brief/versions", headers=headers_alice).json()["total"] == 3

        clr_repeat = client.patch(
            f"/api/v1/projects/{pid}/clarifications/{clr_id}",
            headers=headers_alice,
            json={"answered": True, "answer": "June 2027", "sync_brief": True},
        )
        assert clr_repeat.status_code == 200
        assert client.get(f"/api/v1/projects/{pid}/brief/versions", headers=headers_alice).json()["total"] == 3

        # 6. Regeneration creates version 4 (CLARIFICATION_SYNC); repeat regeneration skips duplicate
        regen1 = client.post(f"/api/v1/projects/{pid}/brief/regenerate", headers=headers_alice)
        assert regen1.status_code == 200
        assert regen1.json()["version"] == 4
        assert regen1.json()["source_type"] == "CLARIFICATION_SYNC"

        regen2 = client.post(f"/api/v1/projects/{pid}/brief/regenerate", headers=headers_alice)
        assert regen2.status_code == 200
        assert regen2.json()["version"] == 4

        # 7. Pagination & newest-first ordering
        page1 = client.get(
            f"/api/v1/projects/{pid}/brief/versions?limit=2&offset=0",
            headers=headers_alice,
        )
        assert page1.status_code == 200
        p1_data = page1.json()
        assert p1_data["total"] == 4
        assert p1_data["current_version"] == 4
        assert [v["version"] for v in p1_data["versions"]] == [4, 3]

        page2 = client.get(
            f"/api/v1/projects/{pid}/brief/versions?limit=2&offset=2",
            headers=headers_alice,
        )
        assert [v["version"] for v in page2.json()["versions"]] == [2, 1]

        # 8. Retrieve current & individual historical version by number and UUID; v1 remains immutable
        curr_resp = client.get(f"/api/v1/projects/{pid}/brief/current", headers=headers_alice)
        assert curr_resp.status_code == 200
        assert curr_resp.json()["version"] == 4

        v1_resp = client.get(f"/api/v1/projects/{pid}/brief/versions/1", headers=headers_alice)
        assert v1_resp.status_code == 200
        v1_data = v1_resp.json()
        assert v1_data["brief"]["title"] == "Client Login Portal"
        assert v1_data["is_current"] is False

        v1_by_uuid = client.get(
            f"/api/v1/projects/{pid}/brief/versions/{v1_data['id']}",
            headers=headers_alice,
        )
        assert v1_by_uuid.status_code == 200
        assert v1_by_uuid.json()["version"] == 1

        # 9. Compare v1 vs v2
        cmp_resp = client.get(
            f"/api/v1/projects/{pid}/brief/compare?from_version=1&to_version=2",
            headers=headers_alice,
        )
        assert cmp_resp.status_code == 200
        cmp_data = cmp_resp.json()
        assert cmp_data["has_changes"] is True
        assert cmp_data["scalar_changes"]["title"]["before"] == "Client Login Portal"
        assert cmp_data["scalar_changes"]["title"]["after"] == "Client Portal v2"
        assert cmp_data["section_changes"]["scope_in"]["added"] == ["Password reset"]

        # 10. Restore v1 creates v5 cleanly without altering v1..v4
        restore_resp = client.post(
            f"/api/v1/projects/{pid}/brief/versions/1/restore",
            headers=headers_alice,
            json={"revision_note": "Rollback to approved v1"},
        )
        assert restore_resp.status_code == 200
        r_data = restore_resp.json()
        assert r_data["version"] == 5
        assert r_data["change_source"] == "RESTORED"
        assert r_data["restored_from_version"] == 1
        assert r_data["brief"]["title"] == "Client Login Portal"

        # 11. Validation, missing versions, unauthenticated, and cross-tenant isolation
        assert client.get(f"/api/v1/projects/{pid}/brief/versions").status_code == 401
        assert client.get(f"/api/v1/projects/{pid}/brief/versions", headers=headers_bob).status_code == 404
        assert client.get(f"/api/v1/projects/{pid}/brief/versions/1", headers=headers_bob).status_code == 404
        assert client.get(f"/api/v1/projects/{pid}/brief/compare?from_version=1&to_version=2", headers=headers_bob).status_code == 404
        assert client.post(f"/api/v1/projects/{pid}/brief/versions/1/restore", headers=headers_bob).status_code == 404

        assert client.get(f"/api/v1/projects/{pid}/brief/versions/0", headers=headers_alice).status_code == 422
        assert client.get(f"/api/v1/projects/{pid}/brief/versions/invalid-id", headers=headers_alice).status_code == 422
        assert client.get(f"/api/v1/projects/{pid}/brief/versions/999", headers=headers_alice).status_code == 404
        assert client.get(f"/api/v1/projects/{pid}/brief/versions/{uuid4()}", headers=headers_alice).status_code == 404


@pytest.fixture(scope="module")
def ephemeral_vh_pg_port() -> Iterator[int]:
    """Isolated disposable PostgreSQL cluster with all 4 migrations applied."""
    pg_bin = _find_local_postgres_bin()
    if pg_bin is None:
        pytest.skip("Local PostgreSQL binaries not available for integration tests.")

    initdb_bin = str(pg_bin / ("initdb.exe" if (pg_bin / "initdb.exe").is_file() else "initdb"))
    pg_ctl_bin = str(pg_bin / ("pg_ctl.exe" if (pg_bin / "pg_ctl.exe").is_file() else "pg_ctl"))

    with tempfile.TemporaryDirectory(prefix="briefready_vh_pg_") as tmp_dir:
        data_dir = Path(tmp_dir) / "data"
        log_file = Path(tmp_dir) / "postgres.log"
        subprocess.run(
            [initdb_bin, "-D", str(data_dir), "-U", "postgres", "-A", "trust", "--encoding=UTF8", "--no-locale"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = int(sock.getsockname()[1])

        subprocess.run(
            [pg_ctl_bin, "-D", str(data_dir), "-l", str(log_file), "-o", f"-h 127.0.0.1 -p {port}", "start"],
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
                            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                                CREATE ROLE anon NOLOGIN;
                            END IF;
                            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                                CREATE ROLE authenticated NOLOGIN;
                            END IF;
                        END $$;
                        CREATE SCHEMA IF NOT EXISTS auth;
                        CREATE TABLE IF NOT EXISTS auth.users (
                            id UUID PRIMARY KEY,
                            email VARCHAR(320),
                            raw_user_meta_data JSONB DEFAULT '{}'::jsonb
                        );
                        CREATE OR REPLACE FUNCTION auth.uid()
                        RETURNS UUID LANGUAGE sql STABLE AS $$ SELECT NULL::uuid; $$;
                        """
                    )
                    for mig in (
                        INITIAL_MIGRATION,
                        SECURITY_MIGRATION,
                        ROUND3_MIGRATION,
                        VERSION_HISTORY_MIGRATION,
                    ):
                        await conn.execute(mig.read_text(encoding="utf-8"))
                finally:
                    await conn.close()

            asyncio.run(_bootstrap())
            yield port
        finally:
            subprocess.run(
                [pg_ctl_bin, "-D", str(data_dir), "-m", "immediate", "stop"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


def _make_real_service(
    pg_pool: asyncpg.Pool,
    *,
    brief_versions_repo: BriefVersionsRepository | None = None,
) -> ProjectPersistenceService:
    class _StubPipeline:
        async def run_pipeline(self, request: ClientRequest) -> BriefReadyPipelineResponse:
            return BriefReadyPipelineResponse(
                analysis=AnalysisResponse(
                    original_request=request.original_text,
                    requirements=[
                        Requirement(
                            id="REQ-001",
                            title="Email Login",
                            description="Email login flow.",
                            status=RequirementStatus.CONFIRMED,
                            source_text="email login",
                            clarification_needed=False,
                        ),
                        Requirement(
                            id="REQ-002",
                            title="Launch Date",
                            description="Target date needed.",
                            status=RequirementStatus.UNCLEAR,
                            source_text="soon",
                            clarification_needed=True,
                        ),
                    ],
                    total_requirements=2,
                    confirmed_count=1,
                    unclear_count=1,
                    missing_count=0,
                ),
                clarifications=[
                    ClarificationQuestion(
                        id="CLR-001",
                        question="What is the launch date?",
                        priority=ClarificationPriority.HIGH,
                        reason="Schedule",
                        related_requirement_ids=["REQ-002"],
                    )
                ],
                brief=ProjectBrief(
                    title="Real PG Portal",
                    summary="Initial summary.",
                    objectives=["Launch portal"],
                    scope_in=["Email Login"],
                    scope_out=[],
                    target_users=["Clients"],
                    constraints=[],
                    assumptions=["Timeline TBD"],
                ),
                deliverables=[
                    DeliverableItem(
                        id="DEL-001",
                        title="Auth Module",
                        description="Email login implementation.",
                        category="Backend",
                        completed=False,
                        related_requirement_ids=["REQ-001"],
                    )
                ],
            )

    class _StubBriefService:
        async def generate_brief(self, request) -> ProjectBrief:
            answered = [c.answer for c in request.clarifications if c.answered and c.answer]
            return ProjectBrief(
                title="Real PG Portal Synced",
                summary=f"Synced with {len(answered)} answers.",
                objectives=["Launch portal"],
                scope_in=["Email Login"],
                scope_out=[],
                target_users=["Clients"],
                constraints=answered,
                assumptions=[],
            )

    return ProjectPersistenceService(
        pipeline_service=_StubPipeline(),  # type: ignore[arg-type]
        brief_service=_StubBriefService(),  # type: ignore[arg-type]
        projects_repo=ProjectsRepository(pool=pg_pool),
        runs_repo=AnalysisRunsRepository(pool=pg_pool),
        requirements_repo=RequirementsRepository(pool=pg_pool),
        clarifications_repo=ClarificationsRepository(pool=pg_pool),
        briefs_repo=BriefsRepository(pool=pg_pool),
        deliverables_repo=DeliverablesRepository(pool=pg_pool),
        brief_versions_repo=brief_versions_repo or BriefVersionsRepository(pool=pg_pool),
    )


class TestBriefVersionHistoryPostgresIntegration:
    """Real PostgreSQL 18 integration tests for concurrency, RLS, rollback, and snapshots."""

    def test_real_db_lifecycle_concurrency_immutability_and_rollback(
        self, ephemeral_vh_pg_port: int, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def _run() -> None:
            pg_pool = await asyncpg.create_pool(
                host="127.0.0.1",
                port=ephemeral_vh_pg_port,
                user="postgres",
                database="postgres",
                min_size=2,
                max_size=6,
            )
            monkeypatch.setattr(db_pool_module, "_db_pool", pg_pool)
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

                svc = _make_real_service(pg_pool)
                alice = DbActor.authenticated(uid_alice)
                bob = DbActor.authenticated(uid_bob)
                from app.api.dependencies import ActorContext
                from app.repositories.models import UserRecord

                alice_ctx = ActorContext(
                    user=UserRecord(
                        uid_alice,
                        "alice@example.com",
                        "Alice",
                        datetime.now(timezone.utc),
                        datetime.now(timezone.utc),
                    )
                )

                # 1. Create + generate produces v1 snapshot
                gen = await svc.create_and_generate_project(
                    alice_ctx,
                    ClientRequest(original_text="Need email login. Launch soon."),
                )
                pid = gen.workspace.project.id
                assert gen.workspace.current_brief is not None
                assert gen.workspace.current_brief.version == 1

                # 2. Deliverable toggle leaves version count at 1
                await svc.toggle_deliverable(
                    alice,
                    project_id=pid,
                    deliverable_id=gen.workspace.deliverables[0].db_id,
                    completed=True,
                )
                listed_after_del = await svc.list_brief_versions(alice, project_id=pid)
                assert listed_after_del.total == 1

                # 3. Manual edit -> v2; duplicate edit -> stays v2
                v2_brief = ProjectBrief(
                    title="Real PG Portal v2",
                    summary="Updated summary.",
                    objectives=["Launch portal", "Add audit"],
                    scope_in=["Email Login"],
                    scope_out=[],
                    target_users=["Clients"],
                    constraints=[],
                    assumptions=[],
                )
                saved_v2 = await svc.save_edited_brief(
                    alice,
                    project_id=pid,
                    payload=BriefUpdateRequest(brief=v2_brief, revision_note="Added audit goal"),
                )
                assert saved_v2.version == 2
                dup_v2 = await svc.save_edited_brief(
                    alice,
                    project_id=pid,
                    payload=BriefUpdateRequest(brief=v2_brief),
                )
                assert dup_v2.version == 2

                # 4. Concurrent version creation produces strictly sequential 3, 4 with no duplicates
                briefs_repo = BriefsRepository(pool=pg_pool)
                versions_repo = BriefVersionsRepository(pool=pg_pool)

                async def _concurrent_write(suffix: str) -> int:
                    b = ProjectBrief(
                        title=f"Concurrent Brief {suffix}",
                        summary=f"Summary {suffix}",
                        objectives=["Launch portal"],
                        scope_in=["Email Login"],
                    )
                    created = await briefs_repo.create_version(
                        alice,
                        project_id=pid,
                        brief=b,
                        source_type="USER_EDITED",
                        revision_note=f"Concurrent {suffix}",
                    )
                    await versions_repo.create_snapshot(
                        alice,
                        project_id=pid,
                        project_brief_id=created.id,
                        analysis_run_id=created.analysis_run_id,
                        version_number=created.version,
                        change_source="USER_EDITED",
                        change_reason=created.revision_note,
                        restored_from_version=None,
                        content_hash=compute_version_content_hash(brief=b),
                        brief_snapshot=b.model_dump(),
                        requirements_snapshot=[],
                        clarifications_snapshot=[],
                        deliverables_snapshot=[],
                    )
                    return created.version

                v_nums = await asyncio.gather(_concurrent_write("A"), _concurrent_write("B"))
                assert sorted(v_nums) == [3, 4]
                listed_conc = await svc.list_brief_versions(alice, project_id=pid)
                assert [v.version for v in listed_conc.versions] == [4, 3, 2, 1]

                # 5. Immutability: briefready_app cannot UPDATE/DELETE snapshots; postgres trigger blocks UPDATE
                async with pg_pool.acquire() as conn:
                    async with conn.transaction():
                        await conn.execute("SET LOCAL ROLE briefready_app")
                        await conn.execute(
                            "SELECT pg_catalog.set_config('app.actor_user_id', $1, true), "
                            "pg_catalog.set_config('app.claim_token_hash', '', true)",
                            str(uid_alice),
                        )
                        with pytest.raises(asyncpg.InsufficientPrivilegeError):
                            await conn.execute(
                                "UPDATE public.project_brief_versions SET change_reason = 'tamper' WHERE project_id = $1",
                                pid,
                            )
                    async with conn.transaction():
                        await conn.execute("SET LOCAL ROLE briefready_app")
                        await conn.execute(
                            "SELECT pg_catalog.set_config('app.actor_user_id', $1, true), "
                            "pg_catalog.set_config('app.claim_token_hash', '', true)",
                            str(uid_alice),
                        )
                        with pytest.raises(asyncpg.InsufficientPrivilegeError):
                            await conn.execute(
                                "DELETE FROM public.project_brief_versions WHERE project_id = $1",
                                pid,
                            )
                    with pytest.raises(asyncpg.RaiseError, match="immutable"):
                        await conn.execute(
                            "UPDATE public.project_brief_versions SET change_reason = 'tamper' WHERE project_id = $1",
                            pid,
                        )

                # 6. Cross-tenant isolation (Bob receives NotFoundError and sees 0 RLS rows)
                from app.core.exceptions import NotFoundError

                with pytest.raises(NotFoundError):
                    await svc.list_brief_versions(bob, project_id=pid)
                with pytest.raises(NotFoundError):
                    await svc.get_brief_version(bob, project_id=pid, version_ref="1")
                with pytest.raises(NotFoundError):
                    await svc.compare_brief_versions(
                        bob, project_id=pid, from_version=1, to_version=2
                    )

                # 7. Rollback guarantee: if snapshot creation fails, project_briefs rotation rolls back cleanly
                failing_versions_repo = BriefVersionsRepository(pool=pg_pool)
                monkeypatch.setattr(
                    failing_versions_repo,
                    "create_snapshot",
                    AsyncMock(side_effect=RuntimeError("Simulated snapshot write failure")),
                )
                failing_svc = _make_real_service(
                    pg_pool, brief_versions_repo=failing_versions_repo
                )
                with pytest.raises(RuntimeError, match="Simulated snapshot write failure"):
                    await failing_svc.save_edited_brief(
                        alice,
                        project_id=pid,
                        payload=BriefUpdateRequest(
                            brief=ProjectBrief(
                                title="Should Roll Back",
                                summary="Rollback summary.",
                            )
                        ),
                    )
                post_rollback_curr = await svc.get_current_brief_version(alice, project_id=pid)
                assert post_rollback_curr.version == 4
                assert post_rollback_curr.title != "Should Roll Back"
                assert (await svc.list_brief_versions(alice, project_id=pid)).total == 4

                # 8. Restore v1 creates v5 and preserves v1..v4 untouched
                restored = await svc.restore_brief_version(
                    alice,
                    project_id=pid,
                    version_ref="1",
                    payload=BriefRestoreRequest(revision_note="Restore verified v1"),
                )
                assert restored.version == 5
                assert restored.change_source == "RESTORED"
                assert restored.restored_from_version == 1
                assert restored.brief.title == "Real PG Portal"
                v1_check = await svc.get_brief_version(alice, project_id=pid, version_ref="1")
                assert v1_check.is_current is False
                assert v1_check.brief.title == "Real PG Portal"
            finally:
                await pg_pool.close()

        asyncio.run(_run())
