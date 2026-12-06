"""Supabase JWT verification with asymmetric JWKS discovery and optional legacy HS256."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
import jwt
from jwt import InvalidTokenError, PyJWK

from app.core.config import Settings, settings
from app.core.exceptions import ServiceUnavailableError, UnauthorizedError

ASYMMETRIC_JWT_ALGORITHMS: frozenset[str] = frozenset(
    {"ES256", "ES384", "RS256", "RS384", "RS512", "EdDSA"}
)
SYMMETRIC_JWT_ALGORITHMS: frozenset[str] = frozenset({"HS256"})
JWKS_REFRESH_COOLDOWN_SECONDS = 10.0

JWKSFetcher = Callable[[str, float], Awaitable[dict[str, Any]]]


@dataclass(frozen=True, slots=True)
class VerifiedJWTClaims:
    """Validated identity claims extracted from a Supabase access token."""

    user_id: UUID
    email: str | None
    full_name: str | None
    role: str | None = None
    session_id: str | None = None


async def _default_jwks_fetcher(jwks_url: str, timeout_seconds: float) -> dict[str, Any]:
    """Fetch JSON Web Key Set from Supabase Auth."""
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        response = await client.get(jwks_url, headers={"Accept": "application/json"})
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
        raise ValueError("Invalid JWKS payload structure.")
    return payload


def _extract_full_name(payload: dict[str, Any]) -> str | None:
    """Extract normalized full name from Supabase user_metadata claims."""
    metadata = payload.get("user_metadata")
    if not isinstance(metadata, dict):
        return None
    for key in ("full_name", "name"):
        raw_value = metadata.get(key)
        if isinstance(raw_value, str):
            trimmed = raw_value.strip()
            if trimmed:
                return trimmed[:200]
    return None


def _extract_email(payload: dict[str, Any]) -> str | None:
    """Extract normalized email claim if present and non-empty."""
    raw_email = payload.get("email")
    if not isinstance(raw_email, str):
        return None
    trimmed = raw_email.strip()
    return trimmed[:320] if trimmed else None


class SupabaseJWTVerifier:
    """Verifies Supabase Auth bearer JWTs via JWKS (preferred) or optional HS256 secret."""

    def __init__(
        self,
        *,
        supabase_url: str | None,
        audience: str = "authenticated",
        jwt_secret: str | None = None,
        jwks_ttl_seconds: float = 3600.0,
        jwks_timeout_seconds: float = 10.0,
        jwks_fetcher: JWKSFetcher | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._supabase_url = supabase_url.rstrip("/") if supabase_url else None
        self._issuer = f"{self._supabase_url}/auth/v1" if self._supabase_url else None
        self._jwks_url = (
            f"{self._issuer}/.well-known/jwks.json" if self._issuer else None
        )
        self._audience = audience
        self._jwt_secret = jwt_secret.strip() if jwt_secret and jwt_secret.strip() else None
        self._jwks_ttl_seconds = jwks_ttl_seconds
        self._jwks_timeout_seconds = jwks_timeout_seconds
        self._jwks_fetcher = jwks_fetcher or _default_jwks_fetcher
        self._clock = clock or time.monotonic

        self._lock = asyncio.Lock()
        self._cached_keys: list[dict[str, Any]] = []
        self._cache_expires_at: float = 0.0
        self._last_fetch_at: float = float("-inf")

    @property
    def is_configured(self) -> bool:
        """Return True if either JWKS discovery (supabase_url) or legacy HS256 secret exists."""
        return bool(self._jwks_url or self._jwt_secret)

    def invalidate_cache(self) -> None:
        """Clear cached JWKS keys."""
        self._cached_keys = []
        self._cache_expires_at = 0.0

    async def _get_jwks_keys(self, *, force_refresh: bool = False) -> list[dict[str, Any]]:
        if not self._jwks_url:
            raise ServiceUnavailableError(
                message="Supabase JWKS verification requires SUPABASE_URL configuration.",
            )

        now = self._clock()
        if not force_refresh and self._cached_keys and now < self._cache_expires_at:
            return self._cached_keys

        async with self._lock:
            now = self._clock()
            if not force_refresh and self._cached_keys and now < self._cache_expires_at:
                return self._cached_keys

            # Prevent unknown-kid DoS by rate-limiting forced refreshes.
            if (
                force_refresh
                and self._cached_keys
                and (now - self._last_fetch_at) < JWKS_REFRESH_COOLDOWN_SECONDS
            ):
                return self._cached_keys

            try:
                jwks_payload = await self._jwks_fetcher(
                    self._jwks_url, self._jwks_timeout_seconds
                )
                keys = [
                    entry
                    for entry in jwks_payload.get("keys", [])
                    if isinstance(entry, dict)
                ]
                if not keys:
                    raise ValueError("Supabase JWKS response contained no keys.")
            except (httpx.HTTPError, ValueError) as exc:
                raise ServiceUnavailableError(
                    message="Unable to retrieve Supabase authentication signing keys.",
                ) from exc

            fetched_at = self._clock()
            self._cached_keys = keys
            self._last_fetch_at = fetched_at
            self._cache_expires_at = fetched_at + self._jwks_ttl_seconds
            return self._cached_keys

    async def _resolve_signing_jwk(self, kid: str | None, alg: str) -> Any:
        keys = await self._get_jwks_keys(force_refresh=False)
        selected = self._select_jwk(keys, kid=kid, alg=alg)
        if selected is None and kid is not None:
            refreshed = await self._get_jwks_keys(force_refresh=True)
            selected = self._select_jwk(refreshed, kid=kid, alg=alg)
        if selected is None:
            raise UnauthorizedError(message="Invalid or unknown authentication token key.")
        try:
            return PyJWK.from_dict(selected).key
        except Exception as exc:
            raise UnauthorizedError(message="Invalid authentication signing key.") from exc

    @staticmethod
    def _select_jwk(
        keys: list[dict[str, Any]],
        *,
        kid: str | None,
        alg: str,
    ) -> dict[str, Any] | None:
        sig_keys = [
            key
            for key in keys
            if key.get("use", "sig") == "sig"
            and (key.get("alg") is None or key.get("alg") == alg)
        ]
        if kid is not None:
            for key in sig_keys:
                if key.get("kid") == kid:
                    return key
            return None
        if len(sig_keys) == 1:
            return sig_keys[0]
        return None

    async def verify_token(self, token: str) -> VerifiedJWTClaims:
        """Validate a bearer JWT and return typed user claims."""
        if not self.is_configured:
            raise ServiceUnavailableError(
                message="Supabase authentication is not configured.",
            )

        raw_token = token.strip() if isinstance(token, str) else ""
        if not raw_token:
            raise UnauthorizedError(message="Authentication token is missing.")
        if len(raw_token) > 16384:
            raise UnauthorizedError(message="Malformed authentication token.")

        try:
            header = jwt.get_unverified_header(raw_token)
        except InvalidTokenError as exc:
            raise UnauthorizedError(message="Malformed authentication token.") from exc

        alg = header.get("alg")
        if not isinstance(alg, str) or alg.lower() == "none":
            raise UnauthorizedError(message="Unsupported authentication token algorithm.")

        decode_options: dict[str, Any] = {
            "require": ["exp", "sub"],
            "verify_exp": True,
            "verify_aud": True,
            "verify_iss": self._issuer is not None,
        }

        if alg in ASYMMETRIC_JWT_ALGORITHMS:
            if not self._jwks_url:
                raise ServiceUnavailableError(
                    message="Supabase JWKS verification is not configured.",
                )
            kid_val = header.get("kid")
            if kid_val is not None and not isinstance(kid_val, str):
                raise UnauthorizedError(message="Malformed authentication token header.")
            signing_key = await self._resolve_signing_jwk(kid=kid_val, alg=alg)
            allowed_algorithms = [alg]
        elif alg in SYMMETRIC_JWT_ALGORITHMS:
            if not self._jwt_secret:
                raise UnauthorizedError(
                    message="Legacy symmetric authentication tokens are not enabled.",
                )
            signing_key = self._jwt_secret
            allowed_algorithms = ["HS256"]
        else:
            raise UnauthorizedError(message="Unsupported authentication token algorithm.")

        try:
            payload = jwt.decode(
                raw_token,
                key=signing_key,
                algorithms=allowed_algorithms,
                audience=self._audience,
                issuer=self._issuer,
                options=decode_options,
            )
        except InvalidTokenError as exc:
            raise UnauthorizedError(
                message="Invalid or expired authentication token.",
            ) from exc

        if not isinstance(payload, dict):
            raise UnauthorizedError(message="Invalid authentication token payload.")

        raw_sub = payload.get("sub")
        try:
            user_id = UUID(str(raw_sub))
        except (TypeError, ValueError) as exc:
            raise UnauthorizedError(
                message="Authentication token is missing a valid subject identifier.",
            ) from exc

        role = payload.get("role") if isinstance(payload.get("role"), str) else None
        session_id = (
            payload.get("session_id")
            if isinstance(payload.get("session_id"), str)
            else None
        )

        return VerifiedJWTClaims(
            user_id=user_id,
            email=_extract_email(payload),
            full_name=_extract_full_name(payload),
            role=role,
            session_id=session_id,
        )


_cached_verifier: SupabaseJWTVerifier | None = None
_cached_verifier_signature: tuple[object, ...] | None = None


def get_jwt_verifier(custom_settings: Settings | None = None) -> SupabaseJWTVerifier:
    """Return a cached SupabaseJWTVerifier matching active application settings."""
    global _cached_verifier, _cached_verifier_signature

    active_settings = custom_settings or settings
    secret_val = (
        active_settings.supabase_jwt_secret.get_secret_value()
        if active_settings.supabase_jwt_secret
        else None
    )
    signature = (
        active_settings.supabase_url,
        active_settings.supabase_jwt_audience,
        bool(secret_val),
        hash(secret_val) if secret_val is not None else None,
        active_settings.supabase_jwks_ttl_seconds,
        active_settings.supabase_jwks_timeout_seconds,
    )
    if _cached_verifier is None or _cached_verifier_signature != signature:
        _cached_verifier = SupabaseJWTVerifier(
            supabase_url=active_settings.supabase_url,
            audience=active_settings.supabase_jwt_audience,
            jwt_secret=secret_val,
            jwks_ttl_seconds=active_settings.supabase_jwks_ttl_seconds,
            jwks_timeout_seconds=active_settings.supabase_jwks_timeout_seconds,
        )
        _cached_verifier_signature = signature
    return _cached_verifier


def clear_cached_jwt_verifiers() -> None:
    """Clear the cached SupabaseJWTVerifier instance (used by tests)."""
    global _cached_verifier, _cached_verifier_signature
    _cached_verifier = None
    _cached_verifier_signature = None
