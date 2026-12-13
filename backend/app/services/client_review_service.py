"""Application service for owner share-link management and public client reviews."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

import asyncpg
from fastapi import Depends

from app.core.config import Settings, settings
from app.services.rate_limiter import SlidingWindowRateLimiter
from app.core.exceptions import (
    AppException,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.db.context import generate_share_token, hash_share_token, share_transaction, tenant_transaction
from app.repositories import (
    ApprovalStatus,
    BriefsRepository,
    ClientClarificationStatus,
    ClientReviewRepository,
    DbActor,
    ProjectsRepository,
    ReviewDecision,
)
from app.schemas.persistence import (
    OwnerBriefReviewItem,
    OwnerClarificationRequestItem,
    OwnerClarificationRequestListResponse,
    OwnerClarificationRequestUpdateRequest,
    OwnerCommentCreateRequest,
    OwnerCommentItem,
    OwnerCommentListResponse,
    OwnerCommentMarkReadResponse,
    OwnerReviewListResponse,
    SharedBriefResponse,
    SharedClarificationAnswerRequest,
    SharedClarificationItem,
    SharedClarificationListResponse,
    SharedClarificationRequestCreateRequest,
    SharedClarificationRequestItem,
    SharedClarificationRequestListResponse,
    SharedCommentCreateRequest,
    SharedCommentItem,
    SharedCommentListResponse,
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


class PublicReviewRateLimiter(SlidingWindowRateLimiter):
    """Sliding-window rate limiter keyed strictly by client IP."""

    def __init__(
        self,
        *,
        max_requests: int = 60,
        window_seconds: int = 60,
        use_shared_store: bool = True,
        fail_closed_on_store_error: bool = True,
    ) -> None:
        super().__init__(
            scope="public_review",
            max_requests=max_requests,
            window_seconds=window_seconds,
            exceeded_message="Too many client review requests. Please try again shortly.",
            use_shared_store=use_shared_store,
            fail_closed_on_store_error=fail_closed_on_store_error,
        )

    def check(self, client_key: str) -> None:
        """Record a request synchronously using the local window (for direct/unit callers)."""
        self.check_local(client_key)

    async def check_async(self, client_key: str) -> None:
        """Record a request via PostgreSQL distributed store when pooled."""
        await self.check_and_record_async(client_key)


_shared_public_rate_limiter = PublicReviewRateLimiter(
    max_requests=settings.public_review_rate_limit_count,
    window_seconds=settings.public_review_rate_limit_window_seconds,
)


def get_public_review_rate_limiter() -> PublicReviewRateLimiter:
    """Return process-wide sliding-window rate limiter for public share routes."""
    return _shared_public_rate_limiter


def _raise_mapped_pg_validation(exc: asyncpg.PostgresError) -> None:
    """Convert PostgreSQL validation raises into safe HTTP errors without leaking SQL details."""
    raw = str(exc).splitlines()[0].strip()
    if "PARENT_COMMENT_NOT_FOUND" in raw:
        raise NotFoundError(
            message="Parent comment was not found for this share link."
        ) from exc
    if "CLARIFICATIONS_DISABLED" in raw:
        raise ForbiddenError(
            message="Clarification requests are disabled for this share link."
        ) from exc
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

    async def list_project_comments(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        share_link_id: UUID | None = None,
    ) -> OwnerCommentListResponse:
        """List chronological comments across an owned project's share links."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(actor, project_id, connection=conn)
            if project is None:
                raise NotFoundError(message="Project not found.")

            if share_link_id is not None:
                link = await self._review_repo.get_share_link(
                    actor, project_id, share_link_id, connection=conn
                )
                if link is None:
                    raise NotFoundError(message="Share link not found.")

            comments, unread_client_count = await self._review_repo.list_comments_for_owner(
                actor,
                project_id,
                share_link_id=share_link_id,
                connection=conn,
            )

        items = [OwnerCommentItem.from_record(item) for item in comments]
        return OwnerCommentListResponse(
            items=items,
            total=len(items),
            unread_client_count=unread_client_count,
        )

    async def create_owner_comment(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        payload: OwnerCommentCreateRequest,
        default_author_name: str | None = None,
    ) -> OwnerCommentItem:
        """Post an authenticated project owner reply/comment to a share-link thread."""
        author_name = (
            payload.author_name
            or (
                default_author_name.strip()
                if default_author_name and default_author_name.strip()
                else None
            )
            or "Project Owner"
        )[:120]

        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(actor, project_id, connection=conn)
            if project is None:
                raise NotFoundError(message="Project not found.")

            target_share_link_id = payload.share_link_id
            if payload.parent_comment_id is not None:
                parent = await self._review_repo.get_comment_for_owner(
                    actor, project_id, payload.parent_comment_id, connection=conn
                )
                if parent is None:
                    raise NotFoundError(message="Parent comment not found.")
                if (
                    target_share_link_id is not None
                    and target_share_link_id != parent.share_link_id
                ):
                    raise AppException(
                        status_code=422,
                        code="VALIDATION_ERROR",
                        message="Reply share_link_id does not match the target comment thread.",
                    )
                target_share_link_id = parent.share_link_id

            assert target_share_link_id is not None
            link = await self._review_repo.get_share_link(
                actor, project_id, target_share_link_id, connection=conn
            )
            if link is None:
                raise NotFoundError(message="Share link not found.")
            if link.derive_status(now=datetime.now(timezone.utc)) != "ACTIVE":
                raise ConflictError(
                    message="Cannot post a reply to an expired or revoked share link."
                )

            created = await self._review_repo.create_owner_comment(
                actor,
                project_id=project_id,
                share_link_id=target_share_link_id,
                parent_comment_id=payload.parent_comment_id,
                author_name=author_name,
                body=payload.body,
                connection=conn,
            )

        return OwnerCommentItem.from_record(created)

    async def mark_project_comments_read(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        share_link_id: UUID | None = None,
    ) -> OwnerCommentMarkReadResponse:
        """Mark unread client comments for a project (or specific link) as read."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(actor, project_id, connection=conn)
            if project is None:
                raise NotFoundError(message="Project not found.")
            if share_link_id is not None:
                link = await self._review_repo.get_share_link(
                    actor, project_id, share_link_id, connection=conn
                )
                if link is None:
                    raise NotFoundError(message="Share link not found.")

            marked_count, unread_remaining = await self._review_repo.mark_client_comments_read(
                actor,
                project_id=project_id,
                share_link_id=share_link_id,
                connection=conn,
            )

        return OwnerCommentMarkReadResponse(
            marked_count=marked_count,
            unread_client_count=unread_remaining,
        )

    async def list_project_clarification_requests(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        status: ClientClarificationStatus | None = None,
    ) -> OwnerClarificationRequestListResponse:
        """List client-initiated clarification requests for an owned project."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(actor, project_id, connection=conn)
            if project is None:
                raise NotFoundError(message="Project not found.")

            all_requests = await self._review_repo.list_clarification_requests_for_owner(
                actor, project_id, connection=conn
            )

        filtered = (
            [item for item in all_requests if item.status == status]
            if status is not None
            else all_requests
        )
        return OwnerClarificationRequestListResponse(
            items=[OwnerClarificationRequestItem.from_record(item) for item in filtered],
            total=len(all_requests),
            open_count=sum(1 for item in all_requests if item.status == "OPEN"),
            answered_count=sum(1 for item in all_requests if item.status == "ANSWERED"),
            resolved_count=sum(1 for item in all_requests if item.status == "RESOLVED"),
        )

    async def update_project_clarification_request(
        self,
        actor: DbActor,
        *,
        project_id: UUID,
        request_id: UUID,
        payload: OwnerClarificationRequestUpdateRequest,
    ) -> OwnerClarificationRequestItem:
        """Answer, resolve, or reopen a client-initiated clarification request."""
        async with tenant_transaction(
            actor_user_id=actor.user_id,
            claim_token_hash=actor.claim_token_hash,
        ) as conn:
            project = await self._projects_repo.get_by_id(actor, project_id, connection=conn)
            if project is None:
                raise NotFoundError(message="Project not found.")

            existing = await self._review_repo.get_clarification_request_for_owner(
                actor, project_id, request_id, connection=conn
            )
            if existing is None:
                raise NotFoundError(message="Client clarification request not found.")

            next_response = (
                payload.owner_response
                if payload.owner_response is not None
                else existing.owner_response
            )
            if payload.status is not None:
                next_status: ClientClarificationStatus = payload.status
                if next_status == "OPEN" and payload.owner_response is None:
                    next_response = None
            else:
                next_status = "ANSWERED" if next_response is not None else "OPEN"

            if next_status == "ANSWERED" and not next_response:
                raise AppException(
                    status_code=422,
                    code="VALIDATION_ERROR",
                    message=(
                        "An owner response is required when marking a clarification request ANSWERED."
                    ),
                )

            try:
                updated = await self._review_repo.update_clarification_request_for_owner(
                    actor,
                    project_id=project_id,
                    request_id=request_id,
                    status=next_status,
                    owner_response=next_response,
                    connection=conn,
                )
            except asyncpg.RaiseError as exc:
                _raise_mapped_pg_validation(exc)

            if updated is None:
                raise NotFoundError(message="Client clarification request not found.")

        return OwnerClarificationRequestItem.from_record(updated)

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
        await self._rate_limiter.check_async(client_ip)
        async with share_transaction(share_token_hash) as conn:
            if hasattr(self._review_repo, "get_shared_workspace_bundle"):
                bundle = await self._review_repo.get_shared_workspace_bundle(
                    share_token_hash, connection=conn
                )
                if bundle is None:
                    raise NotFoundError(message=_INVALID_OR_UNAVAILABLE_SHARE_MESSAGE)
                ctx = bundle["context"]
                brief = bundle["brief"]
                clarifications = bundle["clarifications"]
                reviews = bundle["reviews"]
                comments = bundle["comments"]
                clarification_requests = bundle["clarification_requests"]
            else:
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
                comments = await self._review_repo.list_shared_comments(
                    share_token_hash, connection=conn
                )
                clarification_requests = (
                    await self._review_repo.list_shared_clarification_requests(
                        share_token_hash, connection=conn
                    )
                    if ctx.allow_clarifications
                    else []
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
            comments=[SharedCommentItem.from_record(item) for item in comments],
            clarification_requests=[
                SharedClarificationRequestItem.from_record(item)
                for item in clarification_requests
            ],
        )

    async def get_shared_brief(
        self,
        share_token_hash: str,
        *,
        client_ip: str = "unknown",
    ) -> SharedBriefResponse:
        """Return read-only current brief for a valid share token."""
        await self._rate_limiter.check_async(client_ip)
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
        await self._rate_limiter.check_async(client_ip)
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
        await self._rate_limiter.check_async(client_ip)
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
        await self._rate_limiter.check_async(client_ip)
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

    async def list_shared_comments(
        self,
        share_token_hash: str,
        *,
        client_ip: str = "unknown",
    ) -> SharedCommentListResponse:
        """List chronological comments scoped strictly to the presenting share link."""
        await self._rate_limiter.check_async(client_ip)
        async with share_transaction(share_token_hash) as conn:
            ctx = await self._review_repo.get_shared_context(
                share_token_hash, connection=conn
            )
            if ctx is None:
                raise NotFoundError(message=_INVALID_OR_UNAVAILABLE_SHARE_MESSAGE)

            comments = await self._review_repo.list_shared_comments(
                share_token_hash, connection=conn
            )

        items = [SharedCommentItem.from_record(item) for item in comments]
        return SharedCommentListResponse(items=items, total=len(items))

    async def create_shared_comment(
        self,
        share_token_hash: str,
        *,
        payload: SharedCommentCreateRequest,
        client_ip: str = "unknown",
    ) -> SharedCommentItem:
        """Post a client comment or reply strictly on an active, unrevoked share link."""
        await self._rate_limiter.check_async(client_ip)
        async with share_transaction(share_token_hash) as conn:
            try:
                created = await self._review_repo.create_shared_comment(
                    share_token_hash,
                    author_name=payload.author_name,
                    body=payload.body,
                    parent_comment_id=payload.parent_comment_id,
                    connection=conn,
                )
            except asyncpg.RaiseError as exc:
                _raise_mapped_pg_validation(exc)

            if created is None:
                raise NotFoundError(message=_INVALID_OR_UNAVAILABLE_SHARE_MESSAGE)

        return SharedCommentItem.from_record(created)

    async def list_shared_clarification_requests(
        self,
        share_token_hash: str,
        *,
        client_ip: str = "unknown",
    ) -> SharedClarificationRequestListResponse:
        """List client-initiated clarification requests scoped to the presenting share link."""
        await self._rate_limiter.check_async(client_ip)
        async with share_transaction(share_token_hash) as conn:
            ctx = await self._review_repo.get_shared_context(
                share_token_hash, connection=conn
            )
            if ctx is None:
                raise NotFoundError(message=_INVALID_OR_UNAVAILABLE_SHARE_MESSAGE)

            requests = (
                await self._review_repo.list_shared_clarification_requests(
                    share_token_hash, connection=conn
                )
                if ctx.allow_clarifications
                else []
            )

        return SharedClarificationRequestListResponse(
            allow_clarifications=ctx.allow_clarifications,
            items=[
                SharedClarificationRequestItem.from_record(item) for item in requests
            ],
        )

    async def create_shared_clarification_request(
        self,
        share_token_hash: str,
        *,
        payload: SharedClarificationRequestCreateRequest,
        client_ip: str = "unknown",
    ) -> SharedClarificationRequestItem:
        """Create a new client clarification request when link is active and enabled."""
        await self._rate_limiter.check_async(client_ip)
        async with share_transaction(share_token_hash) as conn:
            ctx = await self._review_repo.get_shared_context(
                share_token_hash, connection=conn
            )
            if ctx is None:
                raise NotFoundError(message=_INVALID_OR_UNAVAILABLE_SHARE_MESSAGE)
            if not ctx.allow_clarifications:
                raise ForbiddenError(
                    message="Clarification requests are disabled for this share link."
                )

            try:
                created = await self._review_repo.create_shared_clarification_request(
                    share_token_hash,
                    requester_name=payload.requester_name,
                    question=payload.question,
                    context_note=payload.context_note,
                    connection=conn,
                )
            except asyncpg.RaiseError as exc:
                _raise_mapped_pg_validation(exc)

            if created is None:
                raise NotFoundError(message=_INVALID_OR_UNAVAILABLE_SHARE_MESSAGE)

        return SharedClarificationRequestItem.from_record(created)


def get_client_review_service() -> ClientReviewService:
    """FastAPI dependency provider for ClientReviewService."""
    return ClientReviewService()
