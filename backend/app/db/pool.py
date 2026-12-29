"""Asyncpg connection pool lifecycle and safe accessor utilities."""

import inspect
import logging
from typing import Any

import asyncpg

from app.core.config import Settings, settings
from app.core.exceptions import ServiceUnavailableError

logger = logging.getLogger(__name__)

_db_pool: asyncpg.Pool | None = None
_pool_epoch: int = 0


def get_pool_epoch() -> int:
    """Return a monotonically increasing counter bumped whenever the DB pool resets."""
    return _pool_epoch


async def init_db_pool(app_settings: Settings | None = None) -> asyncpg.Pool | None:
    """Initialize the shared asyncpg connection pool if DATABASE_URL is configured."""
    global _db_pool

    resolved_settings = app_settings or settings
    if resolved_settings.database_url is None:
        logger.info("DATABASE_URL is not configured; skipping database pool initialization.")
        _db_pool = None
        return None

    dsn_value = resolved_settings.database_url.get_secret_value().strip()
    if not dsn_value:
        logger.info("DATABASE_URL is blank; skipping database pool initialization.")
        _db_pool = None
        return None

    if _db_pool is not None:
        return _db_pool

    pool_kwargs: dict[str, Any] = {
        "dsn": dsn_value,
        "min_size": resolved_settings.db_pool_min_size,
        "max_size": resolved_settings.db_pool_max_size,
        "command_timeout": resolved_settings.db_command_timeout,
        "timeout": 15.0,
        "max_inactive_connection_lifetime": 180.0,
    }

    statement_cache_size = resolved_settings.resolve_db_statement_cache_size()
    if statement_cache_size is not None:
        pool_kwargs["statement_cache_size"] = statement_cache_size

    try:
        pool = await asyncpg.create_pool(**pool_kwargs)
    except Exception as exc:
        _db_pool = None
        logger.error(
            "Database connection pool initialization failed: error_type=%s",
            type(exc).__name__,
        )
        raise ServiceUnavailableError(
            message="Database connection pool initialization failed.",
        ) from exc

    _db_pool = pool
    logger.info(
        "Database connection pool initialized: min_size=%d max_size=%d command_timeout=%ss statement_cache_size=%s",
        resolved_settings.db_pool_min_size,
        resolved_settings.db_pool_max_size,
        resolved_settings.db_command_timeout,
        statement_cache_size if statement_cache_size is not None else "default",
    )
    return pool


def get_db_pool() -> asyncpg.Pool:
    """Return the active asyncpg pool or raise ServiceUnavailableError if unavailable."""
    if _db_pool is None:
        raise ServiceUnavailableError(
            message="Database connection pool is unavailable.",
        )
    return _db_pool


def is_db_pool_ready() -> bool:
    """Return whether an asyncpg connection pool is currently initialized."""
    return _db_pool is not None


async def close_db_pool() -> None:
    """Close the active asyncpg pool safely and idempotently during shutdown."""
    global _db_pool, _pool_epoch

    pool = _db_pool
    _db_pool = None
    _pool_epoch += 1
    if pool is None:
        return

    try:
        close_fn = getattr(pool, "close", None)
        if close_fn is None:
            return
        result = close_fn()
        if inspect.isawaitable(result):
            await result
    except Exception as exc:
        logger.warning(
            "Failed to close database connection pool cleanly: error_type=%s",
            type(exc).__name__,
        )


def reset_db_pool_state() -> None:
    """Clear the pool reference synchronously (intended for unit test isolation)."""
    global _db_pool, _pool_epoch
    _db_pool = None
    _pool_epoch += 1
