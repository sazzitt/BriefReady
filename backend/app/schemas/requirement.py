"""Core schemas for client requests and extracted requirements."""

from enum import Enum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import (
    LongTextStr,
    OptionalContextStr,
    OptionalShortStr,
    OptionalTextStr,
    ShortIdStr,
    TextStr,
    TitleStr,
)

RequirementPriority = Literal["HIGH", "MEDIUM", "LOW"]
RequirementSourceType = Literal["USER_INPUT", "DOCUMENT", "AI_INFERRED"]


class RequirementStatus(str, Enum):
    """Classification status for an extracted project requirement."""

    CONFIRMED = "CONFIRMED"
    UNCLEAR = "UNCLEAR"
    MISSING = "MISSING"


class ClientRequest(BaseModel):
    """Input payload containing an unstructured client request."""

    original_text: LongTextStr = Field(
        ...,
        description="Raw, unstructured client project request text.",
    )
    project_context: OptionalContextStr = Field(
        default=None,
        description="Optional background context such as domain, client type, or platform constraints.",
    )


class Requirement(BaseModel):
    """Structured representation of a single project requirement."""

    id: ShortIdStr = Field(
        ...,
        description="Unique requirement identifier within an analysis (e.g. REQ-001).",
    )
    title: TitleStr = Field(
        ...,
        description="Short summary title of the requirement.",
    )
    description: TextStr = Field(
        ...,
        description="Detailed explanation of what is required or missing.",
    )
    status: RequirementStatus = Field(
        ...,
        description="Classification status: CONFIRMED, UNCLEAR, or MISSING.",
    )
    source_text: OptionalTextStr = Field(
        default=None,
        description="Excerpt from the original client text or attached documents supporting this requirement, or null if missing.",
    )
    clarification_needed: bool = Field(
        ...,
        description="Whether follow-up clarification with the client is required.",
    )
    source_document_id: UUID | None = Field(
        default=None,
        description="UUID of the uploaded project document supporting this requirement, if applicable.",
    )
    source_page: int | None = Field(
        default=None,
        ge=1,
        description="1-based page number in a PDF document supporting this requirement, if applicable.",
    )
    source_label: str | None = Field(
        default=None,
        max_length=120,
        description="Short human-readable source reference (e.g. 'requirements.pdf (p. 2)').",
    )
    is_inferred: bool = Field(
        default=False,
        description="True when AI-inferred (e.g. a MISSING gap or AI recommendation); False when explicitly grounded in user or document text.",
    )
    category: OptionalShortStr = Field(
        default=None,
        description="Requirement domain category (e.g. Authentication & Authorization, Core Workflows, Security & Privacy).",
    )
    priority: RequirementPriority | None = Field(
        default=None,
        description="Estimated requirement priority: HIGH, MEDIUM, or LOW.",
    )
    source_type: RequirementSourceType | None = Field(
        default=None,
        description="Normalized origin classification: USER_INPUT, DOCUMENT, or AI_INFERRED.",
    )

    @model_validator(mode="after")
    def normalize_missing_attribution(self) -> "Requirement":
        """Ensure MISSING requirements never retain document or page source references."""
        if self.status == RequirementStatus.MISSING:
            self.source_document_id = None
            self.source_page = None
        if self.source_label is not None:
            trimmed = self.source_label.strip()
            self.source_label = trimmed[:120] if trimmed else None
        if self.is_inferred or (self.status == RequirementStatus.MISSING and self.source_text is None):
            self.source_type = "AI_INFERRED"
        elif self.source_document_id is not None:
            self.source_type = "DOCUMENT"
        elif self.source_type is None:
            self.source_type = "USER_INPUT"
        return self


class DocumentSegmentInput(BaseModel):
    """Readable page or section segment from an extracted client document."""

    page: int = Field(..., ge=1)
    label: str
    text: str


class DocumentAnalysisContext(BaseModel):
    """Bounded extracted document context supplied into requirement analysis."""

    document_id: UUID
    filename: str
    file_format: Literal["PDF", "DOCX"]
    page_count: int | None = None
    extracted_text: str
    page_segments: list[DocumentSegmentInput] = Field(default_factory=list)
