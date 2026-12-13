"""Shared sliding-window rate limiter backed by PostgreSQL with in-memory fallback."""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections import deque
from typing import Literal

import asyncpg

from app.core.exceptions import RateLimitExceededError, ServiceUnavailableError
from app.db.context import tenant_transaction
from app.db.pool import is_db_pool_ready

logger = logging.getLogger(__name__)

RateLimitScope = Literal["document_upload", "public_review"]


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window rate limiter with shared PostgreSQL enforcement.

    Uses PostgreSQL's ``public.consume_rate_limit`` SECURITY DEFINER RPC whenever an
    ``asyncpg`` pool is active so multiple worker processes share rate-limit state.
    When shared DB verification errors while a pool is configured, it fails closed
    by default instead of allowing unthrottled cross-worker bypasses.
    """

    def __init__(
        self,
        *,
        scope: RateLimitScope,
        max_requests: int,
        window_seconds: int,
        exceeded_message: str,
        use_shared_store: bool = True,
        fail_closed_on_store_error: bool = True,
    ) -> None:
        self._scope: RateLimitScope = scope
        self._max_requests = max(1, max_requests)
        self._window_seconds = max(1, window_seconds)
        self._exceeded_message = exceeded_message
        self._use_shared_store = use_shared_store
        self._fail_closed_on_store_error = fail_closed_on_store_error
        self._buckets: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def normalize_key(actor_key: str) -> str:
        return (actor_key or "unknown").strip()[:128] or "unknown"

    @staticmethod
    def hash_bucket_key(scope: RateLimitScope, actor_key: str) -> str:
        normalized = SlidingWindowRateLimiter.normalize_key(actor_key)
        return hashlib.sha256(f"{scope}:{normalized}".encode("utf-8")).hexdigest()

    def check_local(self, actor_key: str) -> None:
        """Enforce process-local sliding window limits synchronously."""
        normalized_key = self.normalize_key(actor_key)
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
                raise RateLimitExceededError(message=self._exceeded_message)

            timestamps.append(now)

            if len(self._buckets) > 4096:
                stale_keys = [
                    key for key, q in self._buckets.items() if not q or q[-1] <= cutoff
                ]
                for key in stale_keys:
                    self._buckets.pop(key, None)

    def reset(self) -> None:
        """Clear process-local buckets cleanly (primarily for unit tests)."""
        with self._lock:
            self._buckets.clear()

    async def check_and_record_async(self, actor_key: str) -> None:
        """Enforce shared PostgreSQL rate limits when pooled, failing closed on errors."""
        if not self._use_shared_store or not is_db_pool_ready():
            self.check_local(actor_key)
            return

        bucket_hash = self.hash_bucket_key(self._scope, actor_key)
        try:
            async with tenant_transaction(allow_anonymous_empty=True) as conn:
                allowed = await conn.fetchval(
                    "SELECT public.consume_rate_limit($1, $2, $3, $4)",
                    self._scope,
                    bucket_hash,
                    self._max_requests,
                    self._window_seconds,
                )
        except (asyncpg.PostgresError, OSError, TimeoutError, ServiceUnavailableError) as exc:
            logger.warning(
                "Distributed rate limit check failed: scope=%s error_type=%s",
                self._scope,
                type(exc).__name__,
            )
            self.check_local(actor_key)
            if self._fail_closed_on_store_error:
                raise ServiceUnavailableError(
                    message="Rate limit verification is temporarily unavailable. Please try again shortly."
                ) from exc
            return

        if not bool(allowed):
            raise RateLimitExceededError(message=self._exceeded_message)
