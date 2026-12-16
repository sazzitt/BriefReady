"""Repository for public.users profile reads and defensive auth synchronization."""

from __future__ import annotations

from collections.abc import Mapping
import time
from typing import Any
from uuid import UUID

import asyncpg

from app.core.exceptions import ConflictError, UnauthorizedError
from app.db.pool import get_pool_epoch
from app.repositories._base import DbActor, scoped_connection
from app.repositories.models import UserRecord

_USER_SYNC_CACHE_TTL_SECONDS = 1800.0
_SYNCED_USERS_CACHE: dict[tuple[object, UUID, str, str | None], tuple[float, UserRecord]] = {}


def clear_synced_user_cache() -> None:
    """Clear in-process synced user cache cleanly on pool shutdown/reset."""
    _SYNCED_USERS_CACHE.clear()

_USER_COLUMNS = "id, email, full_name, created_at, updated_at"

_UPSERT_USER_SQL = f"""
INSERT INTO public.users (id, email, full_name)
VALUES ($1, $2, $3)
ON CONFLICT (id) DO UPDATE
SET email = EXCLUDED.email,
    full_name = COALESCE(EXCLUDED.full_name, public.users.full_name)
WHERE public.users.email IS DISTINCT FROM EXCLUDED.email
   OR public.users.full_name IS DISTINCT FROM COALESCE(EXCLUDED.full_name, public.users.full_name)
RETURNING {_USER_COLUMNS}
""".strip()

_SELECT_USER_SQL = f"SELECT {_USER_COLUMNS} FROM public.users WHERE id = $1"


def _row_to_user(row: Mapping[str, Any]) -> UserRecord:
    return UserRecord(
        id=row["id"],
        email=row["email"],
        full_name=row["full_name"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class UsersRepository:
    """Data-access operations for public.users under transaction-local RLS."""

    def __init__(self, pool: asyncpg.Pool | None = None) -> None:
        self._pool = pool

    async def get_by_id(
        self,
        actor: DbActor,
        user_id: UUID,
        *,
        connection: asyncpg.Connection | None = None,
    ) -> UserRecord | None:
        """Fetch a user profile visible to the authenticated actor."""
        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            row = await conn.fetchrow(_SELECT_USER_SQL, user_id)
        return _row_to_user(row) if row is not None else None

    async def sync_authenticated_user(
        self,
        *,
        user_id: UUID,
        email: str | None,
        full_name: str | None = None,
        connection: asyncpg.Connection | None = None,
    ) -> UserRecord:
        """Defensively mirror Supabase Auth identity claims into public.users.

        Matches public.handle_new_auth_user() normalization and fails closed on
        cross-user duplicate email collisions (SQLSTATE 23505).
        """
        actor = DbActor.authenticated(user_id)
        normalized_email = (email or "").strip()[:320]
        normalized_full_name = (full_name or "").strip()[:200] or None

        cache_allowed = connection is None and (
            self._pool is None or isinstance(self._pool, asyncpg.Pool)
        )
        cache_key = (
            get_pool_epoch(),
            id(self._pool) if self._pool is not None else "global",
            user_id,
            normalized_email,
            normalized_full_name,
        )
        if cache_allowed and normalized_email:
            cached = _SYNCED_USERS_CACHE.get(cache_key)
            if cached is not None and cached[0] > time.monotonic():
                return cached[1]

        async with scoped_connection(actor, connection=connection, pool=self._pool) as conn:
            if not normalized_email:
                existing = await conn.fetchrow(_SELECT_USER_SQL, user_id)
                if existing is None:
                    raise UnauthorizedError(
                        message="Authenticated account is missing a verified email address.",
                    )
                return _row_to_user(existing)

            try:
                row = await conn.fetchrow(
                    _UPSERT_USER_SQL,
                    user_id,
                    normalized_email,
                    normalized_full_name,
                )
            except asyncpg.UniqueViolationError as exc:
                raise ConflictError(
                    message="Email address is already associated with another account.",
                ) from exc

            if row is None:
                row = await conn.fetchrow(_SELECT_USER_SQL, user_id)
                if row is None:
                    raise UnauthorizedError(message="Unable to load authenticated user profile.")

        record = _row_to_user(row)
        if cache_allowed and normalized_email:
            if len(_SYNCED_USERS_CACHE) >= 2048:
                _SYNCED_USERS_CACHE.clear()
            _SYNCED_USERS_CACHE[cache_key] = (
                time.monotonic() + _USER_SYNC_CACHE_TTL_SECONDS,
                record,
            )
        return record
