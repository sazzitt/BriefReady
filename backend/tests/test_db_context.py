"""Automated offline tests for transaction-local tenant DB context and claim tokens."""

from __future__ import annotations

import hashlib
from contextlib import asynccontextmanager
from uuid import UUID

import pytest

from app.core.exceptions import ServiceUnavailableError
from app.db import (
    APP_ROLE,
    generate_claim_token,
    hash_claim_token,
    normalize_actor_user_id,
    normalize_claim_token_hash,
    tenant_transaction,
    validate_claim_token_hash,
    verify_claim_token,
)


class _RecordingConnection:
    """Fake asyncpg connection recording transaction boundaries and SQL calls."""

    def __init__(self) -> None:
        self.events: list[tuple[object, ...]] = []

    @asynccontextmanager
    async def transaction(self):
        self.events.append(("tx_enter",))
        try:
            yield self
        except Exception:
            self.events.append(("tx_rollback",))
            raise
        else:
            self.events.append(("tx_commit",))

    async def execute(self, query: str, *args: object) -> str:
        self.events.append(("execute", query, args))
        return "OK"


class _RecordingPool:
    """Fake asyncpg pool yielding a recording connection."""

    def __init__(self, connection: _RecordingConnection) -> None:
        self.connection = connection
        self.acquire_count = 0
        self.release_count = 0

    @asynccontextmanager
    async def acquire(self):
        self.acquire_count += 1
        try:
            yield self.connection
        finally:
            self.release_count += 1


class TestClaimTokenUtilities:
    """Tests for claim-token generation, SHA-256 hashing, and constant-time verification."""

    def test_generate_hash_and_verify_claim_token(self) -> None:
        token_a = generate_claim_token()
        token_b = generate_claim_token()

        assert isinstance(token_a, str)
        assert len(token_a) >= 32
        assert token_a != token_b

        digest = hash_claim_token(token_a)
        assert digest == hashlib.sha256(token_a.encode("utf-8")).hexdigest()
        assert len(digest) == 64
        assert digest == digest.lower()
        assert validate_claim_token_hash(digest) == digest
        assert verify_claim_token(token_a, digest) is True
        assert verify_claim_token(token_b, digest) is False

    @pytest.mark.parametrize("bad_token", ["", "   ", None, 12345])
    def test_rejects_invalid_raw_claim_token(self, bad_token: object) -> None:
        with pytest.raises(ValueError, match="Claim token"):
            hash_claim_token(bad_token)  # type: ignore[arg-type]

        valid_digest = "a" * 64
        assert verify_claim_token(bad_token, valid_digest) is False  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "bad_hash",
        [
            "",
            "abc",
            "a" * 63,
            "a" * 65,
            "A" * 64,
            "g" * 64,
            None,
        ],
    )
    def test_rejects_non_sha256_lowercase_hex_hashes(self, bad_hash: object) -> None:
        with pytest.raises(ValueError, match="64-character lowercase hexadecimal"):
            validate_claim_token_hash(bad_hash)  # type: ignore[arg-type]

        assert verify_claim_token("valid-token", bad_hash) is False  # type: ignore[arg-type]


class TestActorNormalization:
    """Tests for UUID and claim-hash normalization."""

    def test_normalize_actor_user_id_accepts_uuid_or_canonical_string(self) -> None:
        sample_uuid = UUID("11111111-2222-3333-4444-555555555555")
        assert normalize_actor_user_id(None) == ""
        assert normalize_actor_user_id("   ") == ""
        assert normalize_actor_user_id(sample_uuid) == str(sample_uuid)
        assert normalize_actor_user_id(f"  {str(sample_uuid).upper()} ") == str(sample_uuid)

    def test_normalize_actor_user_id_rejects_invalid_values(self) -> None:
        with pytest.raises(ValueError):
            normalize_actor_user_id("not-a-uuid")
        with pytest.raises(ValueError):
            normalize_actor_user_id(123)  # type: ignore[arg-type]

    def test_normalize_claim_token_hash(self) -> None:
        digest = "0" * 64
        assert normalize_claim_token_hash(None) == ""
        assert normalize_claim_token_hash("") == ""
        assert normalize_claim_token_hash(digest) == digest
        with pytest.raises(ValueError):
            normalize_claim_token_hash("   ")
        with pytest.raises(ValueError):
            normalize_claim_token_hash("invalid")


class TestTenantTransaction:
    """Tests for transaction-local role and GUC setup under Strategy B."""

    @pytest.mark.anyio
    async def test_fails_closed_without_actor_identity_before_pool_acquire(self) -> None:
        connection = _RecordingConnection()
        pool = _RecordingPool(connection)

        with pytest.raises(ValueError, match="At least one actor identity"):
            async with tenant_transaction(pool=pool):  # type: ignore[arg-type]
                pass

        assert pool.acquire_count == 0
        assert connection.events == []

    @pytest.mark.anyio
    async def test_sets_role_and_authenticated_uid_inside_transaction(self) -> None:
        connection = _RecordingConnection()
        pool = _RecordingPool(connection)
        user_id = UUID("12345678-1234-5678-1234-567812345678")

        async with tenant_transaction(actor_user_id=user_id, pool=pool) as conn:  # type: ignore[arg-type]
            await conn.execute("SELECT 1")

        assert pool.acquire_count == 1
        assert pool.release_count == 1
        assert connection.events == [
            ("tx_enter",),
            ("execute", f"SET LOCAL ROLE {APP_ROLE}", ()),
            (
                "execute",
                "SELECT pg_catalog.set_config('app.actor_user_id', $1, true), "
                "pg_catalog.set_config('app.claim_token_hash', $2, true)",
                (str(user_id), ""),
            ),
            ("execute", "SELECT 1", ()),
            ("tx_commit",),
        ]

    @pytest.mark.anyio
    async def test_sets_anonymous_claim_hash_and_supports_dual_claim_handoff(self) -> None:
        connection = _RecordingConnection()
        pool = _RecordingPool(connection)
        user_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        claim_hash = hash_claim_token("anonymous-secret-token")

        async with tenant_transaction(
            actor_user_id=user_id,
            claim_token_hash=claim_hash,
            pool=pool,  # type: ignore[arg-type]
        ):
            pass

        assert connection.events[2] == (
            "execute",
            "SELECT pg_catalog.set_config('app.actor_user_id', $1, true), "
            "pg_catalog.set_config('app.claim_token_hash', $2, true)",
            (user_id, claim_hash),
        )

        anon_conn = _RecordingConnection()
        anon_pool = _RecordingPool(anon_conn)
        async with tenant_transaction(
            claim_token_hash=claim_hash,
            pool=anon_pool,  # type: ignore[arg-type]
        ):
            pass

        assert anon_conn.events[2] == (
            "execute",
            "SELECT pg_catalog.set_config('app.actor_user_id', $1, true), "
            "pg_catalog.set_config('app.claim_token_hash', $2, true)",
            ("", claim_hash),
        )

    @pytest.mark.anyio
    async def test_explicit_empty_context_and_rollback_on_error(self) -> None:
        connection = _RecordingConnection()
        pool = _RecordingPool(connection)

        with pytest.raises(RuntimeError, match="boom"):
            async with tenant_transaction(
                allow_anonymous_empty=True,
                pool=pool,  # type: ignore[arg-type]
            ):
                raise RuntimeError("boom")

        assert pool.acquire_count == 1
        assert pool.release_count == 1
        assert connection.events == [
            ("tx_enter",),
            ("execute", f"SET LOCAL ROLE {APP_ROLE}", ()),
            (
                "execute",
                "SELECT pg_catalog.set_config('app.actor_user_id', $1, true), "
                "pg_catalog.set_config('app.claim_token_hash', $2, true)",
                ("", ""),
            ),
            ("tx_rollback",),
        ]

    @pytest.mark.anyio
    async def test_raises_service_unavailable_when_global_pool_uninitialized(self) -> None:
        with pytest.raises(ServiceUnavailableError, match="unavailable"):
            async with tenant_transaction(allow_anonymous_empty=True):
                pass
