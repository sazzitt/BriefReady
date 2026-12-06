"""Shared repository transaction scope, actor context, and row mapping helpers."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import asyncpg

from app.core.exceptions import NotFoundError
from app.db.context import tenant_transaction, validate_claim_token_hash


@dataclass(frozen=True, slots=True)
class DbActor:
    """Caller identity passed into repositories for transaction-local RLS enforcement."""

    user_id: UUID | None = None
    claim_token_hash: str | None = None

    def __post_init__(self) -> None:
        if self.user_id is None and self.claim_token_hash is None:
            raise ValueError("DbActor requires user_id, claim_token_hash, or both.")
        if self.claim_token_hash is not None:
            validate_claim_token_hash(self.claim_token_hash)

    @classmethod
    def authenticated(cls, user_id: UUID) -> DbActor:
        """Construct an authenticated actor scoped to a verified Supabase user UUID."""
        return cls(user_id=user_id)

    @classmethod
    def anonymous(cls, claim_token_hash: str) -> DbActor:
        """Construct an anonymous actor scoped to a SHA-256 claim token digest."""
        return cls(claim_token_hash=claim_token_hash)

    @classmethod
    def claiming(cls, user_id: UUID, claim_token_hash: str) -> DbActor:
        """Construct a dual-identity actor used during anonymous project claim handoff."""
        return cls(user_id=user_id, claim_token_hash=claim_token_hash)


@asynccontextmanager
async def scoped_connection(
    actor: DbActor,
    *,
    connection: asyncpg.Connection | None = None,
    pool: asyncpg.Pool | None = None,
) -> AsyncIterator[asyncpg.Connection]:
    """Yield an active tenant-scoped connection, creating a transaction if needed."""
    if connection is not None:
        yield connection
        return
    async with tenant_transaction(
        actor_user_id=actor.user_id,
        claim_token_hash=actor.claim_token_hash,
        pool=pool,
    ) as tx_conn:
        yield tx_conn


def decode_jsonb(value: object, *, expected_type: type[dict] | type[list]) -> Any:
    """Decode an asyncpg JSONB field whether returned as text or Python object."""
    parsed = json.loads(value) if isinstance(value, str) else value
    if not isinstance(parsed, expected_type):
        raise ValueError(
            f"Expected JSONB {expected_type.__name__}, got {type(parsed).__name__}."
        )
    return parsed


def decode_str_list(value: object) -> list[str]:
    """Decode a JSONB string array column safely into list[str]."""
    raw_list = decode_jsonb(value, expected_type=list)
    return [str(item) for item in raw_list]


async def lock_project_for_actor(conn: asyncpg.Connection, project_id: UUID) -> None:
    """Lock the owning project row under RLS or fail with uniform NotFoundError."""
    row = await conn.fetchrow(
        "SELECT id FROM public.projects WHERE id = $1 FOR UPDATE",
        project_id,
    )
    if row is None:
        raise NotFoundError(message="Project not found.")


def group_requirement_codes(
    rows: list[Mapping[str, Any]],
    *,
    entity_key: str,
) -> dict[UUID, list[str]]:
    """Group linked requirement req_code values keyed by clarification/deliverable UUID."""
    grouped: dict[UUID, list[str]] = {}
    for row in rows:
        entity_id = row[entity_key]
        req_code = str(row["req_code"])
        grouped.setdefault(entity_id, []).append(req_code)
    return grouped
