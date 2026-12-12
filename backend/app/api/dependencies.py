"""FastAPI dependencies for Supabase JWT verification, user sync, and actor scoping."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Header

from app.core.auth import SupabaseJWTVerifier, VerifiedJWTClaims, get_jwt_verifier
from app.core.exceptions import UnauthorizedError
from app.db.context import hash_claim_token, hash_share_token
from app.repositories import DbActor, UserRecord, UsersRepository


@dataclass(frozen=True, slots=True)
class AuthenticatedCaller:
    """Verified Supabase user claims synchronized with public.users."""

    claims: VerifiedJWTClaims
    user: UserRecord

    @property
    def actor(self) -> DbActor:
        """Return DbActor scoped to the authenticated user."""
        return DbActor.authenticated(self.user.id)


@dataclass(frozen=True, slots=True)
class ActorContext:
    """Resolved request actor supporting either authenticated user or anonymous claim token."""

    user: UserRecord | None = None
    claims: VerifiedJWTClaims | None = None
    claim_token_hash: str | None = None

    @property
    def is_authenticated(self) -> bool:
        return self.user is not None

    @property
    def actor(self) -> DbActor:
        """Return DbActor preserving both user_id and optional claim_token_hash for RLS."""
        if self.user is not None:
            return DbActor(
                user_id=self.user.id,
                claim_token_hash=self.claim_token_hash,
            )
        if self.claim_token_hash is not None:
            return DbActor.anonymous(self.claim_token_hash)
        raise UnauthorizedError(message="Authentication or claim token required.")

    def claiming_actor(self) -> DbActor:
        """Return dual-context DbActor for claim_anonymous_project() handoff."""
        if self.user is None or self.claim_token_hash is None:
            raise UnauthorizedError(
                message="Both authenticated bearer token and X-Claim-Token are required.",
            )
        return DbActor.claiming(self.user.id, self.claim_token_hash)


def extract_bearer_token(authorization: str | None) -> str | None:
    """Parse an Authorization: Bearer <token> header cleanly."""
    if authorization is None:
        return None
    stripped = authorization.strip()
    if not stripped:
        return None
    scheme, _, token = stripped.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise UnauthorizedError(message="Invalid Authorization header format.")
    return token.strip()


def extract_claim_token_hash(x_claim_token: str | None) -> str | None:
    """Hash a non-empty raw X-Claim-Token header into SHA-256 hex digest server-side."""
    if x_claim_token is None:
        return None
    trimmed = x_claim_token.strip()
    if not trimmed:
        return None
    if len(trimmed) > 512:
        raise UnauthorizedError(message="Invalid claim token header.")
    return hash_claim_token(trimmed)


def get_users_repository() -> UsersRepository:
    """Dependency provider for UsersRepository."""
    return UsersRepository()


def get_verifier_dependency() -> SupabaseJWTVerifier:
    """Dependency provider for cached SupabaseJWTVerifier."""
    return get_jwt_verifier()


async def get_current_user(
    authorization: str | None = Header(default=None),
    verifier: SupabaseJWTVerifier = Depends(get_verifier_dependency),
    users_repo: UsersRepository = Depends(get_users_repository),
) -> AuthenticatedCaller:
    """Require a valid Supabase JWT and synchronize the user row in public.users."""
    bearer = extract_bearer_token(authorization)
    if bearer is None:
        raise UnauthorizedError(message="Authorization bearer token required.")
    claims = await verifier.verify_token(bearer)
    user = await users_repo.sync_authenticated_user(
        user_id=claims.user_id,
        email=claims.email,
        full_name=claims.full_name,
    )
    return AuthenticatedCaller(claims=claims, user=user)


async def get_optional_actor_context(
    authorization: str | None = Header(default=None),
    x_claim_token: str | None = Header(default=None),
    verifier: SupabaseJWTVerifier = Depends(get_verifier_dependency),
    users_repo: UsersRepository = Depends(get_users_repository),
) -> ActorContext:
    """Resolve optional JWT user + optional X-Claim-Token hash (no error if both absent)."""
    claim_hash = extract_claim_token_hash(x_claim_token)
    bearer = extract_bearer_token(authorization)
    if bearer is None:
        return ActorContext(claim_token_hash=claim_hash)

    claims = await verifier.verify_token(bearer)
    user = await users_repo.sync_authenticated_user(
        user_id=claims.user_id,
        email=claims.email,
        full_name=claims.full_name,
    )
    return ActorContext(user=user, claims=claims, claim_token_hash=claim_hash)


async def get_actor_context(
    context: ActorContext = Depends(get_optional_actor_context),
) -> ActorContext:
    """Require either an authenticated user or a non-empty X-Claim-Token header."""
    if not context.is_authenticated and context.claim_token_hash is None:
        raise UnauthorizedError(
            message="Provide a valid Authorization bearer token or X-Claim-Token header.",
        )
    return context


def extract_share_token_hash(x_share_token: str | None) -> str:
    """Validate non-empty X-Share-Token header format and return its SHA-256 hex digest."""
    if x_share_token is None:
        raise UnauthorizedError(message="Share review token header is required.")
    trimmed = x_share_token.strip()
    if not trimmed or len(trimmed) > 512:
        raise UnauthorizedError(message="Invalid share review token header.")
    return hash_share_token(trimmed)


async def get_share_token_hash(
    x_share_token: str | None = Header(default=None),
) -> str:
    """FastAPI dependency extracting and hashing X-Share-Token without logging raw tokens."""
    return extract_share_token_hash(x_share_token)
