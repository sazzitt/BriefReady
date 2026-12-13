"""Request and response schemas for AI-powered generation endpoints."""

from pydantic import BaseModel, Field, model_validator

from app.schemas.analysis import AnalysisResponse
from app.schemas.common import OptionalContextStr
from app.schemas.output_models import (
    ClarificationPriority,
    ClarificationQuestion,
    DeliverableItem,
    ProjectBrief,
)


class ClarificationsRequest(BaseModel):
    """Input payload for generating prioritised clarification questions."""

    analysis: AnalysisResponse = Field(
        ...,
        description="Validated requirement analysis output containing extracted requirements.",
    )
    project_context: OptionalContextStr = Field(
        default=None,
        description="Optional background context such as project type, platform, or constraints.",
    )


class ClarificationsResponse(BaseModel):
    """Structured response containing prioritised clarification questions and counts."""

    questions: list[ClarificationQuestion] = Field(
        ...,
        description="Prioritised follow-up questions for UNCLEAR and MISSING requirements.",
    )
    total_questions: int = Field(
        ...,
        ge=0,
        description="Total number of clarification questions generated.",
    )
    high_priority_count: int = Field(
        ...,
        ge=0,
        description="Number of HIGH priority clarification questions.",
    )
    medium_priority_count: int = Field(
        ...,
        ge=0,
        description="Number of MEDIUM priority clarification questions.",
    )
    low_priority_count: int = Field(
        ...,
        ge=0,
        description="Number of LOW priority clarification questions.",
    )

    @model_validator(mode="after")
    def validate_priority_counts(self) -> "ClarificationsResponse":
        """Ensure total_questions and priority counts match the questions list."""
        actual_total = len(self.questions)
        actual_high = sum(
            1 for q in self.questions if q.priority == ClarificationPriority.HIGH
        )
        actual_medium = sum(
            1 for q in self.questions if q.priority == ClarificationPriority.MEDIUM
        )
        actual_low = sum(
            1 for q in self.questions if q.priority == ClarificationPriority.LOW
        )

        mismatches: list[str] = []
        if self.total_questions != actual_total:
            mismatches.append(
                f"total_questions ({self.total_questions}) != len(questions) ({actual_total})"
            )
        if self.high_priority_count != actual_high:
            mismatches.append(
                f"high_priority_count ({self.high_priority_count}) != actual ({actual_high})"
            )
        if self.medium_priority_count != actual_medium:
            mismatches.append(
                f"medium_priority_count ({self.medium_priority_count}) != actual ({actual_medium})"
            )
        if self.low_priority_count != actual_low:
            mismatches.append(
                f"low_priority_count ({self.low_priority_count}) != actual ({actual_low})"
            )

        if mismatches:
            raise ValueError("Inconsistent clarification counts: " + "; ".join(mismatches))

        return self


class ProjectBriefRequest(BaseModel):
    """Input payload for generating a structured ProjectBrief."""

    analysis: AnalysisResponse = Field(
        ...,
        description="Validated requirement analysis output.",
    )
    project_context: OptionalContextStr = Field(
        default=None,
        description="Optional additional project background context.",
    )
    clarifications: list[ClarificationQuestion] = Field(
        default_factory=list,
        description="Optional client clarification questions; only answered items with non-empty answers affect confirmed scope.",
    )


class DeliverablesRequest(BaseModel):
    """Input payload for generating an actionable deliverables checklist."""

    analysis: AnalysisResponse = Field(
        ...,
        description="Validated requirement analysis output.",
    )
    project_brief: ProjectBrief | None = Field(
        default=None,
        description="Optional structured ProjectBrief to align deliverables with scope_in and scope_out.",
    )


class DeliverablesResponse(BaseModel):
    """Structured response containing actionable deliverables and total count."""

    deliverables: list[DeliverableItem] = Field(
        ...,
        description="Actionable deliverables mapped to valid requirement IDs.",
    )
    total_deliverables: int = Field(
        ...,
        ge=0,
        description="Total number of deliverables; must equal len(deliverables).",
    )

    @model_validator(mode="after")
    def validate_total_deliverables(self) -> "DeliverablesResponse":
        """Ensure total_deliverables always matches the deliverables list length."""
        actual_total = len(self.deliverables)
        if self.total_deliverables != actual_total:
            raise ValueError(
                f"Inconsistent deliverable count: total_deliverables ({self.total_deliverables}) != len(deliverables) ({actual_total})"
            )
        return self


class BriefReadyPipelineResponse(BaseModel):
    """Unified response containing all artifacts from the full BriefReady workflow."""

    analysis: AnalysisResponse = Field(
        ...,
        description="Extracted and classified project requirements with summary counts.",
    )
    clarifications: list[ClarificationQuestion] = Field(
        ...,
        description="Prioritised follow-up questions for UNCLEAR and MISSING requirements.",
    )
    brief: ProjectBrief = Field(
        ...,
        description="Structured, editable project brief grounded in confirmed scope.",
    )
    deliverables: list[DeliverableItem] = Field(
        ...,
        description="Actionable deliverables checklist aligned with the project brief.",
    )
