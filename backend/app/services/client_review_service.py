"""Application service for owner share-link management and public client reviews."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
import threading
import time
from uuid import UUID

import asyncpg
from fastapi import Depends

from app.core.config import Settings, settings
from app.core.exceptions import (
    AppException,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    RateLimitExceededError,
)
from app.db.context import generate_share_token, hash_share_token, share_transaction, tenant_transaction
from app.repositories import (
    ApprovalStatus,
    BriefsRepository,
    ClientReviewRepository,
    DbActor,
    ProjectsRepository,
    ReviewDecision,
)
from app.schemas.persistence import (
    OwnerBriefReviewItem,
    OwnerReviewListResponse,
    SharedBriefResponse,
    SharedClarificationAnswerRequest,
    SharedClarificationItem,
    SharedClarificationListResponse,
    SharedReviewItem,
    SharedReviewSubmissionResponse,
    SharedReviewWorkspaceResponse,
    ShareLinkCreateRequest,
    ShareLinkCreateResponse,
    ShareLinkListResponse,
    ShareLinkSummaryResponse,
)

_INVALID_OR_UNAVAILABLE_SHARE_MESSAGE = (
    "Shared review link was not found, has expired, or has been revoked."
)


class PublicReviewRateLimiter:
    """In-memory sliding-window rate limiter keyed strictly by client IP."""

    def __init__(self, *, max_requests: int = 60, window_seconds: int = 60) -> None:
        self._max_requests = max(1, max_requests)
        self._window_seconds = max(1, window_seconds)
        self._buckets: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def reset(self) -> None:
        """Clear recorded timestamps (used in automated tests)."""
        with self._lock:
            self._buckets.clear()

    def check(self, client_key: str) -> None:
        """Record a request for client_key or raise HTTP 429 when limit exceeded."""
        normalized_key = (client_key or "unknown").strip()[:128] or "unknown"
        now = time.monotonic()
        cutoff = now - self._window_seconds

        with self._lock:
            timestamps = self._buckets.get(normalized_key)
            if timestamps is None:
                timestamps = deque()
                self._buckets[normalized_key] = timestamps

            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= self._max_requests:
                raise RateLimitExceededError(
                    message="Too many client review requests. Please try again shortly.",
                )

            timestamps.append(now)

            # Prune stale idle buckets opportunistically to keep memory bounded.
            if len(self._buckets) > 4096:
                stale_keys = [
                    key for key, q in self._buckets.items() if not q or q[-1] <= cutoff
                ]
                for key in stale_keys:
                    self._buckets.pop(key, None)


_shared_public_rate_limiter = PublicReviewRateLimiter(
    max_requests=settings.public_review_rate_limit_count,
    window_seconds=settings.public_review_rate_limit_window_seconds,
)


def get_public_review_rate_limiter() -> PublicReviewRateLimiter:
    """Return process-wide sliding-window rate limiter for public share routes."""
    return _shared_public_rate_limiter


def _raise_mapped_pg_validation(exc: asyncpg.PostgresError) -> None:
    """Convert PostgreSQL validation raises into safe HTTP 422 without leaking SQL details."""
    raw = str(exc).splitlines()[0].strip()
    safe_message = raw if raw else "Request failed database validation constraints."
    raise AppException(
        status_code=422,
        code="VALIDATION_ERROR",
        message=safe_message,
    ) from exc


class ClientReviewService:
    """Orchestrates authenticated share-link workflows and token-isolated client reviews."""

    def __init__(
        self,
        *,
        projects_repo: ProjectsRepository | None = None,
        briefs_repo: BriefsRepository | None = None,
        review_repo: ClientReviewRepository | None = None,
        rate_limiter: PublicReviewRateLimiter | None = None,
        app_settings: Settings | None = None,
    ) -> None:
        self._projects_repo = projects_repo or ProjectsRepository()
        self._briefs_repo = briefs_repo or BriefsRepository()
        self._review_repo = review_repo or ClientReviewRepository()
        self._rate_limiter = rate_limiter or get_public_review_rate_limiter()
        self._settings = app_settings or settings

    # ------------------------------------------------------------------
    # Owner-Scoped Share Link & Review History Operations
    # ------------------------------------------------------------------

    async def create_share_link(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        payload: ShareLinkCreateRequest,
    ) -> ShareLinkCreateResponse:
        """Create a cryptographically random share link; return raw token ONCE."""
        max_ttl_days = max(1, self._settings.share_link_max_ttl_days)
        if payload.expires_in_days > max_ttl_days:
            raise AppException(
                status_code=422,
                code="VALIDATION_ERROR",
                message=f"Share link expiration cannot exceed {max_ttl_days} days.",
            )

        raw_token = generate_share_token()
        token_hash = hash_share_token(raw_token)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(days=payload.expires_in_days)

        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(actor, project_id, connection=conn)
            if project is None:
                raise NotFoundError(message="Project not found.")

            current_brief = await self._briefs_repo.get_current_for_project(
                actor, project_id, connection=conn
            )
            if current_brief is None:
                raise ConflictError(
                    message="Generate a project brief before creating a client review link."
                )

            existing_count = await self._review_repo.count_share_links(
                actor, project_id, connection=conn
            )
            if existing_count >= self._settings.share_link_max_per_project:
                raise ConflictError(
                    message=(
                        f"Maximum of {self._settings.share_link_max_per_project} share links "
                        "per project reached."
                    )
                )

            created_link = await self._review_repo.create_share_link(
                actor,
                project_id=project_id,
                token_hash=token_hash,
                label=payload.label,
                allow_clarifications=payload.allow_clarifications,
                expires_at=expires_at,
                connection=conn,
            )

            next_status: ApprovalStatus = project.approval_status
            should_move_pending = project.approval_status == "NONE" or (
                payload.reset_approval_status
                and project.approval_status == "CHANGES_REQUESTED"
            )
            if should_move_pending:
                updated_project = await self._projects_repo.update_fields(
                    actor,
                    project_id,
                    approval_status="PENDING_REVIEW",
                    connection=conn,
                )
                if updated_project is not None:
                    next_status = updated_project.approval_status
                else:
                    next_status = "PENDING_REVIEW"

        return ShareLinkCreateResponse(
            share_link=ShareLinkSummaryResponse.from_record(created_link, now=now),
            share_token=raw_token,
            approval_status=next_status,
        )

    async def list_share_links(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
    ) -> ShareLinkListResponse:
        """List active, expired, and revoked share links for an owned project."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(actor, project_id, connection=conn)
            if project is None:
                raise NotFoundError(message="Project not found.")

            links = await self._review_repo.list_share_links(
                actor, project_id, connection=conn
            )

        now = datetime.now(timezone.utc)
        items = [ShareLinkSummaryResponse.from_record(link, now=now) for link in links]
        return ShareLinkListResponse(items=items, total=len(items))

    async def get_share_link(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        share_link_id: UUID,
    ) -> ShareLinkSummaryResponse:
        """Fetch status and metadata for one share link owned by the caller."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(actor, project_id, connection=conn)
            if project is None:
                raise NotFoundError(message="Project not found.")

            link = await self._review_repo.get_share_link(
                actor, project_id, share_link_id, connection=conn
            )
            if link is None:
                raise NotFoundError(message="Share link not found.")

        return ShareLinkSummaryResponse.from_record(link, now=datetime.now(timezone.utc))

    async def revoke_share_link(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        share_link_id: UUID,
    ) -> ShareLinkSummaryResponse:
        """Revoke an owned share link immediately while retaining historical reviews."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(actor, project_id, connection=conn)
            if project is None:
                raise NotFoundError(message="Project not found.")

            revoked = await self._review_repo.revoke_share_link(
                actor, project_id, share_link_id, connection=conn
            )
            if revoked is None:
                raise NotFoundError(message="Share link not found.")

        return ShareLinkSummaryResponse.from_record(revoked, now=datetime.now(timezone.utc))

    async def list_project_reviews(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> OwnerReviewListResponse:
        """List immutable client review submissions for an owned project."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(actor, project_id, connection=conn)
            if project is None:
                raise NotFoundError(message="Project not found.")

            records, total = await self._review_repo.list_reviews_for_owner(
                actor, project_id, limit=limit, offset=offset, connection=conn
            )

        return OwnerReviewListResponse(
            approval_status=project.approval_status,
            items=[OwnerBriefReviewItem.from_record(item) for item in records],
            total=total,
            limit=limit,
            offset=offset,
            has_more=(offset + len(records)) < total,
        )

    # ------------------------------------------------------------------
    # Public Share-Token Client Review Operations (Token-Isolated)
    # ------------------------------------------------------------------

    async def get_shared_workspace(
        self,
        share_token_hash: str,
        *,
        client_ip: str = "unknown",
    ) -> SharedReviewWorkspaceResponse:
        """Return safe read-only review workspace for a valid, active share link."""
        self._rate_limiter.check(client_ip)
        async with share_transaction(share_token_hash) as conn:
            ctx = await self._review_repo.get_shared_context(
                share_token_hash, connection=conn
            )
            if ctx is None:
                raise NotFoundError(message=_INVALID_OR_UNAVAILABLE_SHARE_MESSAGE)

            brief = await self._review_repo.get_shared_current_brief(
                share_token_hash, connection=conn
            )
            clarifications = (
                await self._review_repo.list_shared_clarifications(
                    share_token_hash, connection=conn
                )
                if ctx.allow_clarifications
                else []
            )
            reviews = await self._review_repo.list_shared_reviews(
                share_token_hash, connection=conn
            )

        return SharedReviewWorkspaceResponse(
            project_title=ctx.title,
            approval_status=ctx.approval_status,
            allow_clarifications=ctx.allow_clarifications,
            expires_at=ctx.expires_at,
            brief=SharedBriefResponse.from_record(brief) if brief is not None else None,
            clarifications=[
                SharedClarificationItem.from_record(item) for item in clarifications
            ],
            reviews=[SharedReviewItem.from_record(item) for item in reviews],
        )

    async def get_shared_brief(
        self,
        share_token_hash: str,
        *,
        client_ip: str = "unknown",
    ) -> SharedBriefResponse:
        """Return read-only current brief for a valid share token."""
        self._rate_limiter.check(client_ip)
        async with share_transaction(share_token_hash) as conn:
            ctx = await self._review_repo.get_shared_context(
                share_token_hash, connection=conn
            )
            if ctx is None:
                raise NotFoundError(message=_INVALID_OR_UNAVAILABLE_SHARE_MESSAGE)

            brief = await self._review_repo.get_shared_current_brief(
                share_token_hash, connection=conn
            )
            if brief is None:
                raise NotFoundError(
                    message="No project brief is available for this share link."
                )

        return SharedBriefResponse.from_record(brief)

    async def list_shared_clarifications(
        self,
        share_token_hash: str,
        *,
        client_ip: str = "unknown",
    ) -> SharedClarificationListResponse:
        """List clarifications for an active share link when permitted."""
        self._rate_limiter.check(client_ip)
        async with share_transaction(share_token_hash) as conn:
            ctx = await self._review_repo.get_shared_context(
                share_token_hash, connection=conn
            )
            if ctx is None:
                raise NotFoundError(message=_INVALID_OR_UNAVAILABLE_SHARE_MESSAGE)

            clarifications = (
                await self._review_repo.list_shared_clarifications(
                    share_token_hash, connection=conn
                )
                if ctx.allow_clarifications
                else []
            )

        return SharedClarificationListResponse(
            allow_clarifications=ctx.allow_clarifications,
            items=[
                SharedClarificationItem.from_record(item) for item in clarifications
            ],
        )

    async def answer_shared_clarification(
        self,
        share_token_hash: str,
        *,
        clarification_id: UUID,
        payload: SharedClarificationAnswerRequest,
        client_ip: str = "unknown",
    ) -> SharedClarificationItem:
        """Answer an outstanding clarification question belonging to the shared project."""
        self._rate_limiter.check(client_ip)
        async with share_transaction(share_token_hash) as conn:
            ctx = await self._review_repo.get_shared_context(
                share_token_hash, connection=conn
            )
            if ctx is None:
                raise NotFoundError(message=_INVALID_OR_UNAVAILABLE_SHARE_MESSAGE)
            if not ctx.allow_clarifications:
                raise ForbiddenError(
                    message="Clarification answers are disabled for this share link."
                )

            try:
                updated = await self._review_repo.answer_shared_clarification(
                    share_token_hash,
                    clarification_id=clarification_id,
                    answered=payload.answered,
                    answer=payload.answer,
                    connection=conn,
                )
            except asyncpg.RaiseError as exc:
                _raise_mapped_pg_validation(exc)

            if updated is None:
                raise NotFoundError(
                    message="Clarification question was not found for this share link."
                )

        return SharedClarificationItem.from_record(updated)

    async def submit_review(
        self,
        share_token_hash: str,
        *,
        decision: ReviewDecision,
        reviewer_name: str,
        reviewer_email: str | None,
        feedback: str | None,
        client_ip: str = "unknown",
    ) -> SharedReviewSubmissionResponse:
        """Record an immutable APPROVED or CHANGES_REQUESTED review via SECURITY DEFINER RPC."""
        self._rate_limiter.check(client_ip)
        async with share_transaction(share_token_hash) as conn:
            try:
                created = await self._review_repo.submit_shared_review(
                    share_token_hash,
                    decision=decision,
                    reviewer_name=reviewer_name,
                    reviewer_email=reviewer_email,
                    feedback=feedback,
                    connection=conn,
                )
            except asyncpg.RaiseError as exc:
                _raise_mapped_pg_validation(exc)

            if created is None:
                raise NotFoundError(message=_INVALID_OR_UNAVAILABLE_SHARE_MESSAGE)

            ctx = await self._review_repo.get_shared_context(
                share_token_hash, connection=conn
            )
            approval_status: ApprovalStatus = (
                ctx.approval_status if ctx is not None else decision
            )

        return SharedReviewSubmissionResponse(
            approval_status=approval_status,
            review=SharedReviewItem.from_record(created),
        )


def get_client_review_service() -> ClientReviewService:
    """FastAPI dependency provider for ClientReviewService."""
    return ClientReviewService()
