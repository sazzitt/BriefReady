"""Per-request AI pipeline wall-clock deadline propagation helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
import time

DEFAULT_PIPELINE_DEADLINE_SECONDS = 180.0
MIN_ATTEMPT_TIMEOUT_SECONDS = 1.0

_pipeline_deadline_mono: ContextVar[float | None] = ContextVar(
    "briefready_pipeline_deadline_mono",
    default=None,
)


@contextmanager
def pipeline_deadline_scope(timeout_seconds: float) -> Iterator[float]:
    """Attach a monotonic wall-clock deadline to the current async execution context.

    Preserves a tighter outer deadline if one is already active so nested calls
    cannot extend the caller's maximum runtime budget.
    """
    proposed = time.monotonic() + max(0.1, timeout_seconds)
    existing = _pipeline_deadline_mono.get()
    effective = min(existing, proposed) if existing is not None else proposed
    token = _pipeline_deadline_mono.set(effective)
    try:
        yield effective
    finally:
        _pipeline_deadline_mono.reset(token)


def get_remaining_pipeline_budget() -> float | None:
    """Return remaining seconds before the active pipeline deadline, or None if unset."""
    deadline = _pipeline_deadline_mono.get()
    if deadline is None:
        return None
    return max(0.0, deadline - time.monotonic())


def clamp_request_timeout(
    configured_timeout_seconds: float,
    *,
    min_remaining_seconds: float = MIN_ATTEMPT_TIMEOUT_SECONDS,
) -> float | None:
    """Clamp an individual provider HTTP timeout to the remaining pipeline budget.

    Returns None when insufficient wall-clock budget remains to start a useful call.
    """
    safe_configured = max(1.0, float(configured_timeout_seconds))
    remaining = get_remaining_pipeline_budget()
    if remaining is None:
        return safe_configured
    if remaining < max(0.5, min_remaining_seconds):
        return None
    return max(1.0, min(safe_configured, remaining))


def has_budget_for_retry(min_seconds: float = 3.0) -> bool:
    """Return True when enough pipeline budget remains to justify another attempt."""
    remaining = get_remaining_pipeline_budget()
    if remaining is None:
        return True
    return remaining >= min_seconds
