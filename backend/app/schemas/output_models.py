"""Future output data contracts for project briefs, deliverables, and clarifications."""

from enum import Enum

from pydantic import BaseModel, Field

from app.schemas.common import ListItemStr, OptionalShortStr, OptionalTextStr, ShortIdStr, TextStr, TitleStr


class ProjectBrief(BaseModel):
    """Editable structured project brief generated from client requirements."""

    title: TitleStr = Field(..., description="Project title.")
    summary: TextStr = Field(..., description="Concise executive overview of the project.")
    objectives: list[ListItemStr] = Field(
        default_factory=list,
        description="Primary goals the project aims to achieve.",
    )
    scope_in: list[ListItemStr] = Field(
        default_factory=list,
        description="Features and work explicitly included in scope.",
    )
    scope_out: list[ListItemStr] = Field(
        default_factory=list,
        description="Items explicitly excluded from scope.",
    )
    target_users: list[ListItemStr] = Field(
        default_factory=list,
        description="Intended user personas or audience groups.",
    )
    constraints: list[ListItemStr] = Field(
        default_factory=list,
        description="Known technical, budget, compliance, or timeline constraints.",
    )
    assumptions: list[ListItemStr] = Field(
        default_factory=list,
        description="Working assumptions pending client confirmation.",
    )


class DeliverableItem(BaseModel):
    """Single actionable item in the project deliverables checklist."""

    id: ShortIdStr = Field(..., description="Unique deliverable identifier (e.g. DEL-001).")
    title: TitleStr = Field(..., description="Short name of the deliverable.")
    description: TextStr = Field(..., description="Acceptance details for the deliverable.")
    category: OptionalShortStr = Field(
        default=None,
        description="Optional grouping such as Frontend, Backend, Design, or Testing.",
    )
    completed: bool = Field(
        default=False,
        description="Whether the deliverable has been completed or checked off.",
    )
    related_requirement_ids: list[ShortIdStr] = Field(
        default_factory=list,
        description="IDs of requirements associated with this deliverable.",
    )


class ClarificationPriority(str, Enum):
    """Urgency level for client clarification questions."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class ClarificationQuestion(BaseModel):
    """Prioritised follow-up question to resolve unclear or missing requirements."""

    id: ShortIdStr = Field(..., description="Unique question identifier (e.g. CLR-001).")
    question: TextStr = Field(..., description="Clear, client-facing question.")
    priority: ClarificationPriority = Field(
        ...,
        description="Priority level: HIGH, MEDIUM, or LOW.",
    )
    reason: TextStr = Field(
        ...,
        description="Why answering this question is important for project scope or delivery.",
    )
    related_requirement_ids: list[ShortIdStr] = Field(
        default_factory=list,
        description="IDs of requirements that depend on this clarification.",
    )
    answered: bool = Field(
        default=False,
        description="Whether the client has provided an answer.",
    )
    answer: OptionalTextStr = Field(
        default=None,
        description="Client's recorded answer, if available.",
    )
