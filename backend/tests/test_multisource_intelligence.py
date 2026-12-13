"""Regression tests for Task 15 unified multi-source requirement intelligence and context-aware analysis."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions import AIProviderError
from app.repositories import DbActor
from app.repositories.models import DocumentPageSegmentRecord, ProjectDocumentRecord, RequirementRecord
from app.schemas.analysis import AnalysisResponse
from app.schemas.output_models import ProjectBrief
from app.schemas.persistence import ProjectCreateRequest
from app.schemas.requirement import (
    ClientRequest,
    DocumentAnalysisContext,
    DocumentSegmentInput,
    RequirementStatus,
)
from app.services.analysis_service import AnalysisService
from app.services.brief_service import BriefService
from app.services.clarification_service import ClarificationService
from app.services.deliverables_service import DeliverablesService
from app.services.document_extractor import extract_document_content
from app.services.groq_analyzer import GroqAIAnalyzer, _build_document_context_block
from app.services.pipeline_service import PipelineService
from app.services.project_service import ProjectPersistenceService
from app.services.requirement_intelligence import (
    build_structured_brief_sections,
    infer_project_type_profile,
)
from tests.test_groq_analyzer import _build_synthetic_multipage_pdf
from tests.test_projects_api import _DummyConn, _InMemoryStore, _build_in_memory_repositories, _now


def _mock_completion(payload: dict[str, object]) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)), finish_reason="stop")]
    )


class TestMultiSourceRequirementConsolidation:
    """Covers multi-source deduplication, attribution, contradictions, and platform context awareness."""

    @pytest.mark.anyio
    async def test_two_user_plus_twelve_pdf_with_two_overlaps_yields_twelve_unique_explicit_and_persists_into_brief(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        pdf_pages = [
            "\n".join(
                [
                    "Page 1 Core Access",
                    "1. Login functionality with SSO and email MFA.",
                    "2. User dashboard displaying active workstreams.",
                    "3. Role-based permissions for Admin, Manager, and Viewer.",
                    "4. Workspace tenant isolation across client accounts.",
                ]
            ),
            "\n".join(
                [
                    "Page 2 Workflows and Reporting",
                    "5. Approval workflow with multi-stage sign-off.",
                    "6. Audit log recording every status transition.",
                    "7. PDF and CSV report export per project.",
                    "8. Real-time webhook delivery on brief approval.",
                ]
            ),
            "\n".join(
                [
                    "Page 3 Security, Search and Storage",
                    "9. Encrypted S3 document storage with signed URLs.",
                    "10. Full-text search across requirements and briefs.",
                    "11. Automated nightly PostgreSQL backups.",
                    "12. WCAG 2.1 AA keyboard navigation compliance.",
                ]
            ),
        ]
        pdf_bytes = _build_synthetic_multipage_pdf(pdf_pages)
        extracted = await extract_document_content(
            pdf_bytes, file_format="PDF", max_chars=100_000, max_pages=20
        )
        assert extracted.extraction_status == "COMPLETED"
        assert extracted.page_count == 3

        doc_id = uuid4()
        doc_ctx = DocumentAnalysisContext(
            document_id=doc_id,
            filename="enterprise_portal_spec.pdf",
            file_format="PDF",
            page_count=extracted.page_count,
            extracted_text=extracted.extracted_text or "",
            page_segments=[
                DocumentSegmentInput(page=s.page, label=s.label, text=s.text)
                for s in extracted.page_segments
            ],
        )
        user_request = "Build a web application with Login functionality and User dashboard."

        pdf_items = [
            ("Login functionality", "1. Login functionality with SSO and email MFA.", 1, "Authentication & Authorization"),
            ("User dashboard", "2. User dashboard displaying active workstreams.", 1, "Dashboard & Analytics"),
            ("Role-based permissions", "3. Role-based permissions for Admin, Manager, and Viewer.", 1, "User Roles & Permissions"),
            ("Tenant isolation", "4. Workspace tenant isolation across client accounts.", 1, "Security & Privacy"),
            ("Approval workflow", "5. Approval workflow with multi-stage sign-off.", 2, "Core Workflows"),
            ("Audit logging", "6. Audit log recording every status transition.", 2, "Security & Privacy"),
            ("Report export", "7. PDF and CSV report export per project.", 2, "Core Workflows"),
            ("Webhook notifications", "8. Real-time webhook delivery on brief approval.", 2, "API Integrations"),
            ("Encrypted storage", "9. Encrypted S3 document storage with signed URLs.", 3, "Data Storage & Database"),
            ("Full-text search", "10. Full-text search across requirements and briefs.", 3, "Core Workflows"),
            ("Nightly backups", "11. Automated nightly PostgreSQL backups.", 3, "Performance & Reliability"),
            ("WCAG accessibility", "12. WCAG 2.1 AA keyboard navigation compliance.", 3, "Accessibility"),
        ]

        # Simulate AI returning both the 2 USER_INPUT items AND all 12 DOCUMENT items + 1 AI_INFERRED gap
        raw_reqs: list[dict[str, object]] = [
            {
                "id": "REQ-001",
                "title": "Login functionality",
                "description": "Users must log in.",
                "status": "CONFIRMED",
                "source_text": "Login functionality",
                "clarification_needed": False,
                "source_document_ref": None,
                "source_page": None,
                "source_label": "Client Request",
                "is_inferred": False,
                "category": "Authentication & Authorization",
                "priority": "HIGH",
                "source_type": "USER_INPUT",
            },
            {
                "id": "REQ-002",
                "title": "User dashboard",
                "description": "Display a dashboard.",
                "status": "CONFIRMED",
                "source_text": "User dashboard.",
                "clarification_needed": False,
                "source_document_ref": None,
                "source_page": None,
                "source_label": "Client Request",
                "is_inferred": False,
                "category": "Dashboard & Analytics",
                "priority": "HIGH",
                "source_type": "USER_INPUT",
            },
        ]
        for idx, (title, quote, page, cat) in enumerate(pdf_items, start=3):
            raw_reqs.append(
                {
                    "id": f"REQ-{idx:03d}",
                    "title": title,
                    "description": quote,
                    "status": "CONFIRMED",
                    "source_text": quote,
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": page,
                    "source_label": f"enterprise_portal_spec.pdf (p. {page})",
                    "is_inferred": False,
                    "category": cat,
                    "priority": "HIGH",
                    "source_type": "DOCUMENT",
                }
            )
        # Plus 1 context-aware AI recommendation (kept strictly separated as MISSING / AI_INFERRED)
        raw_reqs.append(
            {
                "id": "REQ-015",
                "title": "Rate Limiting & Brute-Force Protection",
                "description": "[AI-Recommended] Add authentication rate limiting and brute-force lockouts.",
                "status": "MISSING",
                "source_text": None,
                "clarification_needed": True,
                "source_document_ref": None,
                "source_page": None,
                "source_label": None,
                "is_inferred": True,
                "category": "Security & Privacy",
                "priority": "HIGH",
                "source_type": "AI_INFERRED",
            }
        )

        analysis_payload = {
            "original_request": user_request,
            "requirements": raw_reqs,
            "total_requirements": len(raw_reqs),
            "confirmed_count": 14,
            "unclear_count": 0,
            "missing_count": 1,
        }
        clarifications_payload = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "What login lockout threshold should apply for brute-force protection?",
                    "priority": "HIGH",
                    "reason": "Clarifies AI-recommended security hardening before build.",
                    "related_requirement_ids": ["REQ-013"],
                    "answered": False,
                    "answer": None,
                }
            ],
            "total_questions": 1,
            "high_priority_count": 1,
            "medium_priority_count": 0,
            "low_priority_count": 0,
        }
        brief_payload = {
            "title": "Enterprise SaaS Portal Brief",
            "summary": "Web application combining user-requested login and dashboard with 12 PDF specifications including RBAC, audit logs, S3 storage, search, backups, and WCAG compliance.",
            "objectives": [
                "Deliver SSO login and workstream dashboard",
                "Implement multi-stage approval workflow, audit logging, and WCAG 2.1 AA compliance from PDF specification",
            ],
            "scope_in": [
                "Login functionality with SSO and email MFA (enterprise_portal_spec.pdf, p. 1)",
                "User dashboard displaying active workstreams (enterprise_portal_spec.pdf, p. 1)",
                "Role-based permissions for Admin, Manager, and Viewer (enterprise_portal_spec.pdf, p. 1)",
                "Approval workflow and audit logging (enterprise_portal_spec.pdf, p. 2)",
                "Encrypted S3 document storage, full-text search, and nightly PostgreSQL backups (enterprise_portal_spec.pdf, p. 3)",
            ],
            "scope_out": [],
            "target_users": ["Admin", "Manager", "Viewer"],
            "constraints": [
                "WCAG 2.1 AA keyboard navigation compliance (enterprise_portal_spec.pdf, p. 3)",
                "Automated nightly PostgreSQL backups",
            ],
            "assumptions": [
                "[AI-Recommended] Rate Limiting & Brute-Force Protection pending confirmation.",
            ],
        }
        deliverables_payload = {
            "deliverables": [
                {
                    "id": "DEL-001",
                    "title": "SSO Login & RBAC Module",
                    "description": "Implement SSO login with MFA and Admin/Manager/Viewer roles.",
                    "category": "Backend",
                    "completed": False,
                    "related_requirement_ids": ["REQ-001", "REQ-003"],
                },
                {
                    "id": "DEL-002",
                    "title": "Encrypted S3 Storage & Search",
                    "description": "Configure signed S3 document URLs and full-text search index.",
                    "category": "Infrastructure",
                    "completed": False,
                    "related_requirement_ids": ["REQ-009", "REQ-010"],
                },
            ],
            "total_deliverables": 2,
        }

        captured_brief_prompt = ""

        async def _route(**kwargs: object) -> SimpleNamespace:
            nonlocal captured_brief_prompt
            schema_name = kwargs["response_format"]["json_schema"]["name"]
            if schema_name == "briefready_analysis_response":
                return _mock_completion(analysis_payload)
            if schema_name == "briefready_clarifications_response":
                return _mock_completion(clarifications_payload)
            if schema_name == "briefready_project_brief":
                captured_brief_prompt = kwargs["messages"][1]["content"]
                return _mock_completion(brief_payload)
            if schema_name == "briefready_deliverables_response":
                return _mock_completion(deliverables_payload)
            raise AssertionError(f"Unexpected schema call: {schema_name}")

        mock_client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(side_effect=_route)))
        )
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_only_key", client=mock_client)
        pipeline = PipelineService(
            analysis_service=AnalysisService(analyzer=analyzer),
            clarification_service=ClarificationService(generator=analyzer),
            brief_service=BriefService(generator=analyzer),
            deliverables_service=DeliverablesService(generator=analyzer),
        )

        # Persist through ProjectPersistenceService with attached COMPLETED PDF document
        store = _InMemoryStore()
        (
            projects_repo,
            runs_repo,
            _base_reqs_repo,
            clr_repo,
            briefs_repo,
            deliv_repo,
            versions_repo,
        ) = _build_in_memory_repositories(store)

        class _FullReqsRepo:
            async def create_batch(self, actor, *, project_id, analysis_run_id, requirements, connection=None):
                now_ts = _now()
                recs = [
                    RequirementRecord(
                        id=uuid4(),
                        project_id=project_id,
                        analysis_run_id=analysis_run_id,
                        req_code=req.id,
                        title=req.title,
                        description=req.description,
                        status=req.status,
                        source_text=None if req.status == RequirementStatus.MISSING else req.source_text,
                        clarification_needed=req.status != RequirementStatus.CONFIRMED,
                        display_order=idx,
                        source_document_id=None if req.status == RequirementStatus.MISSING else req.source_document_id,
                        source_page=None if req.status == RequirementStatus.MISSING else req.source_page,
                        source_label=req.source_label,
                        is_inferred=True if req.status == RequirementStatus.MISSING else req.is_inferred,
                        created_at=now_ts,
                        updated_at=now_ts,
                    )
                    for idx, req in enumerate(requirements)
                ]
                store.requirements[analysis_run_id] = recs
                return recs

            async def list_for_run(self, actor, *, project_id, analysis_run_id, connection=None):
                return list(store.requirements.get(analysis_run_id, []))

        reqs_repo = _FullReqsRepo()

        docs_by_id: dict = {}

        class _DocsRepo:
            async def list_completed_for_project(self, actor, project_id, *, connection=None):
                return [
                    d
                    for d in docs_by_id.values()
                    if d.project_id == project_id and d.extraction_status == "COMPLETED" and d.extracted_text
                ]

            async def list_for_project(self, actor, project_id, *, connection=None):
                return [d for d in docs_by_id.values() if d.project_id == project_id]

            async def attach_analysis_run(self, actor, project_id, doc_ids, *, analysis_run_id, connection=None):
                for did in doc_ids:
                    if did in docs_by_id:
                        d = docs_by_id[did]
                        docs_by_id[did] = ProjectDocumentRecord(
                            id=d.id,
                            project_id=d.project_id,
                            analysis_run_id=analysis_run_id,
                            filename=d.filename,
                            mime_type=d.mime_type,
                            file_format=d.file_format,
                            file_size_bytes=d.file_size_bytes,
                            page_count=d.page_count,
                            extracted_char_count=d.extracted_char_count,
                            extraction_status=d.extraction_status,
                            storage_key=d.storage_key,
                            content_sha256=d.content_sha256,
                            extracted_text=d.extracted_text,
                            page_segments=d.page_segments,
                            error_code=d.error_code,
                            error_message=d.error_message,
                            processed_at=d.processed_at,
                            created_at=d.created_at,
                            updated_at=d.updated_at,
                        )

        service = ProjectPersistenceService(
            pipeline_service=pipeline,
            brief_service=BriefService(generator=analyzer),
            projects_repo=projects_repo,
            runs_repo=runs_repo,
            requirements_repo=reqs_repo,
            clarifications_repo=clr_repo,
            briefs_repo=briefs_repo,
            deliverables_repo=deliv_repo,
            brief_versions_repo=versions_repo,
            documents_repo=_DocsRepo(),
        )
        actor = DbActor.authenticated(uuid4())

        created = await service.create_project(
            SimpleNamespace(is_authenticated=True, user=SimpleNamespace(id=actor.user_id), claim_token_hash=None),
            ProjectCreateRequest(original_text=user_request, project_context="B2B web application"),
        )
        project_id = created.project.id
        now = _now()
        docs_by_id[doc_id] = ProjectDocumentRecord(
            id=doc_id,
            project_id=project_id,
            analysis_run_id=None,
            filename="enterprise_portal_spec.pdf",
            mime_type="application/pdf",
            file_format="PDF",
            file_size_bytes=len(pdf_bytes),
            page_count=extracted.page_count,
            extracted_char_count=extracted.extracted_char_count,
            extraction_status="COMPLETED",
            storage_key=f"{project_id}/{doc_id}.pdf",
            content_sha256="a" * 64,
            extracted_text=extracted.extracted_text,
            page_segments=[
                DocumentPageSegmentRecord(page=s.page, label=s.label, text=s.text, char_count=s.char_count)
                for s in extracted.page_segments
            ],
            error_code=None,
            error_message=None,
            processed_at=now,
            created_at=now,
            updated_at=now,
        )
        monkeypatch.setattr("app.services.project_service.tenant_transaction", lambda **kwargs: _make_tx_cm())

        await service.generate_for_existing_project(actor, project_id)
        reloaded = await service.get_workspace(actor, project_id)

        # 1. 2 user + 12 PDF with 2 overlaps -> 12 explicit requirements (+1 AI_INFERRED = 13 total, NOT 14 explicit)
        explicit_reqs = [r for r in reloaded.current_analysis_run.analysis.requirements if not r.is_inferred]
        ai_reqs = [r for r in reloaded.current_analysis_run.analysis.requirements if r.is_inferred]
        assert len(explicit_reqs) == 12
        assert len(ai_reqs) == 1
        assert ai_reqs[0].source_type == "AI_INFERRED"
        assert ai_reqs[0].status == RequirementStatus.MISSING
        assert ai_reqs[0].source_text is None

        # 2. Both overlapped requirements retain document ID/page AND user-request corroboration
        assert explicit_reqs[0].source_document_id == doc_id
        assert explicit_reqs[0].source_page == 1
        assert "+ Client Request" in (explicit_reqs[0].source_label or "")
        assert explicit_reqs[1].source_document_id == doc_id
        assert "+ Client Request" in (explicit_reqs[1].source_label or "")
        assert all(r.source_type == "DOCUMENT" for r in explicit_reqs)
        assert [r.source_page for r in explicit_reqs] == [1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3]

        # 3. Document-extracted items reached the brief prompt AND persisted brief + 13-section report
        assert "DOCUMENT_EXTRACTED_REQUIREMENTS" in captured_brief_prompt
        assert "Encrypted S3 document storage" in " ".join(reloaded.current_brief.brief.scope_in)
        assert "WCAG 2.1 AA" in " ".join(reloaded.current_brief.brief.constraints)
        assert len(reloaded.deliverables) == 2
        assert len(reloaded.clarifications) == 1

        sections = build_structured_brief_sections(
            original_text=user_request,
            project_context="B2B web application",
            analysis=reloaded.current_analysis_run.analysis,
            brief=reloaded.current_brief.brief,
            clarifications=reloaded.clarifications,
            deliverables=reloaded.deliverables,
            document_contexts=[doc_ctx],
        )
        assert len(sections) == 13
        assert len(sections["Document-Extracted Requirements"]) == 12
        assert len(sections["AI-Recommended Requirements"]) == 1
        assert any("enterprise_portal_spec.pdf" in line for line in sections["Source Evidence and Page References"])
        # Version snapshot retained all consolidated requirements and zero duplicate projects created
        assert len(store.projects) == 1
        assert len(store.brief_versions[project_id]) >= 1
        assert store.brief_versions[project_id][0].requirements_snapshot[0]["source_type"] == "DOCUMENT"

    def test_all_document_segments_proportional_budget_and_context_aware_project_profiles(self) -> None:
        # 1. Verify large multi-page document preserves coverage across every page under tight char budget
        segments = [
            DocumentSegmentInput(page=i, label=f"Page {i}", text=f"Page {i} milestone requirement clause {i} " + ("x" * 400))
            for i in range(1, 6)
        ]
        doc = DocumentAnalysisContext(
            document_id=uuid4(),
            filename="five_pages.pdf",
            file_format="PDF",
            page_count=5,
            extracted_text="\n\n".join(f"[Page {s.page}]\n{s.text}" for s in segments),
            page_segments=segments,
        )
        block, _ = _build_document_context_block([doc], max_total_chars=1200)
        for p in range(1, 6):
            assert f"[Page {p}]" in block

        # 2. Verify context-aware project classification separates Web, Mobile, and static Website
        web_profile = infer_project_type_profile(
            "Build a B2B SaaS web portal with user logins and reporting.",
            project_context="Web application",
        )
        assert web_profile.project_type == "Web Application"
        assert "Authentication & Authorization" in web_profile.relevant_categories
        assert "Mobile Offline, Device Permissions & Store Compliance" not in web_profile.relevant_categories

        mobile_profile = infer_project_type_profile(
            "Create an Android and iOS mobile app for field technicians with offline mode.",
            project_context="Mobile application",
        )
        assert "Mobile" in mobile_profile.project_type
        assert "Android" in mobile_profile.platforms
        assert "iOS" in mobile_profile.platforms
        assert "Mobile Offline, Device Permissions & Store Compliance" in mobile_profile.relevant_categories
        assert "Notifications" in mobile_profile.relevant_categories

        site_profile = infer_project_type_profile(
            "Build a simple static portfolio website with a contact page.",
            project_context="Photography brochure website",
        )
        assert site_profile.project_type == "Website"
        assert "Authentication & Authorization" not in site_profile.relevant_categories
        assert "Responsive Design" in site_profile.relevant_categories

    @pytest.mark.anyio
    async def test_contradictory_requirements_trigger_conflict_clarification_and_rejects_fabricated_evidence(self) -> None:
        doc_id = uuid4()
        doc = DocumentAnalysisContext(
            document_id=doc_id,
            filename="schedule_spec.pdf",
            file_format="PDF",
            page_count=1,
            extracted_text="[Page 1]\nThe mandatory delivery deadline is December 15, 2026.",
            page_segments=[
                DocumentSegmentInput(
                    page=1,
                    label="Page 1",
                    text="The mandatory delivery deadline is December 15, 2026.",
                )
            ],
        )
        user_req = "We plan to launch on March 1, 2027."
        conflict_payload = {
            "original_request": user_req,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Conflicting Launch Deadline",
                    "description": "Conflict: user input states March 1, 2027 whereas schedule_spec.pdf states December 15, 2026.",
                    "status": "UNCLEAR",
                    "source_text": "The mandatory delivery deadline is December 15, 2026.",
                    "clarification_needed": True,
                    "source_document_ref": "DOC-1",
                    "source_page": 1,
                    "source_label": "schedule_spec.pdf (p. 1)",
                    "is_inferred": False,
                    "category": "Conflict",
                    "priority": "HIGH",
                    "source_type": "DOCUMENT",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 0,
            "unclear_count": 1,
            "missing_count": 0,
        }
        clar_payload = {
            "questions": [
                {
                    "id": "CLR-001",
                    "question": "Your request states March 1, 2027 while schedule_spec.pdf specifies December 15, 2026 — which launch date applies?",
                    "priority": "HIGH",
                    "reason": "Resolves contradiction between user input and uploaded specification.",
                    "related_requirement_ids": ["REQ-001"],
                    "answered": False,
                    "answer": None,
                }
            ],
            "total_questions": 1,
            "high_priority_count": 1,
            "medium_priority_count": 0,
            "low_priority_count": 0,
        }

        analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            client=SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(
                        create=AsyncMock(
                            side_effect=[
                                _mock_completion(conflict_payload),
                                _mock_completion(clar_payload),
                            ]
                        )
                    )
                )
            ),
        )
        analysis = await analyzer.analyze_request(
            ClientRequest(original_text=user_req),
            document_contexts=[doc],
        )
        assert analysis.requirements[0].status == RequirementStatus.UNCLEAR
        assert analysis.requirements[0].category == "Conflict"
        assert analysis.requirements[0].source_document_id == doc_id

        clarifications = await analyzer.generate_clarifications(analysis)
        assert clarifications.total_questions == 1
        assert clarifications.questions[0].related_requirement_ids == ["REQ-001"]

        # Fabricated citation for missing evidence still fails strict grounding
        fabricated_payload = {
            "original_request": user_req,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "SSO Auth",
                    "description": "Okta SSO integration.",
                    "status": "CONFIRMED",
                    "source_text": "Must use Okta SAML SSO with hardware tokens",
                    "clarification_needed": False,
                    "source_document_ref": "DOC-1",
                    "source_page": 1,
                    "source_label": "schedule_spec.pdf (p. 1)",
                    "is_inferred": False,
                    "category": "Authentication & Authorization",
                    "priority": "HIGH",
                    "source_type": "DOCUMENT",
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        bad_analyzer = GroqAIAnalyzer(
            api_key="gsk_mock_only_key",
            client=SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(
                        create=AsyncMock(return_value=_mock_completion(fabricated_payload))
                    )
                )
            ),
        )
        with pytest.raises(AIProviderError, match="ungrounded source evidence"):
            await bad_analyzer.analyze_request(
                ClientRequest(original_text=user_req),
                document_contexts=[doc],
            )


def _make_tx_cm():
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _cm():
        yield _DummyConn()

    return _cm()
