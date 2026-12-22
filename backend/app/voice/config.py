import re
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.providers import Language

LlmProvider = Literal["mock", "sarvam", "coforge"]
SARVAM_CHAT_MODELS = {"sarvam-105b-conversations", "sarvam-105b", "gemma4", "qwen38-27b"}
LIVE_VOICES = {
    "Telugu conversation": "pooja_te_conversation",
    "Telugu warm": "kavitha_te_conversation",
    "Hindi customer care": "aparna_hi_customer",
    "Indian English customer care": "simran_en_customer",
    "Hindi and English customer care": "simran_enhi_customer",
}


def configured_key(key: SecretStr | None) -> bool:
    if key is None:
        return False
    value = key.get_secret_value()
    return bool(value.strip()) and not value.startswith("REPLACE_")


class VoiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="YA_VOICE_", env_file=(".env", "../.voice.env", ".voice.env"), extra="ignore",
                                     hide_input_in_errors=True, validate_by_name=True)
    mode: Literal["mock", "live"] = "mock"
    stt_key: SecretStr | None = None
    tts_key: SecretStr | None = None
    llm_key: SecretStr | None = None
    sarvam_key: SecretStr | None = None
    sarvam_ca_file: Path | None = None
    pilot_workspace: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    pilot_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{2,39}$")
    pilot_budget_inr: Decimal | None = Field(default=None, gt=0, le=100, decimal_places=6)
    infra_inr_per_minute: Decimal | None = Field(default=None, ge=0, le=100)
    stt_model: Literal["saaras:v4"] = "saaras:v4"
    tts_model: Literal["bulbul:v4-flash"] = "bulbul:v4-flash"
    llm_model: str = Field(default="sarvam-105b-conversations", min_length=1, max_length=100)
    llm_provider: LlmProvider | None = Field(default="mock", validation_alias="LLM_PROVIDER")
    coforge_enabled: bool = Field(default=False, validation_alias="COFORGE_ENABLED")
    coforge_url: str | None = Field(default=None, validation_alias="COFORGE_API_URL", repr=False)
    coforge_key: SecretStr | None = Field(default=None, validation_alias="COFORGE_API_KEY")
    coforge_model: str | None = Field(default=None, validation_alias="COFORGE_MODEL", max_length=160)
    coforge_timeout_seconds: float = Field(default=15, validation_alias="COFORGE_TIMEOUT_SECONDS", ge=0.1, le=30)
    coforge_text_pointer: str | None = Field(default=None, validation_alias="COFORGE_RESPONSE_TEXT_POINTER")
    coforge_input_tokens_pointer: str | None = Field(default=None, validation_alias="COFORGE_INPUT_TOKENS_POINTER")
    coforge_output_tokens_pointer: str | None = Field(default=None, validation_alias="COFORGE_OUTPUT_TOKENS_POINTER")
    coforge_message_mode: Literal["user_only", "chat"] = Field(default="user_only", validation_alias="COFORGE_MESSAGE_MODE")
    coforge_temperature: float | None = Field(default=None, validation_alias="COFORGE_TEMPERATURE", ge=0, le=2)
    coforge_top_p: float | None = Field(default=None, validation_alias="COFORGE_TOP_P", gt=0, le=1)
    coforge_token_limit_field: Literal["max_tokens", "max_completion_tokens"] = Field(
        default="max_tokens", validation_alias="COFORGE_TOKEN_LIMIT_FIELD",
    )
    coforge_max_tokens: int = Field(default=128, validation_alias="COFORGE_MAX_TOKENS", ge=1, le=1000)
    languages: tuple[Language, ...] = ("te-IN", "hi-IN", "en-IN")
    voices: dict[str, str] = {"Standard": "shubh_enhi_ads", "Warm": "simran_en_customer"}
    pronunciation_dictionary: str | None = Field(default=None, pattern=r"^p_[A-Za-z0-9_-]{1,80}$")
    cache_standard_greetings: bool = False
    pace: float = Field(default=0.98, ge=0.5, le=2)
    input_rate: Literal[8000, 16000] = 16000
    output_rate: Literal[8000, 16000, 22050, 24000] = 24000
    duration_seconds: int = Field(default=600, ge=5, le=1200)
    idle_seconds: int = Field(default=60, ge=3, le=300)
    provider_timeout_seconds: float = Field(default=8, ge=0.1, le=30)
    retries: int = Field(default=1, ge=0, le=2)
    turns: int = Field(default=35, ge=1, le=60)
    starts_per_minute: int = Field(default=5, ge=1, le=30)
    concurrent_user: int = Field(default=1, ge=1, le=5)
    concurrent_org: int = Field(default=8, ge=1, le=40)
    stt_inr_per_minute: Decimal | None = Field(default=None, ge=0)
    tts_inr_per_thousand: Decimal | None = Field(default=None, ge=0)
    llm_input_inr_per_million: Decimal | None = Field(default=None, ge=0)
    llm_output_inr_per_million: Decimal | None = Field(default=None, ge=0)
    session_budget_inr: Decimal = Field(default=Decimal("5"), gt=0, le=100, decimal_places=6)

    @field_validator("sarvam_key", "stt_key", "tts_key", "llm_key")
    @classmethod
    def valid_sarvam_key(cls, value):
        if value is not None and any(not 33 <= ord(char) <= 126 for char in value.get_secret_value()):
            raise ValueError("Sarvam keys must be printable without whitespace")
        return value

    def key_for(self, service):
        dedicated = getattr(self, f"{service}_key")
        key = dedicated if configured_key(dedicated) else self.sarvam_key
        return key.get_secret_value() if configured_key(key) else None

    def validate_pilot(self, environment):
        if self.coforge_enabled or self.selected_llm == "coforge":
            raise ValueError("Coforge is disabled in this application release")
        if self.mode != "live":
            return
        if (environment not in {"local", "test"} or not self.pilot_workspace or not self.pilot_id
                or self.pilot_budget_inr is None or self.pilot_budget_inr < self.session_budget_inr):
            raise ValueError("Live speech requires a local workspace, authorized pilot ID and pilot budget")

    @field_validator("coforge_url", "coforge_key", "coforge_model", "coforge_text_pointer",
                     "coforge_input_tokens_pointer", "coforge_output_tokens_pointer", mode="before")
    @classmethod
    def empty_placeholder(cls, value):
        return None if value == "" else value

    @field_validator("coforge_url")
    @classmethod
    def validate_coforge_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            parts = urlsplit(value)
            port = parts.port
        except ValueError:
            raise ValueError("COFORGE_API_URL must be a complete HTTPS endpoint") from None
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.password is not None or not parts.path.strip("/") or port == 0
                or "?" in value or "#" in value or "\\" in value
                or any(character.isspace() or ord(character) < 32 for character in value)):
            raise ValueError("COFORGE_API_URL must be a complete HTTPS endpoint without embedded credentials")
        return value

    @field_validator("coforge_model")
    @classmethod
    def validate_coforge_model(cls, value: str | None) -> str | None:
        if value is not None and (not value or value != value.strip() or value.startswith("REPLACE_")
                                  or any(ord(character) < 32 or ord(character) == 127 for character in value)):
            raise ValueError("COFORGE_MODEL must contain the exact model identifier from Model Garden")
        return value

    @field_validator("coforge_key")
    @classmethod
    def validate_coforge_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and any(not 33 <= ord(character) <= 126 for character in value.get_secret_value()):
            raise ValueError("COFORGE_API_KEY must be a printable API key without whitespace")
        return value

    @field_validator("coforge_text_pointer", "coforge_input_tokens_pointer", "coforge_output_tokens_pointer")
    @classmethod
    def validate_json_pointer(cls, value: str | None) -> str | None:
        if value is not None:
            if len(value) > 160 or not value.startswith("/") or re.search(r"~(?![01])", value):
                raise ValueError("Coforge response fields must be slash-prefixed JSON pointers")
        return value

    @property
    def selected_llm(self) -> LlmProvider:
        if self.mode == "mock" or (self.llm_provider == "coforge" and not self.coforge_enabled):
            return "mock"
        return self.llm_provider or "mock"

    @property
    def voice_rates(self) -> tuple[Decimal | None, ...]:
        speech = (self.stt_inr_per_minute, self.tts_inr_per_thousand)
        if self.mode == "live" and self.selected_llm == "mock":
            return speech
        return (*speech, self.llm_input_inr_per_million, self.llm_output_inr_per_million)

    @model_validator(mode="after")
    def validate_setup(self):
        if "te-IN" not in self.languages or len(set(self.languages)) != len(self.languages):
            raise ValueError("Voice languages must include Telugu and contain unique codes")
        if not 1 <= len(self.voices) <= 8 or any(
            not label.strip() or len(label) > 32 or not voice.replace("_", "").isalnum() or len(voice) > 80
            for label, voice in self.voices.items()
        ):
            raise ValueError("Configure 1–8 labeled voice IDs")
        if self.mode == "live":
            if "voices" not in self.model_fields_set and self.selected_llm != "coforge":
                self.voices = LIVE_VOICES.copy()
            if not self.key_for("stt") or not self.key_for("tts"):
                raise ValueError("Live voice requires Sarvam STT and TTS API keys")
            if self.selected_llm == "sarvam":
                if not self.key_for("llm"):
                    raise ValueError("Sarvam chat requires a configured API key")
                if self.llm_model not in SARVAM_CHAT_MODELS:
                    raise ValueError("The Sarvam chat model has no verified voice-pilot request profile")
            if self.selected_llm == "coforge":
                if not all((self.coforge_url, configured_key(self.coforge_key), self.coforge_model,
                            self.coforge_text_pointer)):
                    raise ValueError("Live Coforge requires the API URL, API key, exact model ID and response text pointer")
                if bool(self.coforge_input_tokens_pointer) != bool(self.coforge_output_tokens_pointer):
                    raise ValueError("Configure both Coforge token pointers or leave both blank")
            if any(rate is None or rate <= 0 for rate in self.voice_rates):
                raise ValueError("Live voice requires positive rates for the spending guard")
        return self
