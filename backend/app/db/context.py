"""Transaction-local PostgreSQL tenant context, anonymous claim-token, and share-token helpers.

Implements BriefReady's Strategy B security contract for Supabase Transaction Pooler
connections: every database operation runs inside an explicit ``asyncpg`` transaction
with ``SET LOCAL ROLE briefready_app`` and transaction-local ``app.actor_user_id``,
``app.claim_token_hash``, or isolated ``app.share_token_hash`` GUCs configured via
parameterized ``pg_catalog.set_config``.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import asyncpg

from app.db.pool import get_db_pool

APP_ROLE = "briefready_app"
CLAIM_TOKEN_BYTE_LENGTH = 32
SHARE_TOKEN_BYTE_LENGTH = 32
_SHA256_HEX_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def generate_claim_token() -> str:
    """Generate a high-entropy URL-safe anonymous project claim token."""
    return secrets.token_urlsafe(CLAIM_TOKEN_BYTE_LENGTH)


def generate_share_token() -> str:
    """Generate a high-entropy URL-safe client review share token."""
    return secrets.token_urlsafe(SHARE_TOKEN_BYTE_LENGTH)


def hash_claim_token(claim_token: str) -> str:
    """Return the lowercase 64-char SHA-256 hex digest of a raw claim token."""
    if not isinstance(claim_token, str):
        raise ValueError("Claim token must be a string.")
    normalized = claim_token.strip()
    if not normalized:
        raise ValueError("Claim token must be a non-empty string.")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def hash_share_token(share_token: str) -> str:
    """Return the lowercase 64-char SHA-256 hex digest of a raw share token."""
    if not isinstance(share_token, str):
        raise ValueError("Share token must be a string.")
    normalized = share_token.strip()
    if not normalized:
        raise ValueError("Share token must be a non-empty string.")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def validate_claim_token_hash(claim_token_hash: str) -> str:
    """Validate that a claim token hash is a lowercase 64-char SHA-256 hex string."""
    if not isinstance(claim_token_hash, str) or not _SHA256_HEX_PATTERN.fullmatch(
        claim_token_hash
    ):
        raise ValueError(
            "Claim token hash must be a 64-character lowercase hexadecimal SHA-256 digest."
        )
    return claim_token_hash


def validate_share_token_hash(share_token_hash: str) -> str:
    """Validate that a share token hash is a lowercase 64-char SHA-256 hex string."""
    if not isinstance(share_token_hash, str) or not _SHA256_HEX_PATTERN.fullmatch(
        share_token_hash
    ):
        raise ValueError(
            "Share token hash must be a 64-character lowercase hexadecimal SHA-256 digest."
        )
    return share_token_hash


def verify_claim_token(claim_token: str, expected_hash: str) -> bool:
    """Verify a raw claim token against a stored SHA-256 hash in constant time."""
    try:
        actual_hash = hash_claim_token(claim_token)
        validated_expected = validate_claim_token_hash(expected_hash)
    except ValueError:
        return False
    return hmac.compare_digest(actual_hash, validated_expected)


def verify_share_token(share_token: str, expected_hash: str) -> bool:
    """Verify a raw share token against a stored SHA-256 hash in constant time."""
    try:
        actual_hash = hash_share_token(share_token)
        validated_expected = validate_share_token_hash(expected_hash)
    except ValueError:
        return False
    return hmac.compare_digest(actual_hash, validated_expected)


def normalize_actor_user_id(actor_user_id: UUID | str | None) -> str:
    """Normalize an authenticated user UUID to canonical string form or empty string."""
    if actor_user_id is None:
        return ""
    if isinstance(actor_user_id, UUID):
        return str(actor_user_id)
    if not isinstance(actor_user_id, str):
        raise ValueError("actor_user_id must be a UUID, string, or None.")
    stripped = actor_user_id.strip()
    if not stripped:
        return ""
    return str(UUID(stripped))


def normalize_claim_token_hash(claim_token_hash: str | None) -> str:
    """Normalize an optional claim-token SHA-256 hash or return an empty string."""
    if claim_token_hash is None:
        return ""
    if not isinstance(claim_token_hash, str):
        raise ValueError("claim_token_hash must be a string or None.")
    if claim_token_hash == "":
        return ""
    return validate_claim_token_hash(claim_token_hash)


def normalize_share_token_hash(share_token_hash: str | None) -> str:
    """Normalize an optional share-token SHA-256 hash or return an empty string."""
    if share_token_hash is None:
        return ""
    if not isinstance(share_token_hash, str):
        raise ValueError("share_token_hash must be a string or None.")
    if share_token_hash == "":
        return ""
    return validate_share_token_hash(share_token_hash)


async def apply_tenant_context(
    connection: asyncpg.Connection,
    *,
    actor_user_id: str,
    claim_token_hash: str,
    share_token_hash: str | None = None,
) -> None:
    """Apply transaction-local role and actor GUCs on an active transaction connection."""
    await connection.execute(f"SET LOCAL ROLE {APP_ROLE}")
    if share_token_hash is not None and share_token_hash != "":
        if actor_user_id or claim_token_hash:
            raise ValueError(
                "share_token_hash cannot be combined with actor_user_id or claim_token_hash."
            )
        await connection.execute(
            "SELECT pg_catalog.set_config('app.actor_user_id', $1, true), "
            "pg_catalog.set_config('app.claim_token_hash', $2, true), "
            "pg_catalog.set_config('app.share_token_hash', $3, true)",
            "",
            "",
            share_token_hash,
        )
        return

    await connection.execute(
        "SELECT pg_catalog.set_config('app.actor_user_id', $1, true), "
        "pg_catalog.set_config('app.claim_token_hash', $2, true)",
        actor_user_id,
        claim_token_hash,
    )


@asynccontextmanager
async def tenant_transaction(
    *,
    actor_user_id: UUID | str | None = None,
    claim_token_hash: str | None = None,
    share_token_hash: str | None = None,
    allow_anonymous_empty: bool = False,
    pool: asyncpg.Pool | None = None,
) -> AsyncIterator[asyncpg.Connection]:
    """Acquire a pooled connection and run a transaction scoped to the caller actor.

    Fails closed by default if no actor identity is provided, unless
    ``allow_anonymous_empty=True`` is explicitly passed. ``share_token_hash`` is
    strictly mutually exclusive with owner ``actor_user_id`` and ``claim_token_hash``.
    """
    normalized_user_id = normalize_actor_user_id(actor_user_id)
    normalized_claim_hash = normalize_claim_token_hash(claim_token_hash)
    normalized_share_hash = normalize_share_token_hash(share_token_hash)

    if normalized_share_hash and (normalized_user_id or normalized_claim_hash):
        raise ValueError(
            "share_token_hash cannot be combined with actor_user_id or claim_token_hash."
        )

    if (
        not allow_anonymous_empty
        and not normalized_user_id
        and not normalized_claim_hash
        and not normalized_share_hash
    ):
        raise ValueError(
            "At least one actor identity (actor_user_id, claim_token_hash, or share_token_hash) is required."
        )

    target_pool = pool if pool is not None else get_db_pool()
    # Retry once strictly during acquire/setup if an idle pooled socket was closed remotely.
    for setup_attempt in range(2):
        setup_complete = False
        try:
            async with target_pool.acquire() as connection:
                async with connection.transaction():
                    await apply_tenant_context(
                        connection,
                        actor_user_id=normalized_user_id,
                        claim_token_hash=normalized_claim_hash,
                        share_token_hash=normalized_share_hash or None,
                    )
                    setup_complete = True
                    yield connection
                    return
        except (
            asyncpg.ConnectionDoesNotExistError,
            asyncpg.InterfaceError,
            ConnectionResetError,
            BrokenPipeError,
        ):
            if setup_complete or setup_attempt == 1:
                raise


@asynccontextmanager
async def share_transaction(
    share_token_hash: str,
    *,
    pool: asyncpg.Pool | None = None,
) -> AsyncIterator[asyncpg.Connection]:
    """Open an isolated transaction scoped exclusively to ``app.share_token_hash``."""
    validated_hash = validate_share_token_hash(share_token_hash)
    async with tenant_transaction(share_token_hash=validated_hash, pool=pool) as conn:
        yield conn
