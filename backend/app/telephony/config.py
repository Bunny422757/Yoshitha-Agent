from decimal import Decimal
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class TelephonySettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="YA_PHONE_", env_file=(".env", "../.voice.env", ".voice.env"),
                                      extra="ignore", hide_input_in_errors=True)
    provider: Literal["mock", "plivo"] = "mock"
    live_enabled: bool = False
    disabled: bool = False
    plivo_auth_id: SecretStr | None = None
    plivo_auth_token: SecretStr | None = None
    caller_id: str = ""
    webhook_base: str = ""
    media_url: str = ""
    call_seconds: int = Field(default=180, ge=5, le=1200)
    queue_seconds: int = Field(default=120, ge=5, le=900)
    org_active: int = Field(default=10, ge=1, le=100)
    global_active: int = Field(default=50, ge=1, le=300)
    org_attempts_hour: int = Field(default=300, ge=1, le=3000)
    provider_attempts_hour: int = Field(default=600, ge=1, le=10000)
    provider_attempts_second: int = Field(default=10, ge=1, le=100)
    worker_slots: int = Field(default=6, ge=1, le=30)
    permitted_start: int = Field(default=0, ge=0, le=23)
    permitted_end: int = Field(default=24, ge=1, le=24)
    daily_budget_inr: Decimal = Field(default=Decimal("500"), ge=0, le=100000)
    voice_reserve_inr: Decimal = Field(default=Decimal("0.50"), ge=0, le=100)
    pulse_seconds: int = Field(default=60, ge=1, le=120)
    phone_inr_per_minute: Decimal = Field(default=Decimal("0.60"), ge=0, le=100)
    media_inr_per_minute: Decimal = Field(default=Decimal("0.10"), ge=0, le=100)
    infrastructure_inr_per_minute: Decimal = Field(default=Decimal("0.15"), ge=0, le=100)
    connection_fee_inr: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    retain_transcripts: bool = False

    @model_validator(mode="after")
    def validate_mode(self):
        if self.permitted_start >= self.permitted_end:
            raise ValueError("Configure an increasing permitted-hours window")
        if self.live_enabled or self.provider != "mock":
            raise ValueError("Phase 4 serves simulated calls only")
        return self
