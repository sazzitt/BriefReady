"""Pydantic request and response schemas for persisted projects and workspaces."""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, StringConstraints, model_validator

from app.repositories.models import (
    AnalysisRunRecord,
    ApprovalStatus,
    BriefSourceType,
    ClarificationRecord,
    ClientClarificationRequestRecord,
    ClientClarificationStatus,
    CommentAuthorRole,
    DeliverableRecord,
    DocumentExtractionStatus,
    DocumentFormat,
    DocumentPageSegmentRecord,
    ProjectBriefRecord,
    ProjectBriefReviewRecord,
    ProjectBriefVersionRecord,
    ProjectCommentRecord,
    ProjectDocumentRecord,
    ProjectRecord,
    ProjectShareLinkRecord,
    ProjectStatus,
    RequirementRecord,
    ReviewDecision,
    ShareLinkStatus,
    SharedBriefRecord,
    SharedClarificationRecord,
    SharedClarificationRequestRecord,
    SharedCommentRecord,
    SharedProjectContextRecord,
    SharedReviewRecord,
)
from app.schemas.analysis import AnalysisResponse
from app.schemas.common import (
    LongTextStr,
    OptionalContextStr,
    OptionalTextStr,
    TitleStr,
    _blank_to_none,
)

OptionalRevisionNoteStr = Annotated[
    str | None,
    StringConstraints(max_length=300),
    AfterValidator(_blank_to_none),
]
from app.schemas.output_models import (
    ClarificationQuestion,
    DeliverableItem,
    ProjectBrief,
)


class ProjectCreateRequest(BaseModel):
    """Input payload for creating a persistent BriefReady project."""

    title: TitleStr | None = Field(
        default=None,
        description="Optional short title; derived automatically from original_text if omitted.",
    )
    original_text: LongTextStr = Field(
        ...,
        description="Raw unstructured client project request text.",
    )
    project_context: OptionalContextStr = Field(
        default=None,
        description="Optional project domain or constraint context.",
    )


class ProjectUpdateRequest(BaseModel):
    """Patch payload updating allowed mutable fields on an owned project."""

    title: TitleStr | None = None
    original_text: LongTextStr | None = None
    project_context: OptionalContextStr = None
    status: ProjectStatus | None = None


class ProjectSummaryResponse(BaseModel):
    """Public project metadata (never includes claim_token_hash)."""

    id: UUID
    title: str
    original_text: str
    project_context: str | None
    status: ProjectStatus
    approval_status: ApprovalStatus = "NONE"
    is_anonymous: bool
    claim_expires_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, record: ProjectRecord) -> ProjectSummaryResponse:
        """Convert persisted ProjectRecord into API summary response."""
        return cls(
            id=record.id,
            title=record.title,
            original_text=record.original_text,
            project_context=record.project_context,
            status=record.status,
            approval_status=record.approval_status,
            is_anonymous=record.user_id is None,
            claim_expires_at=record.claim_expires_at,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class ProjectCreateResponse(BaseModel):
    """Response returned when creating a new project."""

    project: ProjectSummaryResponse
    claim_token: str | None = Field(
        default=None,
        description="Single-display raw claim token issued for newly created anonymous projects.",
    )


class ProjectListResponse(BaseModel):
    """Paginated list of projects accessible to the active caller."""

    projects: list[ProjectSummaryResponse]
    total: int = Field(..., ge=0)


class PersistedAnalysisRunResponse(BaseModel):
    """Persisted versioned AnalysisResponse snapshot."""

    id: UUID
    version: int
    model_name: str
    is_current: bool
    analysis: AnalysisResponse
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_records(
        cls,
        run: AnalysisRunRecord,
        requirements: list[RequirementRecord] | None = None,
    ) -> PersistedAnalysisRunResponse:
        return cls(
            id=run.id,
            version=run.version,
            model_name=run.model_name,
            is_current=run.is_current,
            analysis=run.to_schema(requirements),
            created_at=run.created_at,
            updated_at=run.updated_at,
        )


class PersistedClarificationItem(ClarificationQuestion):
    """Clarification question augmented with database row identity and timestamp."""

    db_id: UUID
    answered_at: datetime | None = None

    @classmethod
    def from_record(cls, record: ClarificationRecord) -> PersistedClarificationItem:
        return cls(
            db_id=record.id,
            id=record.question_code,
            question=record.question,
            priority=record.priority,
            reason=record.reason,
            related_requirement_ids=list(record.related_requirement_ids),
            answered=record.answered,
            answer=record.answer,
            answered_at=record.answered_at,
        )


class PersistedBriefResponse(BaseModel):
    """Persisted versioned ProjectBrief response."""

    id: UUID
    version: int
    is_current: bool
    source_type: BriefSourceType
    revision_note: str | None = None
    restored_from_version: int | None = None
    analysis_run_id: UUID | None
    brief: ProjectBrief
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, record: ProjectBriefRecord) -> PersistedBriefResponse:
        return cls(
            id=record.id,
            version=record.version,
            is_current=record.is_current,
            source_type=record.source_type,
            revision_note=record.revision_note,
            restored_from_version=record.restored_from_version,
            analysis_run_id=record.analysis_run_id,
            brief=record.to_schema(),
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class PersistedDeliverableItem(DeliverableItem):
    """Deliverable item augmented with database row identity and completion timestamp."""

    db_id: UUID
    completed_at: datetime | None = None

    @classmethod
    def from_record(cls, record: DeliverableRecord) -> PersistedDeliverableItem:
        return cls(
            db_id=record.id,
            id=record.deliverable_code,
            title=record.title,
            description=record.description,
            category=record.category,
            completed=record.completed,
            completed_at=record.completed_at,
            related_requirement_ids=list(record.related_requirement_ids),
        )


class DocumentPageSegmentResponse(BaseModel):
    """Readable extracted segment (page for PDF, heading section for DOCX)."""

    page: int = Field(..., ge=1)
    label: str
    text: str
    char_count: int = Field(..., ge=0)

    @classmethod
    def from_record(cls, record: DocumentPageSegmentRecord) -> DocumentPageSegmentResponse:
        return cls(
            page=record.page,
            label=record.label,
            text=record.text,
            char_count=record.char_count,
        )


class DocumentSummaryResponse(BaseModel):
    """Safe project document metadata (never exposes server storage keys or paths)."""

    id: UUID
    project_id: UUID
    analysis_run_id: UUID | None = None
    filename: str
    mime_type: str
    file_format: DocumentFormat
    file_size_bytes: int
    page_count: int | None = None
    extracted_char_count: int
    extraction_status: DocumentExtractionStatus
    error_code: str | None = None
    error_message: str | None = None
    processed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    deduplicated: bool = False

    @classmethod
    def from_record(
        cls,
        record: ProjectDocumentRecord,
        *,
        deduplicated: bool = False,
    ) -> DocumentSummaryResponse:
        return cls(
            id=record.id,
            project_id=record.project_id,
            analysis_run_id=record.analysis_run_id,
            filename=record.filename,
            mime_type=record.mime_type,
            file_format=record.file_format,
            file_size_bytes=record.file_size_bytes,
            page_count=record.page_count,
            extracted_char_count=record.extracted_char_count,
            extraction_status=record.extraction_status,
            error_code=record.error_code,
            error_message=record.error_message,
            processed_at=record.processed_at,
            created_at=record.created_at,
            updated_at=record.updated_at,
            deduplicated=deduplicated,
        )


class DocumentListResponse(BaseModel):
    """List of documents attached to a project."""

    project_id: UUID
    documents: list[DocumentSummaryResponse] = Field(default_factory=list)
    total: int = Field(..., ge=0)


class DocumentContentResponse(BaseModel):
    """Authorized view of extracted document text, page segments, and attributed requirements."""

    document: DocumentSummaryResponse
    extracted_text: str | None = None
    page_segments: list[DocumentPageSegmentResponse] = Field(default_factory=list)
    attributed_requirements: list[dict[str, Any]] = Field(default_factory=list)

    @classmethod
    def from_records(
        cls,
        record: ProjectDocumentRecord,
        attributed_requirements: list[RequirementRecord] | None = None,
    ) -> DocumentContentResponse:
        req_items = [
            req.to_schema().model_dump(mode="json")
            for req in (attributed_requirements or [])
        ]
        return cls(
            document=DocumentSummaryResponse.from_record(record),
            extracted_text=record.extracted_text,
            page_segments=[
                DocumentPageSegmentResponse.from_record(seg)
                for seg in record.page_segments
            ],
            attributed_requirements=req_items,
        )


class ProjectWorkspaceResponse(BaseModel):
    """Complete hydrated BriefReady project workspace."""

    project: ProjectSummaryResponse
    current_analysis_run: PersistedAnalysisRunResponse | None = None
    clarifications: list[PersistedClarificationItem] = Field(default_factory=list)
    current_brief: PersistedBriefResponse | None = None
    deliverables: list[PersistedDeliverableItem] = Field(default_factory=list)
    documents: list[DocumentSummaryResponse] = Field(default_factory=list)


class ProjectGenerateResponse(BaseModel):
    """Response returned when creating and generating a persistent project workspace."""

    workspace: ProjectWorkspaceResponse
    claim_token: str | None = Field(
        default=None,
        description="Single-display raw claim token issued if created anonymously without an existing token.",
    )


class ProjectClaimResponse(BaseModel):
    """Response returned after claiming an anonymous project under an authenticated account."""

    project: ProjectSummaryResponse


class JudgeDemoLoginResponse(BaseModel):
    """Supabase Auth session issued server-side for the dedicated judge demo account."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int | None = None
    user_id: UUID
    email: str
    full_name: str | None = None
    is_demo: bool = True


class JudgeSampleProjectResponse(BaseModel):
    """Hydrated ShopEase demo workspace with idempotent reuse flags."""

    workspace: ProjectWorkspaceResponse
    reused_project: bool = False
    reused_document: bool = False
    sample_pdf_filename: str


class ClarificationAnswerRequest(BaseModel):
    """Payload to record or clear an answer on a persisted clarification question."""

    answered: bool = True
    answer: OptionalTextStr = None
    sync_brief: bool = Field(
        default=False,
        description="When True, record a synchronized brief version if the answer materially updates the brief.",
    )

    @model_validator(mode="after")
    def validate_answer_requirement(self) -> ClarificationAnswerRequest:
        if self.answered and not self.answer:
            raise ValueError("answer must be non-empty when answered is True.")
        if not self.answered:
            self.answer = None
        return self


class BriefUpdateRequest(BaseModel):
    """Payload for saving a user-edited ProjectBrief version."""

    brief: ProjectBrief
    revision_note: OptionalRevisionNoteStr = Field(
        default=None,
        description="Optional short description of what changed in this revision.",
    )


class BriefRestoreRequest(BaseModel):
    """Optional payload when restoring a historical brief version as a new version."""

    revision_note: OptionalRevisionNoteStr = Field(
        default=None,
        description="Optional reason for restoring the historical version.",
    )


class BriefVersionSummaryResponse(BaseModel):
    """Metadata summary for a single historical or current brief version."""

    id: UUID
    project_id: UUID
    project_brief_id: UUID
    version: int
    is_current: bool
    change_source: BriefSourceType
    change_reason: str | None = None
    restored_from_version: int | None = None
    content_hash: str
    title: str
    analysis_run_id: UUID | None = None
    created_at: datetime

    @classmethod
    def from_records(
        cls,
        version_record: ProjectBriefVersionRecord,
        *,
        is_current: bool,
    ) -> BriefVersionSummaryResponse:
        brief = version_record.to_brief_schema()
        return cls(
            id=version_record.id,
            project_id=version_record.project_id,
            project_brief_id=version_record.project_brief_id,
            version=version_record.version_number,
            is_current=is_current,
            change_source=version_record.change_source,
            change_reason=version_record.change_reason,
            restored_from_version=version_record.restored_from_version,
            content_hash=version_record.content_hash,
            title=brief.title,
            analysis_run_id=version_record.analysis_run_id,
            created_at=version_record.created_at,
        )


class BriefVersionDetailResponse(BriefVersionSummaryResponse):
    """Full immutable brief version snapshot including context artifacts."""

    brief: ProjectBrief
    requirements_snapshot: list[dict[str, Any]] = Field(default_factory=list)
    clarifications_snapshot: list[dict[str, Any]] = Field(default_factory=list)
    deliverables_snapshot: list[dict[str, Any]] = Field(default_factory=list)

    @classmethod
    def from_records(
        cls,
        version_record: ProjectBriefVersionRecord,
        *,
        is_current: bool,
    ) -> BriefVersionDetailResponse:
        brief = version_record.to_brief_schema()
        return cls(
            id=version_record.id,
            project_id=version_record.project_id,
            project_brief_id=version_record.project_brief_id,
            version=version_record.version_number,
            is_current=is_current,
            change_source=version_record.change_source,
            change_reason=version_record.change_reason,
            restored_from_version=version_record.restored_from_version,
            content_hash=version_record.content_hash,
            title=brief.title,
            analysis_run_id=version_record.analysis_run_id,
            created_at=version_record.created_at,
            brief=brief,
            requirements_snapshot=list(version_record.requirements_snapshot),
            clarifications_snapshot=list(version_record.clarifications_snapshot),
            deliverables_snapshot=list(version_record.deliverables_snapshot),
        )


class BriefVersionListResponse(BaseModel):
    """Paginated brief version history ordered newest first."""

    project_id: UUID
    current_version: int | None = None
    versions: list[BriefVersionSummaryResponse] = Field(default_factory=list)
    total: int = Field(..., ge=0)
    limit: int = Field(..., ge=1)
    offset: int = Field(..., ge=0)


class ScalarFieldDiff(BaseModel):
    """Change summary for a scalar text field such as title or summary."""

    changed: bool
    before: str
    after: str


class ModifiedTextItem(BaseModel):
    """Matched text item edited between two brief versions."""

    before: str
    after: str


class ListSectionDiff(BaseModel):
    """Structured diff for a list-valued ProjectBrief section."""

    added: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    modified: list[ModifiedTextItem] = Field(default_factory=list)
    unchanged_count: int = Field(default=0, ge=0)


class EntityModifiedItem(BaseModel):
    """Structured diff for a modified requirement, clarification, or deliverable."""

    key: str
    changed_fields: list[str] = Field(default_factory=list)
    before: dict[str, Any]
    after: dict[str, Any]


class StructuredEntityDiff(BaseModel):
    """Added, removed, and modified breakdown for requirements, clarifications, or deliverables."""

    added: list[dict[str, Any]] = Field(default_factory=list)
    removed: list[dict[str, Any]] = Field(default_factory=list)
    modified: list[EntityModifiedItem] = Field(default_factory=list)
    unchanged_count: int = Field(default=0, ge=0)


class DiffSummaryCounts(BaseModel):
    """Aggregate change counters across brief fields and linked artifacts."""

    added_count: int = Field(default=0, ge=0)
    removed_count: int = Field(default=0, ge=0)
    modified_count: int = Field(default=0, ge=0)


class BriefVersionComparisonResponse(BaseModel):
    """Frontend-friendly comparison between two historical/current brief versions."""

    project_id: UUID
    from_version: BriefVersionSummaryResponse
    to_version: BriefVersionSummaryResponse
    has_changes: bool
    changed_sections: list[str] = Field(default_factory=list)
    summary_counts: DiffSummaryCounts
    scalar_changes: dict[Literal["title", "summary"], ScalarFieldDiff]
    section_changes: dict[
        Literal[
            "objectives",
            "scope_in",
            "scope_out",
            "target_users",
            "constraints",
            "assumptions",
        ],
        ListSectionDiff,
    ]
    requirements_diff: StructuredEntityDiff
    clarifications_diff: StructuredEntityDiff
    deliverables_diff: StructuredEntityDiff


class DeliverableToggleRequest(BaseModel):
    """Payload for toggling completion status on an active deliverable."""

    completed: bool


_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_optional_email(value: str | None) -> str | None:
    """Normalize blank optional emails to None and validate basic email format."""
    cleaned = _blank_to_none(value)
    if cleaned is None:
        return None
    if len(cleaned) > 320 or not _EMAIL_PATTERN.match(cleaned):
        raise ValueError("Please enter a valid email address.")
    return cleaned


OptionalEmailStr = Annotated[str | None, AfterValidator(_validate_optional_email)]
OptionalShareLabelStr = Annotated[
    str | None, StringConstraints(max_length=120), AfterValidator(_blank_to_none)
]
ReviewerNameStr = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]
RequiredReviewFeedbackStr = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)
]
OptionalReviewFeedbackStr = Annotated[
    str | None, StringConstraints(max_length=5000), AfterValidator(_blank_to_none)
]
SharedClarificationAnswerStr = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
CommentBodyStr = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]
OptionalOwnerNameStr = Annotated[
    str | None, StringConstraints(max_length=120), AfterValidator(_blank_to_none)
]
ClarificationRequestQuestionStr = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]
OptionalClarificationContextStr = Annotated[
    str | None, StringConstraints(max_length=2000), AfterValidator(_blank_to_none)
]
OptionalOwnerResponseStr = Annotated[
    str | None, StringConstraints(max_length=4000), AfterValidator(_blank_to_none)
]


class ShareLinkCreateRequest(BaseModel):
    """Owner request payload to mint a time-limited client review share link."""

    label: OptionalShareLabelStr = None
    allow_clarifications: bool = True
    expires_in_days: int = Field(default=14, ge=1, le=90)
    reset_approval_status: bool = False


class ShareLinkSummaryResponse(BaseModel):
    """Safe share-link metadata returned to project owners (never exposes token_hash)."""

    id: UUID
    project_id: UUID
    label: str | None = None
    allow_clarifications: bool
    is_active: bool
    status: ShareLinkStatus
    expires_at: datetime
    revoked_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(
        cls,
        record: ProjectShareLinkRecord,
        *,
        now: datetime | None = None,
    ) -> ShareLinkSummaryResponse:
        ref_now = now or datetime.now(timezone.utc)
        return cls(
            id=record.id,
            project_id=record.project_id,
            label=record.label,
            allow_clarifications=record.allow_clarifications,
            is_active=record.is_active,
            status=record.derive_status(now=ref_now),
            expires_at=record.expires_at,
            revoked_at=record.revoked_at,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class ShareLinkCreateResponse(BaseModel):
    """Returned ONCE on share-link creation; raw share_token is never stored or re-shown."""

    share_link: ShareLinkSummaryResponse
    share_token: str = Field(min_length=24)
    approval_status: ApprovalStatus


class ShareLinkListResponse(BaseModel):
    """Owner list of active, expired, and revoked share links for a project."""

    items: list[ShareLinkSummaryResponse] = Field(default_factory=list)
    total: int = Field(ge=0)


class OwnerBriefReviewItem(BaseModel):
    """Owner-visible review submission record including reviewer email."""

    id: UUID
    project_id: UUID
    project_brief_id: UUID
    share_link_id: UUID | None = None
    brief_version: int = Field(ge=1)
    decision: ReviewDecision
    reviewer_name: str
    reviewer_email: str | None = None
    feedback: str | None = None
    created_at: datetime

    @classmethod
    def from_record(cls, record: ProjectBriefReviewRecord) -> OwnerBriefReviewItem:
        return cls(
            id=record.id,
            project_id=record.project_id,
            project_brief_id=record.project_brief_id,
            share_link_id=record.share_link_id,
            brief_version=record.brief_version,
            decision=record.decision,
            reviewer_name=record.reviewer_name,
            reviewer_email=record.reviewer_email,
            feedback=record.feedback,
            created_at=record.created_at,
        )


class OwnerReviewListResponse(BaseModel):
    """Paginated owner review history for a project."""

    approval_status: ApprovalStatus
    items: list[OwnerBriefReviewItem] = Field(default_factory=list)
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
    has_more: bool


class SharedBriefResponse(BaseModel):
    """Read-only current brief snapshot exposed to an authorized client review link."""

    id: UUID
    version: int = Field(ge=1)
    source_type: BriefSourceType
    title: str
    summary: str
    objectives: list[str] = Field(default_factory=list)
    scope_in: list[str] = Field(default_factory=list)
    scope_out: list[str] = Field(default_factory=list)
    target_users: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    revision_note: str | None = None
    restored_from_version: int | None = Field(default=None, ge=1)
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, record: SharedBriefRecord) -> SharedBriefResponse:
        return cls(
            id=record.id,
            version=record.version,
            source_type=record.source_type,
            title=record.title,
            summary=record.summary,
            objectives=list(record.objectives),
            scope_in=list(record.scope_in),
            scope_out=list(record.scope_out),
            target_users=list(record.target_users),
            constraints=list(record.constraints),
            assumptions=list(record.assumptions),
            revision_note=record.revision_note,
            restored_from_version=record.restored_from_version,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class SharedClarificationItem(BaseModel):
    """Client-safe clarification question returned to an active review link."""

    id: UUID
    question_code: str
    question: str
    priority: Literal["HIGH", "MEDIUM", "LOW"]
    reason: str
    answered: bool
    answer: str | None = None
    answered_at: datetime | None = None
    display_order: int = Field(ge=0)

    @classmethod
    def from_record(cls, record: SharedClarificationRecord) -> SharedClarificationItem:
        return cls(
            id=record.id,
            question_code=record.question_code,
            question=record.question,
            priority=record.priority.value,
            reason=record.reason,
            answered=record.answered,
            answer=record.answer,
            answered_at=record.answered_at,
            display_order=record.display_order,
        )


class SharedClarificationListResponse(BaseModel):
    """Client-facing clarification list response."""

    allow_clarifications: bool
    items: list[SharedClarificationItem] = Field(default_factory=list)


class SharedClarificationAnswerRequest(BaseModel):
    """Public client payload to answer a clarification question."""

    answered: bool = True
    answer: SharedClarificationAnswerStr


class SharedReviewItem(BaseModel):
    """Public share-link review record (never exposes reviewer_email)."""

    id: UUID
    project_brief_id: UUID
    brief_version: int = Field(ge=1)
    decision: ReviewDecision
    reviewer_name: str
    feedback: str | None = None
    created_at: datetime

    @classmethod
    def from_record(cls, record: SharedReviewRecord) -> SharedReviewItem:
        return cls(
            id=record.id,
            project_brief_id=record.project_brief_id,
            brief_version=record.brief_version,
            decision=record.decision,
            reviewer_name=record.reviewer_name,
            feedback=record.feedback,
            created_at=record.created_at,
        )


class SharedCommentItem(BaseModel):
    """Sanitized share-link comment item without internal IDs or owner metadata."""

    id: UUID
    parent_comment_id: UUID | None = None
    author_role: CommentAuthorRole
    author_name: str
    body: str
    created_at: datetime

    @classmethod
    def from_record(cls, record: SharedCommentRecord) -> SharedCommentItem:
        return cls(
            id=record.id,
            parent_comment_id=record.parent_comment_id,
            author_role=record.author_role,
            author_name=record.author_name,
            body=record.body,
            created_at=record.created_at,
        )


class SharedCommentListResponse(BaseModel):
    """Chronological share-link conversation list."""

    items: list[SharedCommentItem] = Field(default_factory=list)
    total: int = Field(ge=0)


class SharedClarificationRequestItem(BaseModel):
    """Client-visible clarification request submitted on the presenting share link."""

    id: UUID
    requester_name: str
    question: str
    context_note: str | None = None
    status: ClientClarificationStatus
    owner_response: str | None = None
    responded_at: datetime | None = None
    resolved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(
        cls, record: SharedClarificationRequestRecord
    ) -> SharedClarificationRequestItem:
        return cls(
            id=record.id,
            requester_name=record.requester_name,
            question=record.question,
            context_note=record.context_note,
            status=record.status,
            owner_response=record.owner_response,
            responded_at=record.responded_at,
            resolved_at=record.resolved_at,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class SharedClarificationRequestListResponse(BaseModel):
    """Share-link scoped list of client-initiated clarification requests."""

    allow_clarifications: bool
    items: list[SharedClarificationRequestItem] = Field(default_factory=list)


class SharedReviewWorkspaceResponse(BaseModel):
    """Public client review payload — strictly omits project_id, original_text, project_context, and reviewer_email."""

    project_title: str
    approval_status: ApprovalStatus
    allow_clarifications: bool
    expires_at: datetime
    brief: SharedBriefResponse | None = None
    clarifications: list[SharedClarificationItem] = Field(default_factory=list)
    reviews: list[SharedReviewItem] = Field(default_factory=list)
    comments: list[SharedCommentItem] = Field(default_factory=list)
    clarification_requests: list[SharedClarificationRequestItem] = Field(
        default_factory=list
    )


class SharedReviewApprovalRequest(BaseModel):
    """Public client payload to approve the shared brief."""

    reviewer_name: ReviewerNameStr
    reviewer_email: OptionalEmailStr = None
    feedback: OptionalReviewFeedbackStr = None


class SharedReviewChangesRequest(BaseModel):
    """Public client payload to request changes on the shared brief (feedback required)."""

    reviewer_name: ReviewerNameStr
    reviewer_email: OptionalEmailStr = None
    feedback: RequiredReviewFeedbackStr


class SharedReviewSubmissionResponse(BaseModel):
    """Public response after recording an approval or change request."""

    approval_status: ApprovalStatus
    review: SharedReviewItem


class OwnerCommentCreateRequest(BaseModel):
    """Owner request payload to post a reply or message in a share-link thread."""

    share_link_id: UUID | None = None
    parent_comment_id: UUID | None = None
    author_name: OptionalOwnerNameStr = None
    body: CommentBodyStr

    @model_validator(mode="after")
    def validate_thread_target(self) -> OwnerCommentCreateRequest:
        if self.share_link_id is None and self.parent_comment_id is None:
            raise ValueError("Specify share_link_id or parent_comment_id to target a conversation thread.")
        return self


class OwnerCommentItem(BaseModel):
    """Owner-visible comment entry scoped to a project and share link."""

    id: UUID
    project_id: UUID
    share_link_id: UUID
    share_link_label: str | None = None
    parent_comment_id: UUID | None = None
    author_role: CommentAuthorRole
    author_name: str
    body: str
    owner_read_at: datetime | None = None
    created_at: datetime

    @classmethod
    def from_record(cls, record: ProjectCommentRecord) -> OwnerCommentItem:
        return cls(
            id=record.id,
            project_id=record.project_id,
            share_link_id=record.share_link_id,
            share_link_label=record.share_link_label,
            parent_comment_id=record.parent_comment_id,
            author_role=record.author_role,
            author_name=record.author_name,
            body=record.body,
            owner_read_at=record.owner_read_at,
            created_at=record.created_at,
        )


class OwnerCommentListResponse(BaseModel):
    """Chronological owner view of client/owner comments plus unread client count."""

    items: list[OwnerCommentItem] = Field(default_factory=list)
    total: int = Field(ge=0)
    unread_client_count: int = Field(ge=0)


class OwnerCommentMarkReadRequest(BaseModel):
    """Optional share_link_id filter when marking client comments as read."""

    share_link_id: UUID | None = None


class OwnerCommentMarkReadResponse(BaseModel):
    """Number of unread client comments marked as read."""

    marked_count: int = Field(ge=0)
    unread_client_count: int = Field(ge=0)


class SharedCommentCreateRequest(BaseModel):
    """Public client payload to post a new comment or reply on a share link."""

    author_name: ReviewerNameStr
    body: CommentBodyStr
    parent_comment_id: UUID | None = None


class OwnerClarificationRequestItem(BaseModel):
    """Owner-visible client-initiated clarification request."""

    id: UUID
    project_id: UUID
    share_link_id: UUID
    share_link_label: str | None = None
    requester_name: str
    question: str
    context_note: str | None = None
    status: ClientClarificationStatus
    owner_response: str | None = None
    responded_at: datetime | None = None
    resolved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(
        cls, record: ClientClarificationRequestRecord
    ) -> OwnerClarificationRequestItem:
        return cls(
            id=record.id,
            project_id=record.project_id,
            share_link_id=record.share_link_id,
            share_link_label=record.share_link_label,
            requester_name=record.requester_name,
            question=record.question,
            context_note=record.context_note,
            status=record.status,
            owner_response=record.owner_response,
            responded_at=record.responded_at,
            resolved_at=record.resolved_at,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class OwnerClarificationRequestListResponse(BaseModel):
    """Owner list of client-initiated clarification requests with status breakdown."""

    items: list[OwnerClarificationRequestItem] = Field(default_factory=list)
    total: int = Field(ge=0)
    open_count: int = Field(ge=0)
    answered_count: int = Field(ge=0)
    resolved_count: int = Field(ge=0)


class OwnerClarificationRequestUpdateRequest(BaseModel):
    """Owner payload to answer, resolve, or reopen a client clarification request."""

    status: ClientClarificationStatus | None = None
    owner_response: OptionalOwnerResponseStr = None

    @model_validator(mode="after")
    def validate_update_fields(self) -> OwnerClarificationRequestUpdateRequest:
        if self.status is None and self.owner_response is None:
            raise ValueError("Provide a response or status update.")
        if self.status == "ANSWERED" and self.owner_response is None:
            raise ValueError("An owner response is required when marking status as ANSWERED.")
        return self


class SharedClarificationRequestCreateRequest(BaseModel):
    """Public client payload to raise a new clarification request."""

    requester_name: ReviewerNameStr
    question: ClarificationRequestQuestionStr
    context_note: OptionalClarificationContextStr = None


GenerationJobStatus = Literal["RUNNING", "COMPLETED", "FAILED"]
GenerationJobStage = Literal[
    "queued",
    "analyzing_requirements",
    "identifying_artifacts",
    "generating_brief",
    "preparing_results",
    "completed",
    "failed",
]


class GenerationJobStatusResponse(BaseModel):
    """Tracked background generation job status for timeout-safe polling."""

    job_id: UUID
    project_id: UUID
    status: GenerationJobStatus
    stage: GenerationJobStage
    started_at: datetime
    updated_at: datetime
    workspace: ProjectWorkspaceResponse | None = None
    error_code: str | None = None
    error_message: str | None = None
