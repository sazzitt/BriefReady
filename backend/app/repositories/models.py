"""Typed domain record models for persisted BriefReady database entities."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from app.schemas.analysis import AnalysisResponse
from app.schemas.output_models import (
    ClarificationPriority,
    ClarificationQuestion,
    DeliverableItem,
    ProjectBrief,
)
from app.schemas.requirement import Requirement, RequirementStatus

ProjectStatus = Literal["DRAFT", "ANALYZED", "IN_CLARIFICATION", "BRIEF_READY", "ARCHIVED"]
BriefSourceType = Literal["AI_GENERATED", "USER_EDITED", "CLARIFICATION_SYNC", "RESTORED"]
DocumentFormat = Literal["PDF", "DOCX"]
DocumentExtractionStatus = Literal[
    "PENDING",
    "PROCESSING",
    "COMPLETED",
    "FAILED",
    "OCR_REQUIRED",
    "UNSUPPORTED",
]
ApprovalStatus = Literal["NONE", "PENDING_REVIEW", "APPROVED", "CHANGES_REQUESTED"]
ReviewDecision = Literal["APPROVED", "CHANGES_REQUESTED"]
ShareLinkStatus = Literal["ACTIVE", "EXPIRED", "REVOKED"]
CommentAuthorRole = Literal["CLIENT", "OWNER"]
ClientClarificationStatus = Literal["OPEN", "ANSWERED", "RESOLVED"]

VALID_PROJECT_STATUSES: frozenset[str] = frozenset(
    {"DRAFT", "ANALYZED", "IN_CLARIFICATION", "BRIEF_READY", "ARCHIVED"}
)
VALID_BRIEF_SOURCE_TYPES: frozenset[str] = frozenset(
    {"AI_GENERATED", "USER_EDITED", "CLARIFICATION_SYNC", "RESTORED"}
)
VALID_DOCUMENT_FORMATS: frozenset[str] = frozenset({"PDF", "DOCX"})
VALID_DOCUMENT_EXTRACTION_STATUSES: frozenset[str] = frozenset(
    {"PENDING", "PROCESSING", "COMPLETED", "FAILED", "OCR_REQUIRED", "UNSUPPORTED"}
)
VALID_APPROVAL_STATUSES: frozenset[str] = frozenset(
    {"NONE", "PENDING_REVIEW", "APPROVED", "CHANGES_REQUESTED"}
)
VALID_REVIEW_DECISIONS: frozenset[str] = frozenset({"APPROVED", "CHANGES_REQUESTED"})
VALID_COMMENT_AUTHOR_ROLES: frozenset[str] = frozenset({"CLIENT", "OWNER"})
VALID_CLIENT_CLARIFICATION_STATUSES: frozenset[str] = frozenset(
    {"OPEN", "ANSWERED", "RESOLVED"}
)


@dataclass(frozen=True, slots=True)
class UserRecord:
    """Persisted row from public.users."""

    id: UUID
    email: str
    full_name: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ProjectRecord:
    """Persisted row from public.projects (never exposes claim_token_hash)."""

    id: UUID
    user_id: UUID | None
    claim_expires_at: datetime | None
    title: str
    original_text: str
    project_context: str | None
    status: ProjectStatus
    created_at: datetime
    updated_at: datetime
    approval_status: ApprovalStatus = "NONE"


@dataclass(frozen=True, slots=True)
class RequirementRecord:
    """Persisted row from public.requirements."""

    id: UUID
    project_id: UUID
    analysis_run_id: UUID
    req_code: str
    title: str
    description: str
    status: RequirementStatus
    source_text: str | None
    clarification_needed: bool
    display_order: int
    created_at: datetime
    updated_at: datetime
    source_document_id: UUID | None = None
    source_page: int | None = None
    source_label: str | None = None
    is_inferred: bool = False

    def to_schema(self) -> Requirement:
        """Convert persisted record into API Requirement schema."""
        return Requirement(
            id=self.req_code,
            title=self.title,
            description=self.description,
            status=self.status,
            source_text=self.source_text,
            clarification_needed=self.clarification_needed,
            source_document_id=self.source_document_id,
            source_page=self.source_page,
            source_label=self.source_label,
            is_inferred=self.is_inferred,
        )


@dataclass(frozen=True, slots=True)
class AnalysisRunRecord:
    """Persisted row from public.analysis_runs."""

    id: UUID
    project_id: UUID
    version: int
    model_name: str
    total_requirements: int
    confirmed_count: int
    unclear_count: int
    missing_count: int
    response_snapshot: dict[str, object]
    is_current: bool
    created_at: datetime
    updated_at: datetime

    def to_schema(self, requirements: list[RequirementRecord] | None = None) -> AnalysisResponse:
        """Convert to AnalysisResponse using live requirement rows or stored snapshot."""
        if requirements is not None:
            original_request = str(self.response_snapshot.get("original_request") or "")
            snapshot_by_code: dict[str, dict[str, object]] = {}
            raw_reqs = self.response_snapshot.get("requirements")
            if isinstance(raw_reqs, list):
                for entry in raw_reqs:
                    if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                        snapshot_by_code[entry["id"]] = entry

            items: list[Requirement] = []
            for item in requirements:
                schema = item.to_schema()
                snap = snapshot_by_code.get(item.req_code)
                updates: dict[str, object] = {}
                if snap is not None:
                    raw_cat = snap.get("category")
                    if isinstance(raw_cat, str) and raw_cat.strip():
                        updates["category"] = raw_cat.strip()[:100]
                    raw_prio = snap.get("priority")
                    if raw_prio in {"HIGH", "MEDIUM", "LOW"}:
                        updates["priority"] = raw_prio
                    raw_src_type = snap.get("source_type")
                    if raw_src_type in {"USER_INPUT", "DOCUMENT", "AI_INFERRED"}:
                        updates["source_type"] = raw_src_type
                if "source_type" not in updates and schema.source_type is None:
                    if schema.is_inferred or (
                        schema.status == RequirementStatus.MISSING and schema.source_text is None
                    ):
                        updates["source_type"] = "AI_INFERRED"
                    elif schema.source_document_id is not None:
                        updates["source_type"] = "DOCUMENT"
                    else:
                        updates["source_type"] = "USER_INPUT"
                items.append(schema.model_copy(update=updates) if updates else schema)

            return AnalysisResponse(
                original_request=original_request,
                requirements=items,
                total_requirements=len(items),
                confirmed_count=sum(
                    1 for item in items if item.status == RequirementStatus.CONFIRMED
                ),
                unclear_count=sum(
                    1 for item in items if item.status == RequirementStatus.UNCLEAR
                ),
                missing_count=sum(
                    1 for item in items if item.status == RequirementStatus.MISSING
                ),
            )
        return AnalysisResponse.model_validate(self.response_snapshot)


@dataclass(frozen=True, slots=True)
class ClarificationRecord:
    """Persisted row from public.clarification_questions with linked req_codes."""

    id: UUID
    project_id: UUID
    analysis_run_id: UUID
    question_code: str
    question: str
    priority: ClarificationPriority
    reason: str
    answered: bool
    answer: str | None
    answered_at: datetime | None
    display_order: int
    related_requirement_ids: list[str]
    created_at: datetime
    updated_at: datetime

    def to_schema(self) -> ClarificationQuestion:
        """Convert persisted record into API ClarificationQuestion schema."""
        return ClarificationQuestion(
            id=self.question_code,
            question=self.question,
            priority=self.priority,
            reason=self.reason,
            related_requirement_ids=list(self.related_requirement_ids),
            answered=self.answered,
            answer=self.answer,
        )


@dataclass(frozen=True, slots=True)
class ProjectBriefRecord:
    """Persisted row from public.project_briefs."""

    id: UUID
    project_id: UUID
    analysis_run_id: UUID | None
    version: int
    is_current: bool
    source_type: BriefSourceType
    title: str
    summary: str
    objectives: list[str]
    scope_in: list[str]
    scope_out: list[str]
    target_users: list[str]
    constraints: list[str]
    assumptions: list[str]
    created_at: datetime
    updated_at: datetime
    revision_note: str | None = None
    restored_from_version: int | None = None

    def to_schema(self) -> ProjectBrief:
        """Convert persisted record into API ProjectBrief schema."""
        return ProjectBrief(
            title=self.title,
            summary=self.summary,
            objectives=list(self.objectives),
            scope_in=list(self.scope_in),
            scope_out=list(self.scope_out),
            target_users=list(self.target_users),
            constraints=list(self.constraints),
            assumptions=list(self.assumptions),
        )


@dataclass(frozen=True, slots=True)
class DeliverableRecord:
    """Persisted row from public.deliverables with linked req_codes."""

    id: UUID
    project_id: UUID
    project_brief_id: UUID | None
    deliverable_code: str
    title: str
    description: str
    category: str | None
    completed: bool
    completed_at: datetime | None
    is_active: bool
    display_order: int
    related_requirement_ids: list[str]
    created_at: datetime
    updated_at: datetime

    def to_schema(self) -> DeliverableItem:
        """Convert persisted record into API DeliverableItem schema."""
        return DeliverableItem(
            id=self.deliverable_code,
            title=self.title,
            description=self.description,
            category=self.category,
            completed=self.completed,
            related_requirement_ids=list(self.related_requirement_ids),
        )


@dataclass(frozen=True, slots=True)
class ProjectBriefVersionRecord:
    """Persisted immutable snapshot row from public.project_brief_versions."""

    id: UUID
    project_id: UUID
    project_brief_id: UUID
    analysis_run_id: UUID | None
    version_number: int
    change_source: BriefSourceType
    change_reason: str | None
    restored_from_version: int | None
    content_hash: str
    brief_snapshot: dict[str, Any]
    requirements_snapshot: list[dict[str, Any]]
    clarifications_snapshot: list[dict[str, Any]]
    deliverables_snapshot: list[dict[str, Any]]
    created_at: datetime

    def to_brief_schema(self) -> ProjectBrief:
        """Reconstruct typed ProjectBrief from stored brief_snapshot JSONB."""
        return ProjectBrief.model_validate(self.brief_snapshot)


@dataclass(frozen=True, slots=True)
class DocumentPageSegmentRecord:
    """Extracted page or section segment from an uploaded document."""

    page: int
    label: str
    text: str
    char_count: int


@dataclass(frozen=True, slots=True)
class ProjectDocumentRecord:
    """Persisted row from public.project_documents (storage_key stays internal)."""

    id: UUID
    project_id: UUID
    analysis_run_id: UUID | None
    filename: str
    mime_type: str
    file_format: DocumentFormat
    file_size_bytes: int
    page_count: int | None
    extracted_char_count: int
    extraction_status: DocumentExtractionStatus
    storage_key: str | None
    content_sha256: str | None
    extracted_text: str | None
    page_segments: list[DocumentPageSegmentRecord]
    error_code: str | None
    error_message: str | None
    processed_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ProjectShareLinkRecord:
    """Persisted row from public.project_share_links (token_hash never exposed)."""

    id: UUID
    project_id: UUID
    label: str | None
    allow_clarifications: bool
    is_active: bool
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime
    updated_at: datetime

    def derive_status(self, *, now: datetime) -> ShareLinkStatus:
        """Compute clean status label from revocation, active flag, and expiry."""
        if not self.is_active or self.revoked_at is not None:
            return "REVOKED"
        if self.expires_at <= now:
            return "EXPIRED"
        return "ACTIVE"


@dataclass(frozen=True, slots=True)
class ProjectBriefReviewRecord:
    """Persisted immutable row from public.project_brief_reviews (owner view)."""

    id: UUID
    project_id: UUID
    project_brief_id: UUID
    share_link_id: UUID | None
    brief_version: int
    decision: ReviewDecision
    reviewer_name: str
    reviewer_email: str | None
    feedback: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SharedProjectContextRecord:
    """Output of SECURITY DEFINER public.get_shared_project_context()."""

    project_id: UUID
    title: str
    approval_status: ApprovalStatus
    allow_clarifications: bool
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class SharedBriefRecord:
    """Output of SECURITY DEFINER public.get_shared_current_brief()."""

    id: UUID
    version: int
    source_type: BriefSourceType
    title: str
    summary: str
    objectives: list[str]
    scope_in: list[str]
    scope_out: list[str]
    target_users: list[str]
    constraints: list[str]
    assumptions: list[str]
    revision_note: str | None
    restored_from_version: int | None
    created_at: datetime
    updated_at: datetime

    def to_schema(self) -> ProjectBrief:
        return ProjectBrief(
            title=self.title,
            summary=self.summary,
            objectives=list(self.objectives),
            scope_in=list(self.scope_in),
            scope_out=list(self.scope_out),
            target_users=list(self.target_users),
            constraints=list(self.constraints),
            assumptions=list(self.assumptions),
        )


@dataclass(frozen=True, slots=True)
class SharedClarificationRecord:
    """Output of SECURITY DEFINER public.list_shared_clarifications() / answer RPC."""

    id: UUID
    question_code: str
    question: str
    priority: ClarificationPriority
    reason: str
    answered: bool
    answer: str | None
    answered_at: datetime | None
    display_order: int


@dataclass(frozen=True, slots=True)
class SharedReviewRecord:
    """Output of SECURITY DEFINER public.list_shared_brief_reviews() / submit RPC (no email)."""

    id: UUID
    project_brief_id: UUID
    brief_version: int
    decision: ReviewDecision
    reviewer_name: str
    feedback: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ProjectCommentRecord:
    """Persisted comment row from public.project_comments (owner workspace view)."""

    id: UUID
    project_id: UUID
    share_link_id: UUID
    share_link_label: str | None
    parent_comment_id: UUID | None
    author_role: CommentAuthorRole
    author_name: str
    body: str
    owner_read_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SharedCommentRecord:
    """Sanitized share-link comment output from SECURITY DEFINER RPCs."""

    id: UUID
    parent_comment_id: UUID | None
    author_role: CommentAuthorRole
    author_name: str
    body: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ClientClarificationRequestRecord:
    """Persisted client-initiated clarification request (owner workspace view)."""

    id: UUID
    project_id: UUID
    share_link_id: UUID
    share_link_label: str | None
    requester_name: str
    question: str
    context_note: str | None
    status: ClientClarificationStatus
    owner_response: str | None
    responded_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class SharedClarificationRequestRecord:
    """Sanitized share-link clarification request output from SECURITY DEFINER RPCs."""

    id: UUID
    requester_name: str
    question: str
    context_note: str | None
    status: ClientClarificationStatus
    owner_response: str | None
    responded_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class GenerationJobRecord:
    """Persisted background AI generation job row from public.generation_jobs."""

    id: UUID
    project_id: UUID
    status: str
    stage: str
    error_code: str | None
    error_message: str | None
    started_at: datetime
    updated_at: datetime
    completed_at: datetime | None
