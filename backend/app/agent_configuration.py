from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.providers import Language


class AgentConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    role: Literal["enquiries", "qualification", "site_visits", "follow_up", "reminders", "support"] = "enquiries"
    tone: Literal["professional", "warm"] = "professional"
    objective: str = Field(default="", max_length=240)
    instructions: str = Field(default="", max_length=1500)
    supported_languages: list[Language] = Field(default_factory=lambda: ["te-IN", "hi-IN", "en-IN"], min_length=1, max_length=3)
    voice_provider: Literal["workspace", "mock", "sarvam"] = "workspace"
    voice: str | None = Field(default=None, max_length=32)
    pace: float = Field(default=0.98, ge=0.5, le=2)
    collection: list[Literal["budget", "location", "property"]] = Field(default_factory=list, max_length=3)
    actions: list[Literal["callback_requested", "site_visit_requested", "human_assistance_requested"]] = Field(
        default_factory=lambda: ["callback_requested", "site_visit_requested", "human_assistance_requested"], max_length=3,
    )
    duration_seconds: int | None = Field(default=None, ge=15, le=1200)
    spending_limit_inr: Decimal | None = Field(default=None, gt=0, le=100, decimal_places=6)

    @field_validator("supported_languages", "collection", "actions")
    @classmethod
    def distinct(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("Select each option once")
        return values


def agent_configuration(agent):
    return AgentConfiguration.model_validate(agent.configuration)


def providers_catalog(config):
    return [
        {"id": "mock", "configured": True, "active": config.mode == "mock",
         "voices": list(config.voices) if config.mode == "mock" else [], "streaming": False},
        {"id": "sarvam", "configured": bool(config.key_for("tts")), "active": config.mode == "live",
         "voices": list(config.voices) if config.mode == "live" else [], "streaming": True},
        {"id": "smallest", "configured": False, "active": False, "voices": [], "streaming": True},
        {"id": "cartesia", "configured": False, "active": False, "voices": [], "streaming": True},
    ]


def apply_voice_policy(base, profile):
    return base.model_copy(update={
        "pace": profile.pace, "languages": tuple(profile.supported_languages),
        "duration_seconds": min(base.duration_seconds, profile.duration_seconds or base.duration_seconds),
        "session_budget_inr": min(base.session_budget_inr, profile.spending_limit_inr or base.session_budget_inr),
    })
