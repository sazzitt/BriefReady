"""Offline unit tests for Supabase JWT verification (JWKS ES256/RS256 & legacy HS256)."""

from __future__ import annotations

import json
import time
from typing import Any
from uuid import UUID

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from app.core.auth import (
    JWKS_REFRESH_COOLDOWN_SECONDS,
    SupabaseJWTVerifier,
    get_jwt_verifier,
)
from app.core.config import Settings
from app.core.exceptions import ServiceUnavailableError, UnauthorizedError


def _generate_ec_keypair() -> tuple[Any, dict[str, Any]]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    jwk_dict = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(private_key.public_key()))
    jwk_dict["kid"] = "ec-key-1"
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "ES256"
    return private_key, jwk_dict


def _generate_rsa_keypair() -> tuple[Any, dict[str, Any]]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk_dict = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    jwk_dict["kid"] = "rsa-key-1"
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "RS256"
    return private_key, jwk_dict


class TestSupabaseJWTVerifier:
    """Comprehensive offline verification tests for asymmetric JWKS and legacy HS256."""

    @pytest.mark.anyio
    async def test_verifies_es256_jwt_via_jwks_and_caches_keys(self) -> None:
        private_key, public_jwk = _generate_ec_keypair()
        fetch_count = 0

        async def fake_fetcher(url: str, timeout: float) -> dict[str, Any]:
            nonlocal fetch_count
            fetch_count += 1
            assert url == "https://demo.supabase.co/auth/v1/.well-known/jwks.json"
            assert timeout == 5.0
            return {"keys": [public_jwk]}

        verifier = SupabaseJWTVerifier(
            supabase_url="https://demo.supabase.co",
            audience="authenticated",
            jwks_timeout_seconds=5.0,
            jwks_fetcher=fake_fetcher,
        )

        user_uuid = UUID("11111111-2222-3333-4444-555555555555")
        now = int(time.time())
        token = jwt.encode(
            {
                "sub": str(user_uuid),
                "aud": "authenticated",
                "iss": "https://demo.supabase.co/auth/v1",
                "email": "  alice@example.com ",
                "user_metadata": {"name": "  Alice OAuth  "},
                "role": "authenticated",
                "session_id": "sess-1",
                "exp": now + 300,
            },
            private_key,
            algorithm="ES256",
            headers={"kid": "ec-key-1"},
        )

        claims1 = await verifier.verify_token(token)
        claims2 = await verifier.verify_token(token)

        assert fetch_count == 1
        assert claims1.user_id == user_uuid
        assert claims1.email == "alice@example.com"
        assert claims1.full_name == "Alice OAuth"
        assert claims1.role == "authenticated"
        assert claims1.session_id == "sess-1"
        assert claims2 == claims1

    @pytest.mark.anyio
    async def test_verifies_rs256_jwt_and_prefers_full_name_metadata(self) -> None:
        private_key, public_jwk = _generate_rsa_keypair()

        async def fake_fetcher(url: str, timeout: float) -> dict[str, Any]:
            return {"keys": [public_jwk]}

        verifier = SupabaseJWTVerifier(
            supabase_url="https://demo.supabase.co/",
            jwks_fetcher=fake_fetcher,
        )
        now = int(time.time())
        token = jwt.encode(
            {
                "sub": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                "aud": "authenticated",
                "iss": "https://demo.supabase.co/auth/v1",
                "email": "bob@example.com",
                "user_metadata": {"full_name": "Bob Builder", "name": "Bob Ignored"},
                "exp": now + 300,
            },
            private_key,
            algorithm="RS256",
            headers={"kid": "rsa-key-1"},
        )

        claims = await verifier.verify_token(token)
        assert claims.full_name == "Bob Builder"
        assert claims.email == "bob@example.com"

    @pytest.mark.anyio
    async def test_rotates_unknown_kid_once_then_enforces_refresh_cooldown(self) -> None:
        old_priv, old_jwk = _generate_ec_keypair()
        new_priv, new_jwk = _generate_ec_keypair()
        new_jwk["kid"] = "ec-key-2"

        clock_now = 100.0
        fetch_calls = 0

        async def rotating_fetcher(url: str, timeout: float) -> dict[str, Any]:
            nonlocal fetch_calls
            fetch_calls += 1
            if fetch_calls == 1:
                return {"keys": [old_jwk]}
            return {"keys": [old_jwk, new_jwk]}

        verifier = SupabaseJWTVerifier(
            supabase_url="https://demo.supabase.co",
            jwks_fetcher=rotating_fetcher,
            clock=lambda: clock_now,
        )

        now = int(time.time())
        token_old = jwt.encode(
            {
                "sub": "11111111-2222-3333-4444-555555555555",
                "aud": "authenticated",
                "iss": "https://demo.supabase.co/auth/v1",
                "exp": now + 300,
            },
            old_priv,
            algorithm="ES256",
            headers={"kid": "ec-key-1"},
        )
        await verifier.verify_token(token_old)
        assert fetch_calls == 1

        # Advance past cooldown so key rotation refreshes JWKS cleanly
        clock_now += JWKS_REFRESH_COOLDOWN_SECONDS + 1.0
        token_new = jwt.encode(
            {
                "sub": "11111111-2222-3333-4444-555555555555",
                "aud": "authenticated",
                "iss": "https://demo.supabase.co/auth/v1",
                "exp": now + 300,
            },
            new_priv,
            algorithm="ES256",
            headers={"kid": "ec-key-2"},
        )
        claims = await verifier.verify_token(token_new)
        assert claims.user_id == UUID("11111111-2222-3333-4444-555555555555")
        assert fetch_calls == 2

        # Unknown kid spam within cooldown must NOT trigger extra JWKS fetches
        token_unknown = jwt.encode(
            {
                "sub": "11111111-2222-3333-4444-555555555555",
                "aud": "authenticated",
                "iss": "https://demo.supabase.co/auth/v1",
                "exp": now + 300,
            },
            new_priv,
            algorithm="ES256",
            headers={"kid": "nonexistent-kid"},
        )
        with pytest.raises(UnauthorizedError, match="unknown authentication token key"):
            await verifier.verify_token(token_unknown)
        assert fetch_calls == 2

    @pytest.mark.anyio
    async def test_rejects_hs256_when_secret_not_configured_and_allows_when_enabled(self) -> None:
        secret = "test-legacy-hs256-secret-value-at-least-32b"
        now = int(time.time())
        hs_token = jwt.encode(
            {
                "sub": "11111111-2222-3333-4444-555555555555",
                "aud": "authenticated",
                "iss": "https://demo.supabase.co/auth/v1",
                "email": "legacy@example.com",
                "exp": now + 300,
            },
            secret,
            algorithm="HS256",
        )

        jwks_only = SupabaseJWTVerifier(
            supabase_url="https://demo.supabase.co",
            jwt_secret=None,
        )
        with pytest.raises(UnauthorizedError, match="Legacy symmetric"):
            await jwks_only.verify_token(hs_token)

        with_secret = SupabaseJWTVerifier(
            supabase_url="https://demo.supabase.co",
            jwt_secret=secret,
        )
        claims = await with_secret.verify_token(hs_token)
        assert claims.email == "legacy@example.com"

    @pytest.mark.anyio
    async def test_rejects_expired_wrong_aud_wrong_iss_none_alg_and_bad_sub(self) -> None:
        private_key, public_jwk = _generate_ec_keypair()

        async def fake_fetcher(url: str, timeout: float) -> dict[str, Any]:
            return {"keys": [public_jwk]}

        verifier = SupabaseJWTVerifier(
            supabase_url="https://demo.supabase.co",
            jwks_fetcher=fake_fetcher,
        )
        now = int(time.time())

        expired = jwt.encode(
            {
                "sub": "11111111-2222-3333-4444-555555555555",
                "aud": "authenticated",
                "iss": "https://demo.supabase.co/auth/v1",
                "exp": now - 60,
            },
            private_key,
            algorithm="ES256",
            headers={"kid": "ec-key-1"},
        )
        with pytest.raises(UnauthorizedError):
            await verifier.verify_token(expired)

        wrong_aud = jwt.encode(
            {
                "sub": "11111111-2222-3333-4444-555555555555",
                "aud": "wrong-aud",
                "iss": "https://demo.supabase.co/auth/v1",
                "exp": now + 300,
            },
            private_key,
            algorithm="ES256",
            headers={"kid": "ec-key-1"},
        )
        with pytest.raises(UnauthorizedError):
            await verifier.verify_token(wrong_aud)

        wrong_iss = jwt.encode(
            {
                "sub": "11111111-2222-3333-4444-555555555555",
                "aud": "authenticated",
                "iss": "https://evil.supabase.co/auth/v1",
                "exp": now + 300,
            },
            private_key,
            algorithm="ES256",
            headers={"kid": "ec-key-1"},
        )
        with pytest.raises(UnauthorizedError):
            await verifier.verify_token(wrong_iss)

        bad_sub = jwt.encode(
            {
                "sub": "not-a-uuid",
                "aud": "authenticated",
                "iss": "https://demo.supabase.co/auth/v1",
                "exp": now + 300,
            },
            private_key,
            algorithm="ES256",
            headers={"kid": "ec-key-1"},
        )
        with pytest.raises(UnauthorizedError, match="subject"):
            await verifier.verify_token(bad_sub)

        alg_none = jwt.encode(
            {"sub": "11111111-2222-3333-4444-555555555555", "exp": now + 300},
            key=None,
            algorithm="none",
        )
        with pytest.raises(UnauthorizedError, match="Unsupported"):
            await verifier.verify_token(alg_none)

        with pytest.raises(UnauthorizedError, match="Malformed"):
            await verifier.verify_token("a" * 16385)

    @pytest.mark.anyio
    async def test_raises_service_unavailable_when_unconfigured_or_jwks_fails(self) -> None:
        unconfigured = SupabaseJWTVerifier(supabase_url=None, jwt_secret=None)
        with pytest.raises(ServiceUnavailableError):
            await unconfigured.verify_token("anything")

        private_key, _ = _generate_ec_keypair()

        async def broken_fetcher(url: str, timeout: float) -> dict[str, Any]:
            raise httpx.ConnectError("network down")

        verifier = SupabaseJWTVerifier(
            supabase_url="https://demo.supabase.co",
            jwks_fetcher=broken_fetcher,
        )
        token = jwt.encode(
            {
                "sub": "11111111-2222-3333-4444-555555555555",
                "aud": "authenticated",
                "iss": "https://demo.supabase.co/auth/v1",
                "exp": int(time.time()) + 300,
            },
            private_key,
            algorithm="ES256",
            headers={"kid": "ec-key-1"},
        )
        with pytest.raises(ServiceUnavailableError, match="signing keys"):
            await verifier.verify_token(token)

    def test_get_jwt_verifier_and_settings_validation(self) -> None:
        cfg = Settings(_env_file=None, supabase_url="https://abc.supabase.co/")
        assert cfg.supabase_url == "https://abc.supabase.co"
        assert cfg.resolve_supabase_issuer() == "https://abc.supabase.co/auth/v1"
        assert (
            cfg.resolve_supabase_jwks_url()
            == "https://abc.supabase.co/auth/v1/.well-known/jwks.json"
        )
        verifier = get_jwt_verifier(cfg)
        assert verifier.is_configured is True
