"""Pydantic request and response schemas for persisted projects and workspaces."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.repositories.models import (
    AnalysisRunRecord,
    BriefSourceType,
    ClarificationRecord,
    DeliverableRecord,
    ProjectBriefRecord,
    ProjectRecord,
    ProjectStatus,
    RequirementRecord,
)
from app.schemas.analysis import AnalysisResponse
from app.schemas.common import (
    LongTextStr,
    OptionalContextStr,
    OptionalTextStr,
    TitleStr,
)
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


class ProjectWorkspaceResponse(BaseModel):
    """Complete hydrated BriefReady project workspace."""

    project: ProjectSummaryResponse
    current_analysis_run: PersistedAnalysisRunResponse | None = None
    clarifications: list[PersistedClarificationItem] = Field(default_factory=list)
    current_brief: PersistedBriefResponse | None = None
    deliverables: list[PersistedDeliverableItem] = Field(default_factory=list)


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


class ClarificationAnswerRequest(BaseModel):
    """Payload to record or clear an answer on a persisted clarification question."""

    answered: bool = True
    answer: OptionalTextStr = None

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


class DeliverableToggleRequest(BaseModel):
    """Payload for toggling completion status on an active deliverable."""

    completed: bool
