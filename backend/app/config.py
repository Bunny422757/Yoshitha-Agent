from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, RedisDsn, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="YA_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    database_url: SecretStr
    redis_url: RedisDsn = Field(repr=False)
    migration_database_url: SecretStr | None = None
    environment: Literal["local", "test", "production"] = "local"
    allowed_origins: list[str] = ["http://127.0.0.1:5173"]
    trusted_hosts: list[str] = ["127.0.0.1", "localhost", "backend"]
    secure_cookie: bool = True
    session_seconds: int = Field(default=28800, ge=300, le=86400)
    login_attempts: int = Field(default=10, ge=2, le=100)
    login_window_seconds: int = Field(default=60, ge=10, le=900)
    redis_namespace: str = Field(default="yoshitha", pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    log_level: Literal["INFO", "WARNING", "ERROR"] = "INFO"
    stt_provider: Literal["mock"] = "mock"
    tts_provider: Literal["mock"] = "mock"
    llm_provider: Literal["mock"] = "mock"
    llm_model: str = Field(default="mock-multilingual", min_length=1, max_length=100)
    telephony_provider: Literal["mock"] = "mock"
    live_calling_enabled: bool = False
    lead_webhook_key: SecretStr | None = None
    lead_webhook_workspace: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")

    @field_validator("database_url", "migration_database_url")
    @classmethod
    def postgres_only(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        try:
            url = make_url(value.get_secret_value())
        except (ValueError, TypeError, ArgumentError):
            raise ValueError("Invalid PostgreSQL DSN") from None
        if url.drivername != "postgresql+psycopg" or not url.host or not url.database:
            raise ValueError("Use a postgresql+psycopg DSN with a host and database")
        if url.password and url.password.startswith("REPLACE_"):
            raise ValueError("Replace the database password placeholder")
        return value

    @field_validator("redis_url")
    @classmethod
    def redis_secret(cls, value: RedisDsn) -> RedisDsn:
        if value.password and value.password.startswith("REPLACE_"):
            raise ValueError("Replace the Redis password placeholder")
        return value

    @model_validator(mode="after")
    def validate_security(self) -> "Settings":
        if bool(self.lead_webhook_key) != bool(self.lead_webhook_workspace):
            raise ValueError("Configure both the lead intake key and workspace")
        if self.lead_webhook_key:
            key = self.lead_webhook_key.get_secret_value()
            if len(key) < 32 or len(key) > 128 or not key.isascii() or not key.isalnum():
                raise ValueError("Lead intake key must be a strong alphanumeric secret")
        if self.live_calling_enabled:
            raise ValueError("Live calling is unavailable in this release")
        if not self.trusted_hosts or any("*" in host or not host for host in self.trusted_hosts):
            raise ValueError("Configure explicit trusted hosts")
        for origin in self.allowed_origins:
            parts = urlsplit(origin)
            if (
                parts.scheme not in {"http", "https"} or not parts.hostname
                or parts.username is not None or parts.path or parts.query or parts.fragment
                or "*" in origin or origin != f"{parts.scheme}://{parts.netloc}"
            ):
                raise ValueError("Origins must be exact HTTP(S) origins")
            if self.environment == "production" and parts.scheme != "https":
                raise ValueError("Production origins require HTTPS")
            if not self.secure_cookie and parts.hostname not in {"localhost", "127.0.0.1", "::1"}:
                raise ValueError("Insecure cookies are restricted to loopback origins")
        if not self.allowed_origins or (self.environment == "production" and not self.secure_cookie):
            raise ValueError("An explicit browser origin and production cookie security are required")
        return self
