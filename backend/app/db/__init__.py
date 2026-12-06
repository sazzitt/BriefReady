"""Database infrastructure package."""

from app.db.context import (
    APP_ROLE,
    apply_tenant_context,
    generate_claim_token,
    hash_claim_token,
    normalize_actor_user_id,
    normalize_claim_token_hash,
    tenant_transaction,
    validate_claim_token_hash,
    verify_claim_token,
)
from app.db.pool import (
    close_db_pool,
    get_db_pool,
    init_db_pool,
    is_db_pool_ready,
    reset_db_pool_state,
)

__all__ = [
    "APP_ROLE",
    "apply_tenant_context",
    "close_db_pool",
    "generate_claim_token",
    "get_db_pool",
    "hash_claim_token",
    "init_db_pool",
    "is_db_pool_ready",
    "normalize_actor_user_id",
    "normalize_claim_token_hash",
    "reset_db_pool_state",
    "tenant_transaction",
    "validate_claim_token_hash",
    "verify_claim_token",
]
