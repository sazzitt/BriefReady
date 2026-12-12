"""Offline API and orchestration tests for persisted project endpoints."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_users_repository, get_verifier_dependency
from app.core.auth import VerifiedJWTClaims
from app.core.exceptions import AIProviderError
from app.db.context import hash_claim_token
from app.main import app
from app.repositories import (
    AnalysisRunsRepository,
    BriefsRepository,
    BriefVersionsRepository,
    ClarificationsRepository,
    DeliverablesRepository,
    ProjectsRepository,
    RequirementsRepository,
    UserRecord,
)
from app.schemas.analysis import AnalysisResponse
from app.schemas.generation import BriefReadyPipelineResponse
from app.schemas.output_models import (
    ClarificationPriority,
    ClarificationQuestion,
    DeliverableItem,
    ProjectBrief,
)
from app.schemas.requirement import Requirement, RequirementStatus
from app.services import project_service as project_service_module
from app.services.project_service import (
    ProjectPersistenceService,
    get_project_persistence_service,
)


class _DummyConn:
    """Minimal transaction context stub for service orchestration tests."""

    @asynccontextmanager
    async def transaction(self):
        yield self


def _now() -> datetime:
    return datetime(2026, 12, 5, 19, 0, tzinfo=timezone.utc)


def _sample_pipeline(with_clarification: bool = True) -> BriefReadyPipelineResponse:
    reqs = [
        Requirement(
            id="REQ-001",
            title="Email Login",
            description="Users can log in via email.",
            status=RequirementStatus.CONFIRMED,
            source_text="log in via email",
            clarification_needed=False,
        ),
        Requirement(
            id="REQ-002",
            title="Target Launch Date",
            description="Launch timeline unspecified.",
            status=RequirementStatus.UNCLEAR,
            source_text="soon",
            clarification_needed=True,
        ),
    ]
    clarifications = (
        [
            ClarificationQuestion(
                id="CLR-001",
                question="What is your target launch window?",
                priority=ClarificationPriority.HIGH,
                reason="Needed for milestone planning.",
                related_requirement_ids=["REQ-002"],
            )
        ]
        if with_clarification
        else []
    )
    return BriefReadyPipelineResponse(
        analysis=AnalysisResponse(
            original_request="Users can log in via email. Launch soon.",
            requirements=reqs,
            total_requirements=2,
            confirmed_count=1,
            unclear_count=1,
            missing_count=0,
        ),
        clarifications=clarifications,
        brief=ProjectBrief(
            title="Client Login Portal",
            summary="Portal with email login.",
            objectives=["Provide login access"],
            scope_in=["Email Login"],
            scope_out=[],
            target_users=["Customers"],
            constraints=[],
            assumptions=["Pending target launch date."],
        ),
        deliverables=[
            DeliverableItem(
                id="DEL-001",
                title="Login Module",
                description="Implement email authentication.",
                category="Backend",
                completed=False,
                related_requirement_ids=["REQ-001"],
            )
        ],
    )


class _InMemoryStore:
    """In-memory multi-table test double honoring user_id and claim_token_hash ownership."""

    def __init__(self) -> None:
        self.users: dict[UUID, UserRecord] = {}
        self.projects: dict[UUID, dict[str, object]] = {}
        self.runs: dict[UUID, list[object]] = {}
        self.requirements: dict[UUID, list[object]] = {}
        self.clarifications: dict[UUID, dict[UUID, object]] = {}
        self.briefs: dict[UUID, list[object]] = {}
        self.brief_versions: dict[UUID, list[object]] = {}
        self.deliverables: dict[UUID, list[object]] = {}

    def owns(self, project_id: UUID, actor) -> dict[str, object] | None:
        proj = self.projects.get(project_id)
        if proj is None:
            return None
        if proj["user_id"] is not None:
            return proj if actor.user_id == proj["user_id"] else None
        if proj["claim_token_hash"] is not None and actor.claim_token_hash is not None:
            return proj if proj["claim_token_hash"] == actor.claim_token_hash else None
        return None


def _build_in_memory_repositories(store: _InMemoryStore):
    from app.repositories.models import (
        AnalysisRunRecord,
        ClarificationRecord,
        DeliverableRecord,
        ProjectBriefRecord,
        ProjectBriefVersionRecord,
        ProjectRecord,
        RequirementRecord,
    )

    class _ProjectsRepo(ProjectsRepository):
        async def create_authenticated(self, *, user_id, title, original_text, project_context=None, status="DRAFT", connection=None):
            pid = uuid4()
            now = _now()
            row = {
                "id": pid,
                "user_id": user_id,
                "claim_token_hash": None,
                "claim_expires_at": None,
                "title": title,
                "original_text": original_text,
                "project_context": project_context,
                "status": status,
                "created_at": now,
                "updated_at": now,
            }
            store.projects[pid] = row
            return ProjectRecord(
                id=pid,
                user_id=user_id,
                claim_expires_at=None,
                title=title,
                original_text=original_text,
                project_context=project_context,
                status=status,
                created_at=now,
                updated_at=now,
            )

        async def create_anonymous(self, *, claim_token_hash, title, original_text, project_context=None, status="DRAFT", claim_expires_at=None, connection=None):
            pid = uuid4()
            now = _now()
            expires = claim_expires_at or datetime(2099, 1, 1, tzinfo=timezone.utc)
            row = {
                "id": pid,
                "user_id": None,
                "claim_token_hash": claim_token_hash,
                "claim_expires_at": expires,
                "title": title,
                "original_text": original_text,
                "project_context": project_context,
                "status": status,
                "created_at": now,
                "updated_at": now,
            }
            store.projects[pid] = row
            return ProjectRecord(
                id=pid,
                user_id=None,
                claim_expires_at=expires,
                title=title,
                original_text=original_text,
                project_context=project_context,
                status=status,
                created_at=now,
                updated_at=now,
            )

        async def list_for_actor(self, actor, *, status=None, limit=50, offset=0, connection=None):
            items = []
            for pid, row in store.projects.items():
                if store.owns(pid, actor) is None:
                    continue
                if status is not None and row["status"] != status:
                    continue
                items.append(
                    ProjectRecord(
                        id=row["id"],  # type: ignore[arg-type]
                        user_id=row["user_id"],  # type: ignore[arg-type]
                        claim_expires_at=row["claim_expires_at"],  # type: ignore[arg-type]
                        title=row["title"],  # type: ignore[arg-type]
                        original_text=row["original_text"],  # type: ignore[arg-type]
                        project_context=row["project_context"],  # type: ignore[arg-type]
                        status=row["status"],  # type: ignore[arg-type]
                        created_at=row["created_at"],  # type: ignore[arg-type]
                        updated_at=row["updated_at"],  # type: ignore[arg-type]
                    )
                )
            return items[offset : offset + limit]

        async def get_by_id(self, actor, project_id, *, connection=None):
            row = store.owns(project_id, actor)
            if row is None:
                return None
            return ProjectRecord(
                id=row["id"],  # type: ignore[arg-type]
                user_id=row["user_id"],  # type: ignore[arg-type]
                claim_expires_at=row["claim_expires_at"],  # type: ignore[arg-type]
                title=row["title"],  # type: ignore[arg-type]
                original_text=row["original_text"],  # type: ignore[arg-type]
                project_context=row["project_context"],  # type: ignore[arg-type]
                status=row["status"],  # type: ignore[arg-type]
                created_at=row["created_at"],  # type: ignore[arg-type]
                updated_at=row["updated_at"],  # type: ignore[arg-type]
            )

        async def update_fields(self, actor, project_id, *, title=None, original_text=None, project_context=None, status=None, connection=None):
            row = store.owns(project_id, actor)
            if row is None:
                return None
            if title is not None:
                row["title"] = title
            if original_text is not None:
                row["original_text"] = original_text
            if project_context is not None:
                row["project_context"] = project_context
            if status is not None:
                row["status"] = status
            return await self.get_by_id(actor, project_id)

        async def delete_by_id(self, actor, project_id, *, connection=None):
            if store.owns(project_id, actor) is None:
                return False
            store.projects.pop(project_id, None)
            return True

        async def claim_anonymous_project(self, *, user_id, claim_token_hash, project_id, connection=None):
            row = store.projects.get(project_id)
            if (
                row is None
                or row["user_id"] is not None
                or row["claim_token_hash"] != claim_token_hash
                or user_id not in store.users
            ):
                return None
            row["user_id"] = user_id
            row["claim_token_hash"] = None
            row["claim_expires_at"] = None
            return project_id

    class _RunsRepo(AnalysisRunsRepository):
        async def create_run(self, actor, *, project_id, model_name, analysis, connection=None):
            runs = store.runs.setdefault(project_id, [])
            for idx, r in enumerate(runs):
                runs[idx] = replace(r, is_current=False)
            now = _now()
            rec = AnalysisRunRecord(
                id=uuid4(),
                project_id=project_id,
                version=len(runs) + 1,
                model_name=model_name,
                total_requirements=analysis.total_requirements,
                confirmed_count=analysis.confirmed_count,
                unclear_count=analysis.unclear_count,
                missing_count=analysis.missing_count,
                response_snapshot=analysis.model_dump(mode="json"),
                is_current=True,
                created_at=now,
                updated_at=now,
            )
            runs.append(rec)
            return rec

        async def get_current_for_project(self, actor, project_id, *, connection=None):
            for rec in store.runs.get(project_id, []):
                if rec.is_current:
                    return rec
            return None

    class _ReqsRepo(RequirementsRepository):
        async def create_batch(self, actor, *, project_id, analysis_run_id, requirements, connection=None):
            now = _now()
            items = [
                RequirementRecord(
                    id=uuid4(),
                    project_id=project_id,
                    analysis_run_id=analysis_run_id,
                    req_code=req.id,
                    title=req.title,
                    description=req.description,
                    status=req.status,
                    source_text=req.source_text,
                    clarification_needed=req.clarification_needed,
                    display_order=idx,
                    created_at=now,
                    updated_at=now,
                )
                for idx, req in enumerate(requirements)
            ]
            store.requirements[analysis_run_id] = items
            return items

        async def list_for_run(self, actor, *, project_id, analysis_run_id, connection=None):
            return list(store.requirements.get(analysis_run_id, []))

    class _ClarificationsRepo(ClarificationsRepository):
        async def create_batch(self, actor, *, project_id, analysis_run_id, questions, requirement_id_by_code, connection=None):
            now = _now()
            bucket = store.clarifications.setdefault(project_id, {})
            out = []
            for idx, q in enumerate(questions):
                cid = uuid4()
                rec = ClarificationRecord(
                    id=cid,
                    project_id=project_id,
                    analysis_run_id=analysis_run_id,
                    question_code=q.id,
                    question=q.question,
                    priority=q.priority,
                    reason=q.reason,
                    answered=q.answered,
                    answer=q.answer,
                    answered_at=now if q.answered else None,
                    display_order=idx,
                    related_requirement_ids=list(q.related_requirement_ids),
                    created_at=now,
                    updated_at=now,
                )
                bucket[cid] = rec
                out.append(rec)
            return out

        async def list_for_run(self, actor, *, project_id, analysis_run_id, connection=None):
            return [
                c
                for c in store.clarifications.get(project_id, {}).values()
                if c.analysis_run_id == analysis_run_id
            ]

        async def update_answer(self, actor, *, project_id, clarification_id, answered, answer, connection=None):
            if store.owns(project_id, actor) is None:
                return None
            rec = store.clarifications.get(project_id, {}).get(clarification_id)
            if rec is None:
                return None
            updated = replace(
                rec,
                answered=answered,
                answer=answer.strip() if (answered and answer) else None,
                answered_at=_now() if answered else None,
            )
            store.clarifications[project_id][clarification_id] = updated
            return updated

    class _BriefsRepo(BriefsRepository):
        async def create_version(
            self,
            actor,
            *,
            project_id,
            brief,
            analysis_run_id=None,
            source_type="AI_GENERATED",
            revision_note=None,
            restored_from_version=None,
            connection=None,
        ):
            if store.owns(project_id, actor) is None:
                from app.core.exceptions import NotFoundError

                raise NotFoundError(message="Project not found.")
            versions = store.briefs.setdefault(project_id, [])
            for idx, b in enumerate(versions):
                versions[idx] = replace(b, is_current=False)
            now = _now()
            rec = ProjectBriefRecord(
                id=uuid4(),
                project_id=project_id,
                analysis_run_id=analysis_run_id,
                version=len(versions) + 1,
                is_current=True,
                source_type=source_type,  # type: ignore[arg-type]
                revision_note=revision_note,
                restored_from_version=restored_from_version,
                title=brief.title,
                summary=brief.summary,
                objectives=list(brief.objectives),
                scope_in=list(brief.scope_in),
                scope_out=list(brief.scope_out),
                target_users=list(brief.target_users),
                constraints=list(brief.constraints),
                assumptions=list(brief.assumptions),
                created_at=now,
                updated_at=now,
            )
            versions.append(rec)
            return rec

        async def get_current_for_project(self, actor, project_id, *, connection=None):
            for rec in store.briefs.get(project_id, []):
                if rec.is_current:
                    return rec
            return None

        async def get_by_id(self, actor, project_id, brief_id, *, connection=None):
            for rec in store.briefs.get(project_id, []):
                if rec.id == brief_id:
                    return rec
            return None

        async def get_by_version(self, actor, project_id, version, *, connection=None):
            for rec in store.briefs.get(project_id, []):
                if rec.version == version:
                    return rec
            return None

        async def list_versions_for_project(self, actor, project_id, *, connection=None):
            return sorted(store.briefs.get(project_id, []), key=lambda b: b.version, reverse=True)

    class _BriefVersionsRepo(BriefVersionsRepository):
        async def create_snapshot(
            self,
            actor,
            *,
            project_id,
            project_brief_id,
            analysis_run_id,
            version_number,
            change_source,
            change_reason,
            restored_from_version,
            content_hash,
            brief_snapshot,
            requirements_snapshot,
            clarifications_snapshot,
            deliverables_snapshot,
            connection=None,
        ):
            if store.owns(project_id, actor) is None:
                from app.core.exceptions import NotFoundError

                raise NotFoundError(message="Project not found.")
            rec = ProjectBriefVersionRecord(
                id=uuid4(),
                project_id=project_id,
                project_brief_id=project_brief_id,
                analysis_run_id=analysis_run_id,
                version_number=version_number,
                change_source=change_source,
                change_reason=change_reason,
                restored_from_version=restored_from_version,
                content_hash=content_hash,
                brief_snapshot=dict(brief_snapshot),
                requirements_snapshot=list(requirements_snapshot),
                clarifications_snapshot=list(clarifications_snapshot),
                deliverables_snapshot=list(deliverables_snapshot),
                created_at=_now(),
            )
            store.brief_versions.setdefault(project_id, []).append(rec)
            return rec

        async def get_latest_for_project(self, actor, project_id, *, connection=None):
            items = store.brief_versions.get(project_id, [])
            return max(items, key=lambda item: item.version_number) if items else None

        async def get_by_version_number(self, actor, project_id, version_number, *, connection=None):
            for item in store.brief_versions.get(project_id, []):
                if item.version_number == version_number:
                    return item
            return None

        async def get_by_id(self, actor, project_id, identifier, *, connection=None):
            for item in store.brief_versions.get(project_id, []):
                if item.id == identifier or item.project_brief_id == identifier:
                    return item
            return None

        async def get_pair_by_versions(self, actor, project_id, from_version, to_version, *, connection=None):
            by_v = {item.version_number: item for item in store.brief_versions.get(project_id, [])}
            return by_v.get(from_version), by_v.get(to_version)

        async def list_for_project(self, actor, project_id, *, limit=20, offset=0, connection=None):
            ordered = sorted(
                store.brief_versions.get(project_id, []),
                key=lambda item: item.version_number,
                reverse=True,
            )
            return ordered[offset : offset + limit], len(ordered)

    class _DeliverablesRepo(DeliverablesRepository):
        async def replace_active_deliverables(self, actor, *, project_id, deliverables, project_brief_id=None, requirement_id_by_code=None, connection=None):
            now = _now()
            items = [
                DeliverableRecord(
                    id=uuid4(),
                    project_id=project_id,
                    project_brief_id=project_brief_id,
                    deliverable_code=d.id,
                    title=d.title,
                    description=d.description,
                    category=d.category,
                    completed=d.completed,
                    completed_at=now if d.completed else None,
                    is_active=True,
                    display_order=idx,
                    related_requirement_ids=list(d.related_requirement_ids),
                    created_at=now,
                    updated_at=now,
                )
                for idx, d in enumerate(deliverables)
            ]
            store.deliverables[project_id] = items
            return items

        async def list_active_for_project(self, actor, project_id, *, connection=None):
            return [d for d in store.deliverables.get(project_id, []) if d.is_active]

        async def set_completed(self, actor, *, project_id, deliverable_id, completed, connection=None):
            if store.owns(project_id, actor) is None:
                return None
            items = store.deliverables.get(project_id, [])
            for idx, d in enumerate(items):
                if d.id == deliverable_id and d.is_active:
                    updated = replace(
                        d,
                        completed=completed,
                        completed_at=_now() if completed else None,
                    )
                    items[idx] = updated
                    return updated
            return None

    return (
        _ProjectsRepo(),
        _RunsRepo(),
        _ReqsRepo(),
        _ClarificationsRepo(),
        _BriefsRepo(),
        _DeliverablesRepo(),
        _BriefVersionsRepo(),
    )


@pytest.fixture
def projects_client(monkeypatch: pytest.MonkeyPatch):
    """Configure TestClient with an in-memory multi-tenant store and stubbed AI/JWT."""
    store = _InMemoryStore()
    uid_a = UUID("11111111-1111-1111-1111-111111111111")
    uid_b = UUID("22222222-2222-2222-2222-222222222222")
    store.users[uid_a] = UserRecord(uid_a, "alice@example.com", "Alice", _now(), _now())
    store.users[uid_b] = UserRecord(uid_b, "bob@example.com", "Bob", _now(), _now())

    @asynccontextmanager
    async def fake_tenant_tx(**kwargs):
        yield _DummyConn()

    monkeypatch.setattr(project_service_module, "tenant_transaction", fake_tenant_tx)

    class _FakeVerifier:
        async def verify_token(self, token: str) -> VerifiedJWTClaims:
            if token == "token-alice":
                return VerifiedJWTClaims(uid_a, "alice@example.com", "Alice")
            if token == "token-bob":
                return VerifiedJWTClaims(uid_b, "bob@example.com", "Bob")
            from app.core.exceptions import UnauthorizedError

            raise UnauthorizedError(message="Invalid test token.")

    class _FakeUsersRepo:
        async def sync_authenticated_user(self, *, user_id, email, full_name=None):
            return store.users[user_id]

    class _FakePipelineService:
        def __init__(self) -> None:
            self.fail = False
            self.calls = 0

        async def run_pipeline(self, request):
            self.calls += 1
            if self.fail:
                raise AIProviderError(message="Simulated AI error.")
            return _sample_pipeline()

    class _FakeBriefService:
        async def generate_brief(self, request):
            answered_items = [c for c in request.clarifications if c.answered and c.answer]
            return ProjectBrief(
                title="Updated Client Login Portal",
                summary=f"Resolved {len(answered_items)} clarification(s).",
                objectives=["Provide login access"],
                scope_in=["Email Login"],
                scope_out=[],
                target_users=["Customers"],
                constraints=[c.answer for c in answered_items if c.answer],
                assumptions=[],
            )

    pipeline_stub = _FakePipelineService()
    brief_stub = _FakeBriefService()
    repos = _build_in_memory_repositories(store)

    svc = ProjectPersistenceService(
        pipeline_service=pipeline_stub,  # type: ignore[arg-type]
        brief_service=brief_stub,  # type: ignore[arg-type]
        projects_repo=repos[0],
        runs_repo=repos[1],
        requirements_repo=repos[2],
        clarifications_repo=repos[3],
        briefs_repo=repos[4],
        deliverables_repo=repos[5],
        brief_versions_repo=repos[6],
    )

    app.dependency_overrides[get_verifier_dependency] = lambda: _FakeVerifier()
    app.dependency_overrides[get_users_repository] = lambda: _FakeUsersRepo()
    app.dependency_overrides[get_project_persistence_service] = lambda: svc

    try:
        yield TestClient(app), store, pipeline_stub, uid_a, uid_b
    finally:
        app.dependency_overrides.clear()


class TestProjectsPersistenceAPI:
    """End-to-end API behavior tests for project lifecycle, claiming, and artifacts."""

    def test_requires_actor_for_list_and_authenticated_user_for_claim(self, projects_client) -> None:
        client, *_ = projects_client
        resp = client.get("/api/v1/projects")
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "UNAUTHORIZED"

        claim_resp = client.post(f"/api/v1/projects/{uuid4()}/claim")
        assert claim_resp.status_code == 401

    def test_anonymous_generate_clarify_regenerate_toggle_and_claim_flow(self, projects_client) -> None:
        client, store, pipeline_stub, uid_a, _ = projects_client

        # 1. Anonymous user generates full project without pre-existing headers
        gen_resp = client.post(
            "/api/v1/projects/generate",
            json={"original_text": "Users can log in via email. Launch soon."},
        )
        assert gen_resp.status_code == 201
        body = gen_resp.json()
        raw_token = body["claim_token"]
        assert isinstance(raw_token, str) and len(raw_token) >= 32
        workspace = body["workspace"]
        project_id = workspace["project"]["id"]
        assert workspace["project"]["is_anonymous"] is True
        assert workspace["project"]["status"] == "IN_CLARIFICATION"
        assert "claim_token_hash" not in workspace["project"]
        assert workspace["current_analysis_run"]["analysis"]["total_requirements"] == 2
        assert len(workspace["clarifications"]) == 1
        assert workspace["current_brief"]["version"] == 1
        assert len(workspace["deliverables"]) == 1

        clr_db_id = workspace["clarifications"][0]["db_id"]
        del_db_id = workspace["deliverables"][0]["db_id"]

        # 2. Wrong claim token receives uniform 404 (cannot read or list)
        wrong_resp = client.get(
            f"/api/v1/projects/{project_id}",
            headers={"X-Claim-Token": "wrong-token"},
        )
        assert wrong_resp.status_code == 404

        # 3. Valid claim token answers clarification (validation enforced when answered=True)
        bad_clr = client.patch(
            f"/api/v1/projects/{project_id}/clarifications/{clr_db_id}",
            headers={"X-Claim-Token": raw_token},
            json={"answered": True, "answer": "   "},
        )
        assert bad_clr.status_code == 422

        ok_clr = client.patch(
            f"/api/v1/projects/{project_id}/clarifications/{clr_db_id}",
            headers={"X-Claim-Token": raw_token},
            json={"answered": True, "answer": "Target launch Q2 2027"},
        )
        assert ok_clr.status_code == 200
        assert ok_clr.json()["answered"] is True
        assert ok_clr.json()["answer"] == "Target launch Q2 2027"

        # 4. Regenerate brief incorporates clarification answer and rotates version
        regen_resp = client.post(
            f"/api/v1/projects/{project_id}/brief/regenerate",
            headers={"X-Claim-Token": raw_token},
        )
        assert regen_resp.status_code == 200
        assert regen_resp.json()["version"] == 2
        assert regen_resp.json()["brief"]["constraints"] == ["Target launch Q2 2027"]

        # 5. Save manual USER_EDITED brief creates version 3
        edit_brief_resp = client.put(
            f"/api/v1/projects/{project_id}/brief",
            headers={"X-Claim-Token": raw_token},
            json={
                "brief": {
                    "title": "Edited Portal Brief",
                    "summary": "Manually refined summary.",
                    "objectives": ["Provide login"],
                    "scope_in": ["Email Login"],
                    "scope_out": [],
                    "target_users": ["Customers"],
                    "constraints": ["Target launch Q2 2027"],
                    "assumptions": [],
                }
            },
        )
        assert edit_brief_resp.status_code == 200
        assert edit_brief_resp.json()["version"] == 3
        assert edit_brief_resp.json()["source_type"] == "USER_EDITED"

        # 5b. Brief edit also updates persisted project title + dual actor sees anon project after sign-in
        reloaded_ws = client.get(
            f"/api/v1/projects/{project_id}",
            headers={"X-Claim-Token": raw_token},
        )
        assert reloaded_ws.status_code == 200
        assert reloaded_ws.json()["project"]["title"] == "Edited Portal Brief"

        alice_sees_unclaimed = client.get(
            "/api/v1/projects",
            headers={
                "Authorization": "Bearer token-alice",
                "X-Claim-Token": raw_token,
            },
        )
        assert alice_sees_unclaimed.status_code == 200
        assert alice_sees_unclaimed.json()["total"] == 1

        oversized_claim = client.get(
            "/api/v1/projects",
            headers={"X-Claim-Token": "x" * 513},
        )
        assert oversized_claim.status_code == 401

        # 6. Toggle deliverable completion
        toggle_resp = client.patch(
            f"/api/v1/projects/{project_id}/deliverables/{del_db_id}",
            headers={"X-Claim-Token": raw_token},
            json={"completed": True},
        )
        assert toggle_resp.status_code == 200
        assert toggle_resp.json()["completed"] is True
        assert toggle_resp.json()["completed_at"] is not None

        # 7. Claim without X-Claim-Token or wrong X-Claim-Token returns uniform 404
        missing_token_claim = client.post(
            f"/api/v1/projects/{project_id}/claim",
            headers={"Authorization": "Bearer token-alice"},
        )
        assert missing_token_claim.status_code == 404

        # 8. Authenticated Alice claims anonymous project cleanly
        claim_resp = client.post(
            f"/api/v1/projects/{project_id}/claim",
            headers={
                "Authorization": "Bearer token-alice",
                "X-Claim-Token": raw_token,
            },
        )
        assert claim_resp.status_code == 200
        assert claim_resp.json()["project"]["is_anonymous"] is False
        assert store.projects[UUID(project_id)]["claim_token_hash"] is None
        assert store.projects[UUID(project_id)]["user_id"] == uid_a

        # 9. Replay claim and old anonymous access both return uniform 404
        replay_resp = client.post(
            f"/api/v1/projects/{project_id}/claim",
            headers={
                "Authorization": "Bearer token-bob",
                "X-Claim-Token": raw_token,
            },
        )
        assert replay_resp.status_code == 404
        old_anon_get = client.get(
            f"/api/v1/projects/{project_id}",
            headers={"X-Claim-Token": raw_token},
        )
        assert old_anon_get.status_code == 404

        # 10. Alice can list & delete her claimed project; Bob cannot see it
        alice_list = client.get(
            "/api/v1/projects", headers={"Authorization": "Bearer token-alice"}
        )
        assert alice_list.status_code == 200
        assert alice_list.json()["total"] == 1

        bob_list = client.get(
            "/api/v1/projects", headers={"Authorization": "Bearer token-bob"}
        )
        assert bob_list.status_code == 200
        assert bob_list.json()["total"] == 0

        del_resp = client.delete(
            f"/api/v1/projects/{project_id}",
            headers={"Authorization": "Bearer token-alice"},
        )
        assert del_resp.status_code == 204

    def test_ai_failure_does_not_persist_partial_project(self, projects_client) -> None:
        client, store, pipeline_stub, *_ = projects_client
        pipeline_stub.fail = True

        resp = client.post(
            "/api/v1/projects/generate",
            headers={"Authorization": "Bearer token-alice"},
            json={"original_text": "Need an invoicing tool."},
        )
        assert resp.status_code == 502
        assert pipeline_stub.calls == 1
        assert len(store.projects) == 0
