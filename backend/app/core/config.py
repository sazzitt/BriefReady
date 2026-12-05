"""Application configuration loaded from environment variables."""

import json
from typing import Annotated

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEFAULT_DEV_CORS_ORIGINS: list[str] = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]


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
        default_factory=lambda: ["GET", "POST", "OPTIONS"],
        description="HTTP methods permitted for CORS requests.",
    )
    cors_allowed_headers: list[str] = Field(
        default_factory=lambda: ["Content-Type", "Accept"],
        description="HTTP request headers permitted for CORS requests.",
    )
    cors_allow_credentials: bool = Field(
        default=False,
        description="Whether cookies/authorization credentials are allowed in CORS requests.",
    )

    # Groq AI provider configuration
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

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("groq_api_key", mode="before")
    @classmethod
    def normalize_blank_groq_api_key(cls, value: object) -> object:
        """Treat empty or whitespace-only GROQ_API_KEY values as None."""
        if value is None:
            return None
        if isinstance(value, SecretStr):
            return value if value.get_secret_value().strip() else None
        if isinstance(value, str):
            stripped = value.strip()
            return stripped if stripped else None
        return value

    @field_validator("groq_model", mode="before")
    @classmethod
    def strip_groq_model(cls, value: object) -> object:
        """Trim whitespace from GROQ_MODEL."""
        if isinstance(value, str):
            return value.strip()
        return value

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
    def validate_cors_security(self) -> "Settings":
        """Enforce strict CORS origin and credential rules, especially in production."""
        is_production = self.environment.strip().lower() == "production"

        if is_production and "cors_allowed_origins" not in self.model_fields_set:
            self.cors_allowed_origins = []

        if is_production and "*" in self.cors_allowed_origins:
            raise ValueError("Wildcard '*' is not permitted in cors_allowed_origins in production.")

        if self.cors_allow_credentials and "*" in self.cors_allowed_origins:
            raise ValueError("Wildcard '*' cannot be combined with cors_allow_credentials=True.")

        return self


settings = Settings()
