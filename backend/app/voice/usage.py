from dataclasses import dataclass, field
from decimal import Decimal

from app.voice.config import VoiceSettings


class BudgetReached(Exception):
    pass


@dataclass
class Usage:
    config: VoiceSettings
    submitted_ms: int = 0
    provider_stt_seconds: float = 0
    stt_reports: int = 0
    tts_characters: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    llm_reports: int = 0
    requests: dict[str, int] = field(default_factory=lambda: {"stt": 0, "tts": 0, "llm": 0})
    failed: int = 0
    retried: int = 0
    estimated: Decimal = Decimal(0)

    def reserve(self, service: str, *, milliseconds=0, characters=0, input_bound=0, output_bound=0):
        c = self.config
        if service == "llm" and c.mode == "live" and c.selected_llm == "mock":
            return
        amount = {
            "stt": Decimal(milliseconds) * (c.stt_inr_per_minute or 0) / 60000,
            "tts": Decimal(characters) * (c.tts_inr_per_thousand or 0) / 1000,
            "llm": (Decimal(input_bound) * (c.llm_input_inr_per_million or 0)
                    + Decimal(output_bound) * (c.llm_output_inr_per_million or 0)) / 1000000,
        }[service]
        if self.estimated + amount > c.session_budget_inr:
            raise BudgetReached
        self.estimated += amount
        self.submitted_ms += milliseconds
        self.tts_characters += characters

    def snapshot(self):
        return {
            "mode": self.config.mode, "stt_submitted_seconds": self.submitted_ms / 1000,
            "stt_provider_seconds": round(self.provider_stt_seconds, 3) if self.stt_reports else None,
            "tts_submitted_characters": self.tts_characters,
            "llm_input_tokens": self.input_tokens if self.llm_reports else None,
            "llm_output_tokens": self.output_tokens if self.llm_reports else None,
            "requests": self.requests.copy(), "failed": self.failed, "retried": self.retried,
            "estimated_inr": str(self.estimated.quantize(Decimal("0.000001"))),
            "actual_inr": "0" if self.config.mode == "mock" else None,
            "rates_configured": all(rate is not None for rate in self.config.voice_rates),
        }
