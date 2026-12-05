"""Shared Pydantic field types and normalization helpers."""

from typing import Annotated

from pydantic import AfterValidator, StringConstraints


def _blank_to_none(value: str | None) -> str | None:
    """Convert whitespace-only optional strings to None."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


ShortIdStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
TitleStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
TextStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
LongTextStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]
ListItemStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]

OptionalShortStr = Annotated[str | None, StringConstraints(max_length=100), AfterValidator(_blank_to_none)]
OptionalTextStr = Annotated[str | None, StringConstraints(max_length=2000), AfterValidator(_blank_to_none)]
OptionalContextStr = Annotated[str | None, StringConstraints(max_length=5000), AfterValidator(_blank_to_none)]
