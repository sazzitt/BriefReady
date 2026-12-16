"""Application configuration loaded from environment variables."""

import json
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEFAULT_DEV_CORS_ORIGINS: list[str] = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]


def _normalize_blank_secret(value: object) -> object:
    """Treat empty or whitespace-only SecretStr/string values as None."""
    if value is None:
        return None
    if isinstance(value, SecretStr):
        return value if value.get_secret_value().strip() else None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None
    return value


class Settings(BaseSettings):
    """Application settings for BriefReady backend."""

    app_name: str = "BriefReady API"
    app_version: str = "0.1.0"
    environment: str = "development"
    debug: bool = True
    host: str = "127.0.0.1"
    port: int = 8000

    # CORS configuration (comma-separated string or JSON array in env)
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: list(DEFAULT_DEV_CORS_ORIGINS),
        description="Allowed frontend origins for CORS requests.",
    )
    cors_allowed_methods: list[str] = Field(
        default_factory=lambda: ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        description="HTTP methods permitted for CORS requests.",
    )
    cors_allowed_headers: list[str] = Field(
        default_factory=lambda: [
            "Content-Type",
            "Accept",
            "Authorization",
            "X-Claim-Token",
            "X-Share-Token",
        ],
        description="HTTP request headers permitted for CORS requests.",
    )
    cors_allow_credentials: bool = Field(
        default=False,
        description="Whether cookies/authorization credentials are allowed in CORS requests.",
    )

    # AI provider orchestration (Gemini / NVIDIA NIM / Groq with automatic fallback)
    ai_primary_provider: Literal["gemini", "groq", "nvidia"] = Field(
        default="gemini",
        description="Primary AI provider when configured ('gemini', 'nvidia', or 'groq').",
    )
    ai_fallback_enabled: bool = Field(
        default=True,
        description="Automatically fall back to the secondary AI provider on rate limits, timeouts, or 503 unavailability.",
    )

    # Google Gemini AI provider configuration (primary)
    gemini_api_key: SecretStr | None = Field(
        default=None,
        description="Google Gemini API key secret for primary generateContent structured JSON analysis.",
    )
    gemini_model: str = Field(
        default="gemini-3.8-flash",
        min_length=1,
        description="Verified active Google Gemini model identifier for primary analysis and generation.",
    )
    gemini_timeout_seconds: float = Field(
        default=30.0,
        gt=0.0,
        le=300.0,
        description="HTTP timeout in seconds for Google Gemini generateContent requests.",
    )
    gemini_max_output_tokens: int = Field(
        default=8192,
        ge=1024,
        le=65536,
        description="Maximum output tokens requested per Gemini structured JSON completion.",
    )
    gemini_retry_attempts: int = Field(
        default=3,
        ge=1,
        le=5,
        description="Total attempts for transient Gemini 429 rate-limit, 5xx, or MAX_TOKENS errors.",
    )

    # Groq AI provider configuration (fallback or standalone)
    groq_api_key: SecretStr | None = Field(
        default=None,
        description="Groq API key secret. Leave unset to keep AI analysis disabled (returns HTTP 503).",
    )
    groq_model: str = Field(
        default="openai/gpt-oss-120b",
        min_length=1,
        description="Groq chat completion model identifier.",
    )
    groq_timeout_seconds: float = Field(
        default=30.0,
        gt=0.0,
        le=300.0,
        description="Timeout in seconds for Groq API requests.",
    )
    groq_max_completion_tokens: int = Field(
        default=8192,
        ge=1024,
        le=32768,
        description="Maximum completion tokens (including reasoning) requested per Groq JSON call.",
    )
    groq_reasoning_effort: Literal["low", "medium", "high"] = Field(
        default="low",
        description="Reasoning effort for Groq reasoning models (e.g. openai/gpt-oss-*) to prevent token exhaustion.",
    )
    groq_retry_attempts: int = Field(
        default=3,
        ge=1,
        le=4,
        description="Total completion attempts for transient Groq connection/429/5xx/JSON truncation errors.",
    )

    # NVIDIA NIM AI provider configuration (OpenAI-compatible /chat/completions)
    nvidia_api_key: SecretStr | None = Field(
        default=None,
        description="NVIDIA NIM API bearer key secret (keep in backend/.env or server env only).",
    )
    nvidia_model_id: str | None = Field(
        default=None,
        description="Exact NVIDIA NIM model identifier read from NVIDIA_MODEL_ID (never hardcoded).",
    )
    nvidia_base_url: str = Field(
        default="https://integrate.api.nvidia.com/v1",
        min_length=1,
        description="NVIDIA NIM OpenAI-compatible API base URL.",
    )
    nvidia_timeout_seconds: float = Field(
        default=55.0,
        gt=0.0,
        le=300.0,
        description="Timeout in seconds for NVIDIA NIM chat completion requests.",
    )
    nvidia_max_tokens: int = Field(
        default=8192,
        ge=1024,
        le=32768,
        description="Maximum output tokens requested per NVIDIA NIM completion.",
    )
    nvidia_retry_attempts: int = Field(
        default=3,
        ge=1,
        le=5,
        description="Total completion attempts for transient NVIDIA NIM 429/timeout/5xx/format errors.",
    )

    # Client document upload, extraction, and private storage limits
    document_max_file_size_bytes: int = Field(
        default=10_485_760,
        ge=1024,
        le=26_214_400,
        description="Maximum permitted uploaded document size in bytes (10 MB default, 25 MB DB cap).",
    )
    document_max_extracted_chars: int = Field(
        default=100_000,
        ge=1000,
        le=500_000,
        description="Maximum number of extracted characters retained per uploaded document.",
    )
    document_max_ai_context_chars: int = Field(
        default=40_000,
        ge=2000,
        le=200_000,
        description="Maximum combined extracted document text budget included in AI analysis prompts.",
    )
    document_max_pages: int = Field(
        default=200,
        ge=1,
        le=2000,
        description="Maximum number of PDF pages parsed for a single uploaded document.",
    )
    document_max_per_project: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum number of uploaded documents allowed per project.",
    )
    document_upload_rate_limit_count: int = Field(
        default=20,
        ge=1,
        le=1000,
        description="Maximum document upload or reprocess attempts per actor per window.",
    )
    document_upload_rate_limit_window_seconds: int = Field(
        default=60,
        ge=1,
        le=3600,
        description="Sliding window duration in seconds for document upload rate limiting.",
    )
    document_storage_dir: str | None = Field(
        default=None,
        description="Private filesystem root for uploaded client documents (never served publicly).",
    )
    document_storage_bucket: str = Field(
        default="briefready-documents",
        min_length=2,
        max_length=63,
        description="Private Supabase Storage bucket name for persistent client documents.",
    )
    document_storage_timeout_seconds: float = Field(
        default=20.0,
        gt=0.0,
        le=120.0,
        description="HTTP timeout in seconds for private remote object storage requests.",
    )

    # Shareable client review & approval configuration
    share_link_default_ttl_days: int = Field(
        default=14,
        ge=1,
        le=90,
        description="Default expiration window in days for newly created client share links.",
    )
    share_link_max_ttl_days: int = Field(
        default=90,
        ge=1,
        le=365,
        description="Maximum allowed expiration window in days for client share links.",
    )
    share_link_max_per_project: int = Field(
        default=20,
        ge=1,
        le=100,
        description="Maximum number of share links per project.",
    )
    public_review_rate_limit_count: int = Field(
        default=60,
        ge=1,
        le=2000,
        description="Maximum public shared-review requests per client IP/token window.",
    )
    public_review_rate_limit_window_seconds: int = Field(
        default=60,
        ge=1,
        le=3600,
        description="Sliding window duration in seconds for public client review rate limiting.",
    )

    # Supabase PostgreSQL / asyncpg connection pool configuration
    database_url: SecretStr | None = Field(
        default=None,
        description="PostgreSQL DSN secret for Supabase connection pool initialization.",
    )
    db_pool_min_size: int = Field(
        default=1,
        ge=1,
        le=50,
        description="Minimum number of connections maintained by the asyncpg pool.",
    )
    db_pool_max_size: int = Field(
        default=10,
        ge=1,
        le=100,
        description="Maximum number of connections allowed in the asyncpg pool.",
    )
    db_command_timeout: float = Field(
        default=30.0,
        gt=0.0,
        le=300.0,
        description="Command execution timeout in seconds for asyncpg queries.",
    )
    db_connection_mode: Literal[
        "auto",
        "direct",
        "session_pooler",
        "transaction_pooler",
    ] = Field(
        default="auto",
        description="Connection mode; 'transaction_pooler' or port 6543 in 'auto' disables statement caching.",
    )
    db_statement_cache_size: int | None = Field(
        default=None,
        ge=0,
        le=1024,
        description="Optional explicit asyncpg statement_cache_size override.",
    )

    # Supabase Auth JWT verification configuration (JWKS preferred; optional HS256 fallback)
    supabase_url: str | None = Field(
        default=None,
        description="Supabase project base URL (https://<ref>.supabase.co) used for JWKS discovery and issuer checks.",
    )
    supabase_jwt_audience: str = Field(
        default="authenticated",
        min_length=1,
        description="Expected JWT audience claim ('aud') for authenticated Supabase users.",
    )
    supabase_jwks_ttl_seconds: float = Field(
        default=3600.0,
        gt=0.0,
        le=86400.0,
        description="Cache TTL in seconds for fetched Supabase JWKS public keys.",
    )
    supabase_jwks_timeout_seconds: float = Field(
        default=10.0,
        gt=0.0,
        le=60.0,
        description="HTTP timeout in seconds when fetching Supabase JWKS keys.",
    )
    supabase_jwt_secret: SecretStr | None = Field(
        default=None,
        description="Optional legacy HS256 JWT secret. JWKS asymmetric verification is preferred.",
    )
    supabase_service_role_key: SecretStr | None = Field(
        default=None,
        description="Backend-only Supabase service-role key for private Supabase Storage access.",
    )
    supabase_anon_key: SecretStr | None = Field(
        default=None,
        description="Optional Supabase anon/publishable key used server-side for password-grant authentication.",
    )
    judge_demo_email: str | None = Field(
        default=None,
        description="Email address of the dedicated isolated hackathon judge demo Supabase account.",
    )
    judge_demo_password: SecretStr | None = Field(
        default=None,
        description="Password secret for the dedicated hackathon judge demo Supabase account (never exposed to frontend).",
    )
    judge_demo_rate_limit_count: int = Field(
        default=20,
        ge=1,
        le=500,
        description="Maximum judge demo authentication requests per client IP per window.",
    )
    judge_demo_rate_limit_window_seconds: int = Field(
        default=60,
        ge=1,
        le=3600,
        description="Sliding window duration in seconds for judge demo authentication rate limiting.",
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator(
        "gemini_api_key",
        "groq_api_key",
        "nvidia_api_key",
        "nvidia_model_id",
        "supabase_jwt_secret",
        "supabase_service_role_key",
        "supabase_anon_key",
        "judge_demo_email",
        "judge_demo_password",
        mode="before",
    )
    @classmethod
    def normalize_blank_secrets(cls, value: object) -> object:
        """Treat empty or whitespace-only secret values as None."""
        return _normalize_blank_secret(value)

    @field_validator("document_storage_bucket", mode="before")
    @classmethod
    def validate_storage_bucket(cls, value: object) -> str:
        """Validate private Supabase Storage bucket identifier format."""
        if not isinstance(value, str):
            raise ValueError("DOCUMENT_STORAGE_BUCKET must be a non-empty string.")
        stripped = value.strip()
        if not stripped or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,61}[a-z0-9]", stripped):
            raise ValueError(
                "DOCUMENT_STORAGE_BUCKET must match lowercase alphanumeric, '.', '_', or '-' naming."
            )
        return stripped

    @field_validator("supabase_url", mode="before")
    @classmethod
    def validate_supabase_url(cls, value: object) -> str | None:
        """Normalize blank SUPABASE_URL to None and validate base HTTP(S) URL."""
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("SUPABASE_URL must be a URL string.")
        stripped = value.strip().rstrip("/")
        if not stripped:
            return None
        parsed = urlsplit(stripped)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("SUPABASE_URL must be an http:// or https:// URL with a host.")
        return stripped

    @field_validator("database_url", mode="before")
    @classmethod
    def validate_database_url(cls, value: object) -> object:
        """Normalize blank DATABASE_URL to None and validate PostgreSQL DSN scheme safely."""
        normalized = _normalize_blank_secret(value)
        if normalized is None:
            return None

        raw_dsn = (
            normalized.get_secret_value()
            if isinstance(normalized, SecretStr)
            else str(normalized)
        )
        try:
            parsed = urlsplit(raw_dsn)
        except ValueError as exc:
            raise ValueError("DATABASE_URL is not a valid PostgreSQL connection URI.") from exc

        if parsed.scheme not in {"postgresql", "postgres"} or not parsed.hostname:
            raise ValueError("DATABASE_URL must use a postgresql:// or postgres:// URI with a host.")

        return normalized

    @field_validator("groq_model", mode="before")
    @classmethod
    def strip_groq_model(cls, value: object) -> object:
        """Trim whitespace from GROQ_MODEL."""
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("nvidia_base_url", mode="before")
    @classmethod
    def validate_nvidia_base_url(cls, value: object) -> str:
        """Validate NVIDIA NIM OpenAI-compatible base URL."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return "https://integrate.api.nvidia.com/v1"
        if not isinstance(value, str):
            raise ValueError("NVIDIA_BASE_URL must be a URL string.")
        stripped = value.strip().rstrip("/")
        parsed = urlsplit(stripped)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("NVIDIA_BASE_URL must be an http:// or https:// URL with a host.")
        return stripped

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        """Parse comma-separated or JSON-array origin strings into a clean list."""
        if value is None:
            return []
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                parsed = json.loads(raw)
                if not isinstance(parsed, list):
                    raise ValueError("CORS_ALLOWED_ORIGINS JSON value must be a list of strings.")
                items = parsed
            else:
                items = raw.split(",")
            return [str(item).strip().rstrip("/") for item in items if str(item).strip()]
        if isinstance(value, list):
            return [str(item).strip().rstrip("/") for item in value if str(item).strip()]
        raise ValueError("CORS_ALLOWED_ORIGINS must be a comma-separated string or list of origin URLs.")

    @model_validator(mode="after")
    def validate_settings_consistency(self) -> "Settings":
        """Enforce CORS security and database pool bounds."""
        is_production = self.environment.strip().lower() == "production"

        if is_production and "cors_allowed_origins" not in self.model_fields_set:
            self.cors_allowed_origins = []

        if is_production and "*" in self.cors_allowed_origins:
            raise ValueError("Wildcard '*' is not permitted in cors_allowed_origins in production.")

        if self.cors_allow_credentials and "*" in self.cors_allowed_origins:
            raise ValueError("Wildcard '*' cannot be combined with cors_allow_credentials=True.")

        if self.db_pool_min_size > self.db_pool_max_size:
            raise ValueError("db_pool_min_size cannot exceed db_pool_max_size.")

        return self

    def resolve_db_statement_cache_size(self) -> int | None:
        """Determine asyncpg statement_cache_size from explicit override or connection mode."""
        if self.db_statement_cache_size is not None:
            return self.db_statement_cache_size

        if self.db_connection_mode == "transaction_pooler":
            return 0

        if self.db_connection_mode == "auto" and self.database_url is not None:
            try:
                parsed = urlsplit(self.database_url.get_secret_value())
                if parsed.port == 6543:
                    return 0
            except ValueError:
                return None

        return None

    def resolve_supabase_issuer(self) -> str | None:
        """Return expected Supabase Auth JWT issuer URL if SUPABASE_URL is configured."""
        if not self.supabase_url:
            return None
        return f"{self.supabase_url}/auth/v1"

    def resolve_supabase_jwks_url(self) -> str | None:
        """Return Supabase Auth JWKS discovery endpoint URL if SUPABASE_URL is configured."""
        issuer = self.resolve_supabase_issuer()
        if not issuer:
            return None
        return f"{issuer}/.well-known/jwks.json"


settings = Settings()
