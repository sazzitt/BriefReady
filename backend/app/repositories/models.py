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
BriefSourceType = Literal["AI_GENERATED", "USER_EDITED"]

VALID_PROJECT_STATUSES: frozenset[str] = frozenset(
    {"DRAFT", "ANALYZED", "IN_CLARIFICATION", "BRIEF_READY", "ARCHIVED"}
)
VALID_BRIEF_SOURCE_TYPES: frozenset[str] = frozenset({"AI_GENERATED", "USER_EDITED"})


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

    def to_schema(self) -> Requirement:
        """Convert persisted record into API Requirement schema."""
        return Requirement(
            id=self.req_code,
            title=self.title,
            description=self.description,
            status=self.status,
            source_text=self.source_text,
            clarification_needed=self.clarification_needed,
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
            items = [item.to_schema() for item in requirements]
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
