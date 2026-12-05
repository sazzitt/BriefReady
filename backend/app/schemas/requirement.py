"""Core schemas for client requests and extracted requirements."""

from enum import Enum

from pydantic import BaseModel, Field

from app.schemas.common import LongTextStr, OptionalContextStr, OptionalTextStr, ShortIdStr, TextStr, TitleStr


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
        description="Excerpt from the original client text supporting this requirement, or null if missing.",
    )
    clarification_needed: bool = Field(
        ...,
        description="Whether follow-up clarification with the client is required.",
    )
