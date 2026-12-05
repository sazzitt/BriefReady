"""Analysis response schema with requirement count consistency validation."""

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import LongTextStr
from app.schemas.requirement import Requirement, RequirementStatus


class AnalysisResponse(BaseModel):
    """Structured output from analyzing an unstructured client request."""

    original_request: LongTextStr = Field(
        ...,
        description="Original client request text that was analyzed.",
    )
    requirements: list[Requirement] = Field(
        ...,
        description="List of extracted and classified project requirements.",
    )
    total_requirements: int = Field(
        ...,
        ge=0,
        description="Total number of extracted requirements.",
    )
    confirmed_count: int = Field(
        ...,
        ge=0,
        description="Number of requirements with status CONFIRMED.",
    )
    unclear_count: int = Field(
        ...,
        ge=0,
        description="Number of requirements with status UNCLEAR.",
    )
    missing_count: int = Field(
        ...,
        ge=0,
        description="Number of requirements with status MISSING.",
    )

    @model_validator(mode="after")
    def validate_requirement_counts(self) -> "AnalysisResponse":
        """Ensure reported summary counts match the requirements list."""
        actual_total = len(self.requirements)
        actual_confirmed = sum(1 for item in self.requirements if item.status == RequirementStatus.CONFIRMED)
        actual_unclear = sum(1 for item in self.requirements if item.status == RequirementStatus.UNCLEAR)
        actual_missing = sum(1 for item in self.requirements if item.status == RequirementStatus.MISSING)

        mismatches: list[str] = []
        if self.total_requirements != actual_total:
            mismatches.append(f"total_requirements ({self.total_requirements}) != len(requirements) ({actual_total})")
        if self.confirmed_count != actual_confirmed:
            mismatches.append(f"confirmed_count ({self.confirmed_count}) != actual ({actual_confirmed})")
        if self.unclear_count != actual_unclear:
            mismatches.append(f"unclear_count ({self.unclear_count}) != actual ({actual_unclear})")
        if self.missing_count != actual_missing:
            mismatches.append(f"missing_count ({self.missing_count}) != actual ({actual_missing})")

        if mismatches:
            raise ValueError("Inconsistent requirement counts: " + "; ".join(mismatches))

        return self
